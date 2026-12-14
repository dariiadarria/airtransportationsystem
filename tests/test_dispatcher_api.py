from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from aviapro.models import Flight, FlightNotice, LoginSession
from aviapro.security import SESSION_COOKIE


def test_rejects_unsigned_and_incorrectly_authenticated_requests(client, credentials):
    assert client.get("/api/flights").status_code == 401
    expected = client.post("/api/session", json=credentials("missing"))
    wrong = client.post("/api/session", json={**credentials(), "password": "wrong"})
    assert expected.status_code == wrong.status_code == 401
    assert expected.json() == wrong.json()


def test_session_uses_secure_cookie_and_logout_invalidates_it(client, credentials):
    sign_in = client.post("/api/session", json=credentials())
    assert sign_in.status_code == 200
    assert sign_in.json()["full_name"] == "Илья Смирнов"
    cookie_header = sign_in.headers["set-cookie"]
    assert all(value in cookie_header for value in ("HttpOnly", "Secure", "SameSite=strict"))
    token = client.cookies.get(SESSION_COOKIE)

    assert client.get("/api/session").status_code == 200
    assert client.delete("/api/session").status_code == 204
    assert client.get("/api/session", headers={"Cookie": f"{SESSION_COOKIE}={token}"}).status_code == 401


def test_expired_session_is_rejected(client, credentials, engine):
    assert client.post("/api/session", json=credentials()).status_code == 200
    with Session(engine) as db, db.begin():
        db.execute(update(LoginSession).values(expires_at=datetime.now(timezone.utc) - timedelta(seconds=1)))
    assert client.get("/api/session").status_code == 401


def test_passenger_cannot_act_as_dispatcher_or_read_staff_notices(client, credentials):
    sign_in = client.post("/api/session", json=credentials("passenger"))
    assert sign_in.json()["role"] == "passenger"
    assert client.get("/api/flights").status_code == 403
    assert client.get("/api/schedule/catalog").status_code == 403
    assert client.get("/api/flight-notices").status_code == 403
    assert client.post("/api/flights", json={}).status_code == 403
    assert client.put("/api/flights/1", json={}).status_code == 403


def test_create_edit_and_read_real_flight_and_staff_notices(client, credentials, flight_payload, engine):
    created = client.post("/api/flights", json=flight_payload)
    assert created.status_code == 201
    flight = created.json()
    assert flight["flight_number"] == "АС 204"
    assert flight["status"] == "scheduled"
    assert flight["scheduled_departure"] == "2026-12-18T20:00:00+03:00"
    assert flight["scheduled_arrival"] == "2026-12-19T00:10:00+05:00"
    assert client.get("/api/flights", params={"day": "2026-12-18"}).json() == [flight]
    assert client.get("/api/flights", params={"day": "2026-12-19"}).json() == []
    assert client.get(f"/api/flights/{flight['id']}").json() == flight

    changed = {**flight_payload, "scheduled_departure": "2026-12-18T20:30"}
    updated = client.put(f"/api/flights/{flight['id']}", json=changed)
    assert updated.status_code == 200
    assert updated.json()["scheduled_departure"] == "2026-12-18T20:30:00+03:00"
    assert client.put(f"/api/flights/{flight['id']}", json=changed).status_code == 200
    assert client.get("/api/flight-notices").json() == []
    with Session(engine) as db:
        assert db.get(Flight, flight["id"]).flight_number == "АС 204"
        assert db.scalar(select(func.count()).select_from(FlightNotice)) == 2

    client.post("/api/session", json=credentials("dispatcher2")).raise_for_status()
    messages = [notice["message"] for notice in client.get("/api/flight-notices").json()]
    assert messages == [
        "Обновлён рейс АС 204 · Москва → Пермь.",
        "Создан рейс АС 204 · Москва → Пермь.",
    ]


@pytest.mark.parametrize(
    ("changes", "field"),
    [
        ({"flight_number": "?"}, "flight_number"),
        ({"flight_number": "А" * 21}, "flight_number"),
        ({"fare": "123456789.00"}, "fare"),
        ({"origin_code": "UNK"}, "origin_code"),
        ({"destination_code": "SVO"}, "destination_code"),
        ({"aircraft_type_id": 9999}, "aircraft_type_id"),
        ({"scheduled_departure": "2026-12-18T20:00Z"}, "scheduled_departure"),
        ({"scheduled_departure": "10000-12-18T20:00"}, "scheduled_departure"),
        ({"scheduled_arrival": "2026-12-18T21:59"}, "scheduled_arrival"),
        ({"status": "departed"}, "status"),
    ],
)
def test_field_level_errors_are_localized_and_leave_no_records(client, flight_payload, changes, field):
    response = client.post("/api/flights", json={**flight_payload, **changes})

    assert response.status_code == 422
    detail = response.json()["detail"]
    assert detail["message"] == "Введенные данные не соответствуют требованиям"
    assert field in detail["fields"]
    assert client.get("/api/flights").json() == []


def test_duplicate_number_is_rejected_under_concurrent_creation(client, flight_payload, engine):
    with ThreadPoolExecutor(2) as workers:
        responses = list(workers.map(lambda _: client.post("/api/flights", json=flight_payload), range(2)))

    assert sorted(response.status_code for response in responses) == [201, 422]
    duplicate = next(response for response in responses if response.status_code == 422)
    assert duplicate.json()["detail"]["fields"]["flight_number"] == "Рейс с таким номером уже существует."
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Flight)) == 1
        assert db.scalar(select(func.count()).select_from(FlightNotice)) == 1


def test_missing_flight_and_failed_edit_preserve_schedule(client, flight_payload):
    assert client.get("/api/flights/9999").status_code == 404
    assert client.put("/api/flights/9999", json=flight_payload).status_code == 404
    saved = client.post("/api/flights", json=flight_payload).json()

    response = client.put(
        f"/api/flights/{saved['id']}", json={**flight_payload, "destination_code": "SVO"}
    )

    assert response.status_code == 422
    assert client.get(f"/api/flights/{saved['id']}").json() == saved


def test_dispatcher_status_and_archive_preserve_history(client, credentials, flight_payload):
    flight = client.post("/api/flights", json=flight_payload).raise_for_status().json()
    path = f"/api/flights/{flight['id']}"
    assert client.post(f"{path}/archive").status_code == 409
    assert client.put(f"{path}/status", json={"status": "invalid"}).status_code == 422

    from datetime import date, timedelta
    day = date.today() + timedelta(days=8)
    disruption_path = f"/api/disruptions/flights/{flight['id']}"
    reason = {"reason": "Технические работы", "reason_code": "carrier"}
    assert client.put(f"{path}/status", json={"status": "delayed"}).status_code == 409
    delayed = client.post(disruption_path, json=reason | {
        "status": "delayed", "estimated_departure": f"{day}T08:30",
    }).raise_for_status().json()
    assert delayed["flight"]["status"] == "delayed"
    client.post(f"{disruption_path}/{delayed['event']['id']}/confirm", json={"selections": []}).raise_for_status()
    cancelled = client.post(disruption_path, json=reason | {"status": "cancelled"}).raise_for_status().json()
    assert cancelled["flight"]["status"] == "cancelled"
    client.post(f"{disruption_path}/{cancelled['event']['id']}/confirm", json={"selections": []}).raise_for_status()
    assert client.put(f"{path}/status", json={"status": "departed"}).status_code == 409
    assert client.post(f"{path}/archive").status_code == 204
    assert client.post(f"{path}/archive").status_code == 204
    assert client.get("/api/flights").json() == []
    archived = client.get("/api/flights", params={"archived": True}).raise_for_status().json()
    assert len(archived) == 1
    assert archived[0]["id"] == flight["id"] and archived[0]["archived_at"]
    assert client.put(path, json=flight_payload).status_code == 409

    client.post("/api/session", json=credentials("checkin")).raise_for_status()
    messages = [row["message"] for row in client.get("/api/flight-notices").raise_for_status().json()]
    assert len(messages) == 4
    assert "перенесён в архив" in messages[0] and "отменён" in messages[1] and "задержан" in messages[2]
    assert client.put(f"{path}/status", json={"status": "delayed"}).status_code == 403
