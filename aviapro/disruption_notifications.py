import asyncio
import logging
from datetime import timedelta
from email.message import EmailMessage
from re import fullmatch
from smtplib import SMTPException

import httpx
from cryptography.fernet import InvalidToken
from fastapi import HTTPException
from sqlalchemy import and_, or_, select
from sqlalchemy.exc import OperationalError

from aviapro.disruption_models import DisruptionPassenger, NotificationDelivery
from aviapro.disruptions import now
from aviapro.mail import send_message
from aviapro.models import Booking
from aviapro.passenger_data import PassengerData

LOGGER = logging.getLogger(__name__)
SMS_ROOT = "https://sms.ru/sms"


def sms_status(body):
    code = body.get("status_code")
    if code == 103:
        return "delivered"
    if code in (100, 101, 102, 150):
        return "accepted"
    if code in (-1, 104, 105, 106, 107, 108, 110) or body.get("status") == "ERROR":
        return "failed"
    raise ValueError("Неизвестный ответ SMS-шлюза.")


def send_sms(settings, phone, message):
    recipient = phone.lstrip("+")
    data = {"api_id": settings.api_id, "to": recipient, "msg": message, "json": "1"}
    if settings.sender:
        data["from"] = settings.sender
    response = httpx.post(f"{SMS_ROOT}/send", data=data, timeout=8).raise_for_status().json()
    result = response.get("sms", {}).get(recipient, {})
    if response.get("status") != "OK" or result.get("status") != "OK":
        return None, "failed"
    identifier = result.get("sms_id") or ""
    if not fullmatch(r"[a-zA-Z0-9-]{1,34}", identifier):
        raise ValueError("SMS-шлюз не вернул идентификатор сообщения.")
    return identifier, sms_status(result)


def poll_sms(settings, identifier):
    response = httpx.post(f"{SMS_ROOT}/status", data={
        "api_id": settings.api_id, "sms_id": identifier, "json": "1",
    }, timeout=8).raise_for_status().json()
    if response.get("status") != "OK":
        raise ValueError("SMS-шлюз не вернул состояние сообщения.")
    return sms_status(response.get("sms", {}).get(identifier, {}))


def transport(delivery, passenger, settings):
    if delivery.channel == "email":
        message = EmailMessage()
        message["From"] = settings.mail.sender
        message["To"] = passenger.email
        message["Subject"] = "АвиаПро · изменение рейса"
        message["Message-ID"] = f"<disruption-{delivery.id}@aviapro.local>"
        message.set_content(delivery.message)
        send_message(settings.mail, message)
        return "accepted"
    if settings.sms.demo:
        return "simulated"
    delivery.provider_id, state = send_sms(settings.sms, passenger.phone, delivery.message)
    return state


def process_one(session_factory, settings):
    with session_factory() as db:
        item = db.scalar(
            select(NotificationDelivery).where(or_(
                NotificationDelivery.status == "pending",
                and_(NotificationDelivery.channel == "sms", NotificationDelivery.status == "accepted",
                     NotificationDelivery.next_check_at <= now()),
            )).order_by(NotificationDelivery.attempted_at.desc().nulls_first(), NotificationDelivery.id)
            .limit(1).with_for_update(skip_locked=True)
        )
        if item is None:
            return False
        provider = settings.mail if item.channel == "email" else settings.sms
        if provider is None:
            item.status = "not_configured"
        elif item.status == "accepted":
            try:
                item.status = poll_sms(provider, item.provider_id)
            except (httpx.HTTPError, ValueError):
                item.next_check_at = now() + timedelta(minutes=2)
            else:
                item.next_check_at = now() + timedelta(seconds=30) if item.status == "accepted" else None
                if item.status != "accepted":
                    item.attempts = [*item.attempts, {"at": now().isoformat(), "status": item.status}]
        else:
            booking = db.get(Booking, db.get(DisruptionPassenger, item.passenger_id).booking_id)
            item.attempted_at = now()
            try:
                passenger = PassengerData(settings.pii_key).decrypt(booking.passenger)
                item.status = transport(item, passenger, settings)
            except (OSError, SMTPException, httpx.HTTPError, InvalidToken, HTTPException, ValueError, RuntimeError):
                item.status = "failed"
            if item.channel == "sms" and item.status == "accepted":
                item.next_check_at = now() + timedelta(seconds=30)
            item.attempts = [*item.attempts, {"at": item.attempted_at.isoformat(), "status": item.status}]
        db.commit()
        return True


async def run_outbox(session_factory, settings):
    while True:
        try:
            worked = await asyncio.to_thread(process_one, session_factory, settings)
        except OperationalError:
            LOGGER.warning("Очередь уведомлений временно недоступна.")
            worked = False
        await asyncio.sleep(.2 if worked else 3)
