from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from aviapro.crew_planning import conflict, minimum_rest
from aviapro.models import AircraftType
from aviapro.operations_models import AircraftOperations, Certificate, CrewProfile
from aviapro.operations_seed import seed_operations
from test_checkin import assign_seat, issue_ticket, login, open_registration


@pytest.fixture
def flights_for_operations(client, credentials, flight_payload, engine):
    with Session(engine) as db, db.begin():
        seed_operations(db)
    day = date.today() + timedelta(days=4)

    def create(number, departure, arrival):
        return client.post("/api/flights", json={
            **flight_payload, "flight_number": number, "destination_code": "KZN", "fare": "5400",
            "scheduled_departure": f"{day}T{departure}", "scheduled_arrival": f"{day}T{arrival}",
        }).raise_for_status().json()

    return create("АС 821", "08:00", "10:00"), create("АС 822", "12:00", "14:00")


def test_duty_and_rest_use_shift_times_on_both_sides():
    zones = {"SVO": ZoneInfo("Europe/Moscow"), "OVB": ZoneInfo("Asia/Novosibirsk")}
    start = datetime(2026, 12, 12, 8, tzinfo=timezone.utc)
    previous = (start, start + timedelta(hours=6), "SVO", "SVO")
    assert minimum_rest(previous, "SVO", zones) == timedelta(hours=12)
    assert minimum_rest((*previous[:3], "OVB"), "SVO", zones) == timedelta(hours=14)
    too_soon = (start + timedelta(hours=17), start + timedelta(hours=21), "SVO", "SVO")
    valid = (start + timedelta(hours=18), start + timedelta(hours=22), "SVO", "SVO")
    overlapping = (start + timedelta(hours=4), start + timedelta(hours=7), "SVO", "SVO")
    assert conflict(too_soon, [previous], "SVO", zones) == "Недостаточно отдыха до смены"
    assert conflict(previous, [too_soon], "SVO", zones) == "Недостаточно отдыха перед следующей сменой"
    assert conflict(overlapping, [previous], "SVO", zones) == "Пересечение смен"
    assert conflict(valid, [previous], "SVO", zones) is None


def test_load_flags_missing_weights_excess_stale_and_confirmation(client, credentials, flights_for_operations, engine):
    flight, _ = flights_for_operations
    ticket = issue_ticket(client, credentials, flight)
    path = f"/api/load-control/flights/{flight['id']}"
    assert client.get(path).status_code == 403
    login(client, credentials, "dispatcher")
    assert client.get(path).json()["missing"] == 1
    assert client.post(f"{path}/calculate", json={"fuel_kg": "6000"}).status_code == 409

    desk = open_registration(client, credentials, flight)
    checkin = f"{desk}/passengers/{ticket}"
    assign_seat(client, checkin)
    client.put(f"{checkin}/baggage", json={"weights": ["20.50"]}).raise_for_status()
    client.post(f"{checkin}/complete", json={}).raise_for_status()
    login(client, credentials, "dispatcher")
    with Session(engine) as db, db.begin():
        db.get(AircraftOperations, flight["aircraft_type"]["id"]).max_payload_kg = Decimal("90.00")

    invalid = client.post(f"{path}/calculate", json={"fuel_kg": "-1"})
    assert invalid.status_code == 422
    response = client.post(f"{path}/calculate", json={"fuel_kg": "6000"}).raise_for_status().json()
    assert response["registered"] == 1 and response["missing"] == 0
    assert response["calculation"]["payload"] == "95.50"
    assert response["calculation"]["weight_excess"] == "5.50"
    assert any("перевес 5.50 кг" in row["message"] for row in client.get("/api/flight-notices").json())
    before = response["calculation"]["id"]
    assert client.post(f"{path}/confirm", json={"calculation_id": before}).status_code == 409
    assert client.post(f"{path}/calculate", json={"fuel_kg": "6000"}).json()["calculation"]["id"] == before
    bag = response["bags"][0]["id"]
    action = f"{path}/baggage/{bag}/offload"
    payload = {"calculation_id": before, "confirmed": True}
    assert client.put(f"{path}/baggage/{bag}", json={"zone": "offload"}).status_code == 422
    assert client.post(f"{path}/baggage/{bag + 1}/offload", json=payload).status_code == 404
    assert client.post(action, json={**payload, "confirmed": False}).status_code == 422
    assert client.post(action, json={**payload, "calculation_id": before + 1}).status_code == 409
    changed = client.post(action, json=payload).raise_for_status().json()
    assert changed["calculation"]["stale"]
    assert client.post(f"{path}/confirm", json={"calculation_id": before}).status_code == 409
    recalculated = client.post(f"{path}/calculate", json={"fuel_kg": "6000"}).raise_for_status().json()["calculation"]
    assert recalculated["payload"] == "75.00" and recalculated["weight_ok"] and recalculated["cg_ok"]
    confirmed = client.post(f"{path}/confirm", json={"calculation_id": recalculated["id"]}).raise_for_status().json()
    assert confirmed["calculation"]["confirmed"]
    with Session(engine) as db:
        replacement_id = db.scalar(select(AircraftType.id).where(AircraftType.name == "Airbus A321"))
    replacement = client.put(f"{path}/aircraft", json={"aircraft_type_id": replacement_id}).raise_for_status().json()
    assert replacement["flight"]["aircraft_type"]["id"] == replacement_id
    assert replacement["calculation"]["stale"]
    assert replacement["bags"][0]["zone"] == "offload"
    client.put(f"{path}/baggage/{bag}", json={"zone": "rear"}).raise_for_status()
    normal = client.post(f"{path}/calculate", json={"fuel_kg": "6000"}).raise_for_status().json()
    assert normal["calculation"]["weight_ok"] and normal["calculation"]["cg_ok"]
    assert client.post(action, json={**payload, "calculation_id": normal["calculation"]["id"]}).status_code == 409
    assert client.get(path).json()["baggage_weight"] == "20.50"


def test_crew_assignment_rechecks_rest_skips_excluded_and_delivers_inbox(client, credentials, flights_for_operations, engine):
    first, second = flights_for_operations
    path = f"/api/crew/flights/{first['id']}"
    assert client.get(path).status_code == 403
    with Session(engine) as db, db.begin():
        occupied = db.scalar(select(CrewProfile).where(CrewProfile.staff_code == "captain-01"))
        recipient = db.scalar(select(CrewProfile).where(CrewProfile.staff_code == "captain-02"))
        employee_id = recipient.employee_id
        blocked_id = occupied.employee_id

    login(client, credentials, "hr")
    assert client.get("/api/load-control/flights").status_code == 403
    day = first["scheduled_departure"][:10]
    duty_record = {
        "employee_id": blocked_id, "origin_code": "SVO", "destination_code": "SVO",
        "starts_at": f"{day}T05:00", "ends_at": f"{day}T08:00",
    }
    recorded = client.post("/api/crew/timetable", json=duty_record).raise_for_status().json()
    assert len(recorded["periods"]) == 1
    assert client.post("/api/crew/timetable", json=duty_record).json()["periods"] == recorded["periods"]
    assert client.post("/api/crew/timetable", json={**duty_record, "ends_at": f"{day}T09:00"}).status_code == 409
    proposal = client.post(f"{path}/suggest").raise_for_status().json()
    assert not proposal["missing"] and sum(proposal["required"].values()) == len(proposal["members"])
    assert any(item["id"] == blocked_id and "смен" in item["reason"] for item in proposal["excluded"])
    selected = [member["id"] for member in proposal["members"]]
    assert employee_id in selected and blocked_id not in selected
    assert client.post(f"{path}/approve", json={"employees": selected[:-1]}).status_code == 422
    assert client.post(f"{path}/approve", json={"employees": [blocked_id, *selected[1:]]}).status_code == 409

    result = client.post(f"{path}/approve", json={"employees": selected}).raise_for_status().json()
    assert result["approved"] and len(result["notifications"]) == len(selected)
    periods = client.get("/api/crew/timetable").raise_for_status().json()["periods"]
    assigned = [item for item in periods if item["flight_number"] == first["flight_number"]]
    assert len(assigned) == len(selected)
    assert len({item["id"] for item in periods}) == len(periods)
    assert all(item["start"].startswith(f"{day}T07:00") and item["end"].startswith(f"{day}T10:30") for item in assigned)
    assert len([item for item in periods if item["flight_number"] is None]) == 1
    assert client.post(f"{path}/approve", json={"employees": selected}).json()["notifications"] == result["notifications"]
    second_path = f"/api/crew/flights/{second['id']}"
    next_proposal = client.post(f"{second_path}/suggest").raise_for_status().json()
    assert not set(selected).intersection(member["id"] for member in next_proposal["options"])
    with Session(engine) as db, db.begin():
        cabin_ids = select(CrewProfile.employee_id).where(CrewProfile.duty == "cabin")
        db.execute(update(Certificate).where(Certificate.employee_id.in_(cabin_ids)).values(expires_on=date(2020, 1, 1)))
    shortage = client.post(f"{second_path}/suggest").raise_for_status().json()
    assert shortage["missing"]["cabin"] == shortage["required"]["cabin"]
    assert any("сертификата" in item["reason"] for item in shortage["excluded"])

    assert client.get("/api/crew/inbox").status_code == 401
    link = client.post(f"{path}/members/{employee_id}/inbox-link").raise_for_status().json()["href"]
    headers = {"Authorization": "Bearer " + link.rsplit("/", 1)[-1]}
    inbox = client.get("/api/crew/inbox", headers=headers).raise_for_status().json()
    assert len(inbox["messages"]) == 1
    message = inbox["messages"][0]
    assert first["flight_number"] in message["message"] and message["read_at"] is None
    other = next(item["id"] for item in result["notifications"] if item["id"] != message["id"])
    assert client.post(f"/api/crew/inbox/{other}/read", headers=headers).status_code == 404
    assert client.post(f"/api/crew/inbox/{message['id']}/read", headers=headers).status_code == 204
    assert next(item for item in client.get(path).json()["notifications"] if item["id"] == message["id"])["read_at"]
    login(client, credentials, "dispatcher")
    assert client.get(f"/api/load-control/flights/{first['id']}").json()["approved_crew_count"] == len(selected)


def test_crew_airport_is_rechecked_before_approval(client, credentials, flight_payload, flights_for_operations):
    first, _ = flights_for_operations
    day = first["scheduled_departure"][:10]

    def evening_flight(number, origin, destination):
        return client.post("/api/flights", json={
            **flight_payload, "flight_number": number, "origin_code": origin, "destination_code": destination,
            "scheduled_departure": f"{day}T20:00", "scheduled_arrival": f"{day}T22:00", "fare": "5400",
        }).raise_for_status().json()

    same_airport = evening_flight("АС 823", "KZN", "SVO")
    other_airport = evening_flight("АС 824", "SVO", "KUF")
    login(client, credentials, "hr")
    first_url = f"/api/crew/flights/{first['id']}"
    other_url = f"/api/crew/flights/{other_airport['id']}"
    same_url = f"/api/crew/flights/{same_airport['id']}"
    def ids(result):
        return [member["id"] for member in result["members"]]

    initially_eligible = ids(client.post(f"{other_url}/suggest").raise_for_status().json())
    first_crew = ids(client.post(f"{first_url}/suggest").raise_for_status().json())
    assert initially_eligible == first_crew
    client.post(f"{first_url}/approve", json={"employees": first_crew}).raise_for_status()

    revised = client.post(f"{other_url}/suggest").raise_for_status().json()
    reasons = {item["id"]: item["reason"] for item in revised["excluded"]}
    assert all("заканчивается в аэропорту KZN" in reasons[employee] and "из SVO" in reasons[employee]
               for employee in first_crew)
    assert set(first_crew).isdisjoint(item["id"] for item in revised["options"])
    rejected = client.post(f"{other_url}/approve", json={"employees": initially_eligible})
    assert rejected.status_code == 409
    assert "KZN" in rejected.json()["detail"] and "SVO" in rejected.json()["detail"]

    returning = client.post(f"{same_url}/suggest").raise_for_status().json()
    assert ids(returning) == first_crew
    assert client.post(f"{same_url}/approve", json={"employees": first_crew}).raise_for_status().json()["approved"]
