from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import parse_qs

from fastapi.testclient import TestClient
import httpx
import pytest
from sqlalchemy import delete
from sqlalchemy.orm import Session, sessionmaker

from aviapro import disruption_notifications as outbox
from aviapro.config import MailSettings, SmsSettings
from aviapro.disruption_models import DisruptionPassenger, NotificationDelivery
from aviapro.disruptions import compensation
from aviapro.main import create_app
from aviapro.models import SeatPosition
from aviapro.telegram import TelegramBot
from test_checkin import DETAILS, assign_seat, login, open_registration


def timed_flights(client, payload):
    day = date.today() + timedelta(days=4)

    def create(number, departure, destination="KZN", aircraft=None):
        hours = int(departure[:2]) + (4 if destination == "PEE" else 2)
        return client.post("/api/flights", json={
            **payload, "flight_number": number, "destination_code": destination,
            "scheduled_departure": f"{day}T{departure}",
            "scheduled_arrival": f"{day}T{hours:02}:{departure[3:]}", "fare": "5400",
            **({"aircraft_type_id": aircraft} if aircraft else {}),
        }).raise_for_status().json()

    return day, create


def ticketed(client, credentials, flight, owner="passenger"):
    login(client, credentials, owner)
    booking = client.post("/api/passenger/bookings", json={**DETAILS, "flight_id": flight["id"]}).raise_for_status().json()
    return client.post(
        f"/api/passenger/bookings/{booking['reference']}/pay", json={"method": "demo-approved"}
    ).raise_for_status().json()


def location(flight):
    return f"/api/disruptions/flights/{flight['id']}"


def selected(row, choice):
    return {"passenger_id": row["id"], "flight_id": None, "seat_number": None} | (choice or {})


CANCEL = {"status": "cancelled", "reason_code": "carrier", "reason": "Техническая неисправность"}


def test_compensation_threshold_and_reason(app_settings):
    start = datetime(2026, 12, 14, tzinfo=timezone.utc)
    source = SimpleNamespace(scheduled_departure=start)
    booking = SimpleNamespace(status="paid")
    event = SimpleNamespace(kind="delayed", reason_code="carrier", estimated_departure=start + timedelta(hours=2))
    assert compensation(event, source, booking, app_settings)[0] == 0
    event.estimated_departure += timedelta(minutes=1)
    assert compensation(event, source, booking, app_settings)[0] == Decimal("1200")
    event.reason_code = "weather"
    assert compensation(event, source, booking, app_settings)[0] == 0
    event.kind, event.reason_code = "cancelled", "carrier"
    booking.status = "awaiting_payment"
    assert compensation(event, source, booking, app_settings)[0] == 0


def test_cancellation_rebooks_and_retains_ticket_and_previous_registration(client, credentials, flight_payload, engine):
    _, create = timed_flights(client, flight_payload)
    original = create("АС 871", "08:00")
    nearest = create("АС 872", "10:00")
    later = create("АС 873", "11:00")
    wrong = create("АС 874", "09:00", "PEE")
    paid = ticketed(client, credentials, original)
    booking_path = f"/api/passenger/bookings/{paid['reference']}"
    number = paid["ticket"]["ticket_number"]
    path = location(original)
    assert client.get(path).status_code == 403
    checkin = open_registration(client, credentials, original) + f"/passengers/{number}"
    assign_seat(client, checkin)
    client.put(f"{checkin}/baggage", json={"weights": ["5"]}).raise_for_status()
    done = client.post(f"{checkin}/complete", json={}).raise_for_status().json()
    login(client, credentials, "dispatcher")

    assert client.put(f"/api/flights/{original['id']}/status", json={"status": "cancelled"}).status_code == 409
    draft = client.post(path, json=CANCEL).raise_for_status().json()
    assert draft["flight"]["status"] == "cancelled"
    assert [item["flight"]["id"] for item in draft["alternatives"]] == [nearest["id"], later["id"]]
    row = draft["passengers"][0]
    assert row["suggestion"]["flight_id"] == nearest["id"]
    event_path = f"{path}/{draft['event']['id']}"
    assert client.post(f"/api/flights/{original['id']}/archive").status_code == 409
    assert client.post(f"{event_path}/confirm", json={"selections": [selected(row, {
        "flight_id": wrong["id"], "seat_number": "1A",
    })]}).status_code == 409
    payload = {"selections": [selected(row, {"flight_id": later["id"], "seat_number": "1C"})]}
    result = client.post(f"{event_path}/confirm", json=payload).raise_for_status().json()
    saved = result["passengers"][0]
    assert saved["replacement"]["id"] == later["id"] and saved["replacement_seat"] == "1C"
    assert saved["compensation"]["amount"] == "1200.00"
    assert all(notice["status"] == "not_configured" for notice in saved["notifications"].values())
    assert client.post(f"{event_path}/confirm", json=payload).json() == result
    assert client.post(f"/api/flights/{original['id']}/archive").status_code == 204

    with Session(engine) as db:
        history = db.get(DisruptionPassenger, row["id"]).previous_checkin
        assert history["barcode"] == done["boarding_pass_barcode"]
        assert history["baggage"][0]["tag"] == done["baggage"][0]["tag_number"]
    login(client, credentials, "passenger")
    moved = client.get(booking_path).raise_for_status().json()
    assert moved["fare"] == paid["fare"] and moved["ticket"]["ticket_number"] == number
    assert moved["flight"]["id"] == later["id"] and moved["seat_number"] == "1C"
    assert client.get(f"{booking_path}/ticket.pdf").content.startswith(b"%PDF")
    login(client, credentials, "checkin")
    assert client.get(f"{checkin}/boarding-pass.pdf").status_code == 404


def test_delay_without_alternatives_and_delivery_retry(client, credentials, flight_payload, engine, app_settings, monkeypatch):
    day, create = timed_flights(client, flight_payload)
    original = create("АС 881", "08:00")
    paid = ticketed(client, credentials, original)
    login(client, credentials, "dispatcher")
    path = location(original)
    delay = {"status": "delayed", "reason_code": "carrier", "reason": "Позднее прибытие самолёта"}
    assert client.post(path, json=delay).status_code == 422
    draft = client.post(path, json=delay | {"estimated_departure": f"{day}T11:00"}).raise_for_status().json()
    assert draft["flight"]["estimated_departure"].startswith(f"{day}T11:00")
    assert draft["alternatives"] == [] and draft["passengers"][0]["suggestion"] is None
    row = draft["passengers"][0]
    event_path = f"{path}/{draft['event']['id']}"
    confirm = client.post(f"{event_path}/confirm", json={"selections": [selected(row, None)]}).raise_for_status().json()
    notice = confirm["passengers"][0]["notifications"]
    assert "11:00" in notice["email"]["message"] and "1200.00 ₽" in notice["sms"]["message"]

    settings = replace(
        app_settings,
        mail=MailSettings("example.test", 587, "service@example.test"),
        sms=SmsSettings("test-secret"),
        telegram_token="stage-five-test",
    )
    async def idle(*_):
        return None

    monkeypatch.setattr("aviapro.main.run_outbox", idle)
    monkeypatch.setattr(TelegramBot, "run", idle)
    with TestClient(create_app(settings), base_url="https://testserver") as retried:
        login(retried, credentials, "dispatcher")
        calls = []

        def email_fail(*_):
            raise OSError("Temporary SMTP error")

        monkeypatch.setattr(outbox, "send_message", email_fail)
        factory = sessionmaker(engine)
        email_path = f"{event_path}/notifications/{notice['email']['id']}/retry"
        sms_path = f"{event_path}/notifications/{notice['sms']['id']}/retry"
        retried.post(email_path).raise_for_status()
        assert outbox.process_one(factory, settings)
        assert retried.get(path).json()["passengers"][0]["notifications"]["email"]["status"] == "failed"
        monkeypatch.setattr(outbox, "send_message", lambda _, email: calls.append(email.get_content()))
        monkeypatch.setattr(outbox, "send_sms", lambda *_: ("000000-10000000", "accepted"))
        monkeypatch.setattr(outbox, "poll_sms", lambda *_: "delivered")
        retried.post(email_path).raise_for_status()
        retried.post(sms_path).raise_for_status()
        assert outbox.process_one(factory, settings)
        assert outbox.process_one(factory, settings)
        with Session(engine) as db, db.begin():
            db.get(NotificationDelivery, notice["sms"]["id"]).next_check_at = datetime.now(timezone.utc)
        assert outbox.process_one(factory, settings)
        final = retried.get(path).json()["passengers"][0]["notifications"]
        assert final["email"]["status"] == "accepted" and final["email"]["attempts"] == 2
        assert final["sms"]["status"] == "delivered" and len(calls) == 1
        demo = replace(settings, sms=SmsSettings(demo=True))
        with Session(engine) as db, db.begin():
            delivery = db.get(NotificationDelivery, notice["sms"]["id"])
            delivery.status = "failed"
        retried.post(sms_path).raise_for_status()

        def unexpected_sms(*_):
            raise AssertionError("Demo mode contacted the SMS provider")

        monkeypatch.setattr(outbox, "send_sms", unexpected_sms)
        assert outbox.process_one(factory, demo)
        simulated = retried.get(path).json()["passengers"][0]["notifications"]["sms"]
        assert simulated["status"] == "simulated"
        retried.post(email_path).raise_for_status()
        assert not outbox.process_one(factory, settings)
        ticket = retried.post("/api/bot/ticket-status", headers={"Authorization": "Bearer stage-five-test"},
                              json={"ticket_number": paid["ticket"]["ticket_number"]}).raise_for_status().json()
        assert ticket["estimated"] and ticket["departure_at"].startswith(f"{day}T11:00")
    booking_path = f"/api/passenger/bookings/{paid['reference']}"
    with TestClient(create_app(demo), base_url="https://testserver") as demo_client:
        login(demo_client, credentials, "dispatcher")
        assert demo_client.get(booking_path).status_code == 403
        assert demo_client.get("/api/passenger/tickets").status_code == 403
        login(demo_client, credentials, "passenger")
        issued = demo_client.get("/api/passenger/tickets").raise_for_status().json()
        assert [(item["reference"], item["ticket_number"]) for item in issued] == [
            (paid["reference"], paid["ticket"]["ticket_number"])
        ]
        assert demo_client.get(booking_path).raise_for_status().json()["demo_sms"] == [notice["sms"]["message"]]


def test_stale_rebooking_does_not_consume_a_seat_or_create_compensation(client, credentials, flight_payload, engine):
    dispatcher_aircraft = client.get("/api/schedule/catalog").raise_for_status().json()["aircraft_types"]
    target_type = next(item["id"] for item in dispatcher_aircraft if item["id"] != flight_payload["aircraft_type_id"])
    _, create = timed_flights(client, flight_payload)
    original = create("АС 886", "08:00")
    alternate = create("АС 887", "11:00", aircraft=target_type)
    with Session(engine) as db, db.begin():
        db.execute(delete(SeatPosition).where(
            SeatPosition.aircraft_type_id == target_type, SeatPosition.seat_number != "1A",
        ))
    ticketed(client, credentials, original)
    login(client, credentials, "dispatcher")
    path = location(original)
    data = client.post(path, json=CANCEL).raise_for_status().json()
    row = data["passengers"][0]
    assert row["suggestion"] == {"flight_id": alternate["id"], "seat_number": "1A"}
    ticketed(client, credentials, alternate, "passenger2")
    login(client, credentials, "dispatcher")
    confirm_path = f"{path}/{data['event']['id']}/confirm"
    assert client.post(confirm_path, json={"selections": [selected(row, row["suggestion"])]}).status_code == 409
    updated = client.get(path).raise_for_status().json()
    assert updated["event"]["confirmed_at"] is None
    assert updated["passengers"][0]["compensation"] is None
    assert updated["passengers"][0]["notifications"] == {}
    assert updated["passengers"][0]["suggestion"] is None
    confirmed = client.post(confirm_path, json={"selections": [selected(row, None)]}).raise_for_status().json()
    assert confirmed["passengers"][0]["replacement"] is None
    assert confirmed["passengers"][0]["compensation"]["amount"] == "1200.00"


def test_sms_ru_adapter_checks_provider_delivery_codes(monkeypatch):
    identifier = "000000-10000000"
    recipient = "79000000001"
    codes = iter([103, 104])
    calls = []

    def respond(request):
        fields = parse_qs(request.content.decode())
        calls.append((request.url.path, fields))
        if request.url.path == "/sms/send":
            return httpx.Response(200, json={"status": "OK", "sms": {
                recipient: {"status": "OK", "status_code": 100, "sms_id": identifier},
            }})
        return httpx.Response(200, json={"status": "OK", "sms": {
            identifier: {"status": "OK", "status_code": next(codes)},
        }})

    with httpx.Client(transport=httpx.MockTransport(respond)) as http:
        monkeypatch.setattr(outbox.httpx, "post", http.post)
        config = SmsSettings("test-key", "Aviapro")
        assert outbox.send_sms(config, "+" + recipient, "Рейс изменён") == (identifier, "accepted")
        assert outbox.poll_sms(config, identifier) == "delivered"
        assert outbox.poll_sms(config, identifier) == "failed"
    assert calls[0] == ("/sms/send", {
        "api_id": ["test-key"], "to": [recipient], "msg": ["Рейс изменён"], "json": ["1"], "from": ["Aviapro"],
    })
    assert all(call[1]["sms_id"] == [identifier] for call in calls[1:])
