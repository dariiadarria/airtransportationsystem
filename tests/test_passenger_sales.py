import asyncio
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import date, timedelta
from email import policy
from email.parser import BytesParser
from io import BytesIO
from socket import socket

import httpx
import pytest
from aiosmtpd.controller import Controller
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from pypdf import PdfReader
from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from aviapro.config import MailSettings
from aviapro.documents import qr_svg
from aviapro.main import create_app
from aviapro.models import Booking, Passenger, SeatPosition, Ticket
from aviapro.passenger_schemas import PassengerDetails
from aviapro.telegram import TelegramBot, bot_link

DETAILS = {
    "full_name": "Орлова Анна Игоревна",
    "passport_number": "45 18 123456",
    "email": "anna@example.com",
    "phone": "+7 900 000-00-01",
}


@pytest.fixture
def sale(client, credentials, flight_payload):
    day = date.today() + timedelta(days=2)
    flight = client.post(
        "/api/flights",
        json={
            **flight_payload,
            "destination_code": "KZN",
            "scheduled_departure": f"{day}T08:30",
            "scheduled_arrival": f"{day}T10:00",
            "fare": "5490.00",
        },
    ).raise_for_status().json()
    client.post("/api/session", json=credentials("passenger")).raise_for_status()
    return flight, day


def reserve(client, flight):
    return client.post("/api/passenger/bookings", json={**DETAILS, "flight_id": flight["id"]})


def endpoint(booking):
    return f"/api/passenger/bookings/{booking['reference']}"


def search(client, day, **filters):
    return client.get("/api/passenger/flights", params={
        "origin_code": "SVO", "destination_code": "KZN", "day": day.isoformat(), **filters
    })


def test_search_uses_saved_route_date_price_and_seat_inventory(client, sale):
    flight, day = sale
    results = search(client, day).raise_for_status().json()
    assert [(item["id"], item["fare"], item["available_seats"]) for item in results] == [
        (flight["id"], "5490.00", 180)
    ]
    assert search(client, day, max_fare=5000).json() == []
    assert search(client, day + timedelta(days=1)).json() == []
    assert search(client, day, destination_code="PEE").json() == []
    assert search(client, day, destination_code="SVO").status_code == 422
    assert search(client, day, max_fare=-1).status_code == 422


def test_reservations_save_encrypted_personal_data_and_block_other_accounts(
    client, sale, credentials, engine
):
    flight, day = sale
    booking = reserve(client, flight).raise_for_status().json()
    assert booking["status"] == "awaiting_payment"
    assert booking["ticket"] is None
    assert search(client, day).json()[0]["available_seats"] == 179
    assert reserve(client, flight).json()["reference"] == booking["reference"]
    assert client.get("/api/passenger/catalog").json()["details"] == PassengerDetails(
        **DETAILS
    ).model_dump()
    with Session(engine) as db:
        stored = db.scalar(select(Passenger).join(Booking, Booking.passenger_id == Passenger.id))
        assert not any(getattr(stored, field) == value for field, value in DETAILS.items())
        assert db.scalar(select(func.count()).select_from(Booking)) == 1

    client.post("/api/session", json=credentials("passenger2")).raise_for_status()
    assert client.get(endpoint(booking)).status_code == 404
    assert client.get(f"{endpoint(booking)}/ticket.pdf").status_code == 404
    client.post("/api/session", json=credentials()).raise_for_status()
    assert client.get("/api/passenger/catalog").status_code == 403


def test_booking_api_rejects_invalid_passenger_fields_without_creating_a_booking(client, sale, engine):
    flight, day = sale
    response = client.post("/api/passenger/bookings", json={
        "flight_id": flight["id"],
        "full_name": "Орлова Анна7",
        "passport_number": "7y8t7v7tvc",
        "phone": "+79007x",
        "email": "anna@example",
    })
    assert response.status_code == 422
    assert set(response.json()["detail"]["fields"]) == {
        "full_name", "passport_number", "phone", "email",
    }
    assert search(client, day).json()[0]["available_seats"] == 180
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Booking)) == 0


def test_legacy_invalid_passport_blocks_payment_but_allows_cancellation(
    client, sale, engine, app_settings
):
    flight, _ = sale
    booking = reserve(client, flight).raise_for_status().json()
    with Session(engine) as db, db.begin():
        stored = db.scalar(select(Passenger).join(Booking, Booking.passenger_id == Passenger.id))
        stored.passport_number = Fernet(app_settings.pii_key).encrypt(b"7y8t7v7tvc").decode("ascii")

    path = endpoint(booking)
    assert client.get(path).status_code == 200
    assert client.post(f"{path}/pay", json={"method": "demo-approved"}).status_code == 409
    assert client.post(f"{path}/cancel").json()["status"] == "cancelled"
    assert reserve(client, flight).status_code == 201


def test_decline_keeps_booking_and_cancellation_releases_seat(client, sale):
    flight, day = sale
    booking = reserve(client, flight).raise_for_status().json()
    path = endpoint(booking)
    assert client.post(f"{path}/pay", json={"method": "demo-declined"}).status_code == 402
    assert client.get(path).json()["status"] == "awaiting_payment"
    assert client.get(f"{path}/ticket.pdf").status_code == 404
    assert client.post(f"{path}/cancel").json()["status"] == "cancelled"
    assert client.post(f"{path}/cancel").json()["status"] == "cancelled"
    assert client.post(f"{path}/pay", json={"method": "demo-approved"}).status_code == 409
    assert search(client, day).json()[0]["available_seats"] == 180
    assert reserve(client, flight).json()["reference"] != booking["reference"]


def test_concurrent_payment_issues_one_pdf_with_qr(client, sale, engine):
    flight, _ = sale
    booking = reserve(client, flight).raise_for_status().json()
    path = endpoint(booking)
    assert client.post(f"{path}/pay", json={"method": "demo-declined"}).status_code == 402

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(
            lambda _: client.post(f"{path}/pay", json={"method": "demo-approved"}), range(2)
        ))

    tickets = [response.raise_for_status().json()["ticket"] for response in responses]
    assert tickets[0] == tickets[1]
    number = tickets[0]["ticket_number"]
    assert len(number) == 13 and number.isnumeric()
    assert tickets[0]["email_status"] == "not_configured"
    assert client.post(f"{path}/cancel").status_code == 409
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Ticket)) == 1

    pdf = client.get(f"{path}/ticket.pdf").raise_for_status()
    text = PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
    assert pdf.headers["content-type"] == "application/pdf"
    assert number in text and "Орлова Анна" in text
    assert client.get(f"{path}/ticket.svg").headers["content-type"] == "image/svg+xml"
    assert client.get(f"{path}/telegram").json() == {"url": None}
    assert client.get(f"{path}/telegram.svg").status_code == 503


def test_two_passengers_cannot_reserve_the_last_seat(
    client, credentials, app_settings, sale, engine
):
    flight, day = sale
    with Session(engine) as db, db.begin():
        db.execute(delete(SeatPosition).where(
            SeatPosition.aircraft_type_id == flight["aircraft_type"]["id"],
            SeatPosition.position > 1,
        ))
    assert search(client, day).json()[0]["available_seats"] == 1

    with TestClient(create_app(app_settings), base_url="https://testserver") as other:
        other.post("/api/session", json=credentials("passenger2")).raise_for_status()
        with ThreadPoolExecutor(max_workers=2) as workers:
            responses = list(workers.map(lambda browser: reserve(browser, flight), (client, other)))

    assert sorted(response.status_code for response in responses) == [201, 409]
    assert next(item for item in responses if item.status_code == 409).json()["detail"] == "Свободных мест нет."
    assert search(client, day).json() == []


class CapturingMailbox:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, _server, _session, envelope):
        self.messages.append(BytesParser(policy=policy.default).parsebytes(envelope.original_content))
        return "250 OK"


@pytest.fixture
def mailbox():
    with socket() as listener:
        listener.bind(("127.0.0.1", 0))
        port = listener.getsockname()[1]
    handler = CapturingMailbox()
    smtp = Controller(handler, hostname="127.0.0.1", port=port)
    smtp.start()
    try:
        yield handler, port
    finally:
        smtp.stop()


def test_ticket_pdf_is_delivered_via_smtp_exactly_once(
    client, credentials, sale, app_settings, mailbox
):
    flight, _ = sale
    inbox, port = mailbox
    settings = replace(app_settings, mail=MailSettings(
        "127.0.0.1", port, "tickets@example.com", security="plain"
    ))
    with TestClient(create_app(settings), base_url="https://testserver") as browser:
        browser.post("/api/session", json=credentials("passenger")).raise_for_status()
        booking = reserve(browser, flight).raise_for_status().json()
        path = endpoint(booking)
        ticket = browser.post(f"{path}/pay", json={"method": "demo-approved"}).raise_for_status().json()["ticket"]
        assert ticket["email_status"] == "sent"
        assert browser.post(f"{path}/email").json()["ticket"]["email_status"] == "sent"
        assert browser.get(f"{path}/ticket.pdf").status_code == 200
    assert len(inbox.messages) == 1
    assert str(inbox.messages[0]["To"]) == DETAILS["email"]
    attachment = list(inbox.messages[0].iter_attachments())[0]
    assert attachment.get_content_type() == "application/pdf"
    assert ticket["ticket_number"] in PdfReader(BytesIO(attachment.get_payload(decode=True))).pages[0].extract_text()


def test_telegram_reads_ticket_over_protected_api_and_uses_real_reply_format(
    client, app_settings, sale, monkeypatch
):
    flight, _ = sale
    booking = reserve(client, flight).raise_for_status().json()
    ticket = client.post(f"{endpoint(booking)}/pay", json={"method": "demo-approved"}).raise_for_status().json()["ticket"]
    number = ticket["ticket_number"]
    token = "test-token"
    async def identity_without_external_polling(bot, _app):
        bot.url = bot_link("AviaPro_test_bot")

    monkeypatch.setattr(TelegramBot, "run", identity_without_external_polling)
    app = create_app(replace(app_settings, telegram_token=token))
    replies = []

    def record(request):
        replies.append(request.read().decode("utf-8"))
        return httpx.Response(200, json={"ok": True, "result": {}})

    async def exercise():
        bot = TelegramBot(token)
        assert bot_link("AviaPro_test_bot") == "https://t.me/AviaPro_test_bot"
        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as backend,
            httpx.AsyncClient(transport=httpx.MockTransport(record), base_url="https://telegram.test") as telegram,
        ):
            await asyncio.sleep(0)
            assert (await backend.post("/api/bot/ticket-status", json={"ticket_number": number})).status_code == 401
            browser_cookies = dict(client.cookies)
            link = await backend.get(f"{endpoint(booking)}/telegram", cookies=browser_cookies)
            assert link.json() == {"url": "https://t.me/AviaPro_test_bot"}
            qr = await backend.get(f"{endpoint(booking)}/telegram.svg", cookies=browser_cookies)
            assert qr.content == qr_svg(link.json()["url"])
            backend.headers["Authorization"] = f"Bearer {token}"
            chat = {"type": "private", "id": 123}
            for message in ("/start", number, "1000000000000"):
                await bot.handle_update({"message": {"chat": chat, "text": message}}, telegram, backend)

    asyncio.run(exercise())
    assert "13-значный номер" in replies[0]
    assert "Запланирован" in replies[1] and "08:30" in replies[1]
    assert "Оплачено" in replies[1] and "Москва → Казань" in replies[1] and "Место:" in replies[1]
    assert "Билет не найден" in replies[2]
