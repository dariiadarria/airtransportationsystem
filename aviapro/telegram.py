import asyncio
import logging
import re
from typing import Any

import httpx
from fastapi import FastAPI

from aviapro.passenger_schemas import TicketStatusView

LOGGER = logging.getLogger(__name__)
NUMBER = re.compile(r"[0-9]{13}")
USERNAME = re.compile(r"[A-Za-z0-9_]{5,32}")
PROMPT = "Введи 13-значный номер электронного билета. Его можно найти на билете «АвиаПро»."
STATUSES = {
    "scheduled": "Запланирован",
    "check_in": "Регистрация",
    "delayed": "Задержан",
    "departed": "Вылетел",
    "cancelled": "Отменён",
}


def bot_link(username: str) -> str:
    if not USERNAME.fullmatch(username):
        raise ValueError("Некорректное имя Telegram-бота.")
    return f"https://t.me/{username}"


def format_status(status: TicketStatusView) -> str:
    booking_label = {
        "paid": "Оплачено", "awaiting_payment": "Ожидает оплаты", "cancelled": "Отменено",
    }.get(status.booking_status, "Уточните статус в личном кабинете")
    previous = (
        f"Перебронирование с рейса {status.previous_flight_number} "
        f"({STATUSES.get(status.previous_flight_status, status.previous_flight_status)}).\n"
        if status.previous_flight_number else ""
    )
    departure_label = "Расчётный вылет" if status.estimated else "Вылет"
    return (
        previous + f"Рейс {status.flight_number}\n"
        f"Статус: {STATUSES.get(status.flight_status, status.flight_status)}\n"
        f"Маршрут: {status.origin_city} → {status.destination_city}\n"
        f"Бронирование: {booking_label}\n"
        f"Место: {status.seat_number}\n"
        f"{departure_label}: {status.departure_at:%d.%m.%Y %H:%M} (местное время)\n"
        f"Выход на посадку: {status.gate or 'пока не назначен'}"
    )


class TelegramBot:
    def __init__(self, token: str | None):
        self.token = token
        self.url: str | None = None

    async def request(self, client: httpx.AsyncClient, method: str, **payload: Any):
        response = await client.post(f"/bot{self.token}/{method}", json=payload)
        if response.status_code == 429:
            wait = response.json().get("parameters", {}).get("retry_after", 5)
            await asyncio.sleep(min(60, max(1, int(wait))))
        response.raise_for_status()
        result = response.json()
        if not result.get("ok"):
            raise ValueError("Telegram отклонил запрос.")
        return result["result"]

    async def run(self, app: FastAPI) -> None:
        offset = 0
        async with (
            httpx.AsyncClient(base_url="https://api.telegram.org", timeout=40) as telegram,
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app), base_url="http://aviapro.internal",
                headers={"Authorization": f"Bearer {self.token}"},
            ) as backend,
        ):
            while True:
                try:
                    if self.url is None:
                        identity = await self.request(telegram, "getMe")
                        self.url = bot_link(identity["username"])
                        LOGGER.info("Telegram-бот подключён.")
                    updates = await self.request(
                        telegram, "getUpdates", offset=offset, timeout=25, allowed_updates=["message"]
                    )
                    for update in updates:
                        try:
                            await self.handle_update(update, telegram, backend)
                        except httpx.HTTPStatusError as failure:
                            if failure.response.status_code not in {400, 403}:
                                raise
                        offset = update["update_id"] + 1
                except (httpx.HTTPError, KeyError, ValueError):
                    LOGGER.warning("Telegram временно недоступен. Повтор через 5 секунд.")
                    await asyncio.sleep(5)

    async def handle_update(self, update: dict, telegram: httpx.AsyncClient, backend: httpx.AsyncClient):
        message = update.get("message", {})
        chat = message.get("chat", {})
        if chat.get("type") != "private":
            return
        text = (message.get("text") or "").strip()
        reply = await self.reply(text, backend)
        await self.request(telegram, "sendMessage", chat_id=chat["id"], text=reply)

    async def reply(self, text: str, backend: httpx.AsyncClient) -> str:
        if not NUMBER.fullmatch(text):
            return PROMPT
        response = await backend.post("/api/bot/ticket-status", json={"ticket_number": text})
        if response.status_code == 404:
            return "Билет не найден. Проверь номер и попробуй ещё раз."
        if response.status_code != 200:
            return "Не удалось получить статус рейса. Попробуй позже."
        return format_status(TicketStatusView.model_validate(response.json()))
