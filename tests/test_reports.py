from datetime import date, datetime, timedelta, timezone
from io import BytesIO

from openpyxl import load_workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from aviapro.models import Flight, FlightNotice
from aviapro.operations_models import LoadCalculation
from test_checkin import login
from test_disruptions import ticketed, timed_flights


def test_reports_store_snapshots_and_export_all_three_types(client, credentials, flight_payload, engine):
    login(client, credentials, "dispatcher")
    day, create = timed_flights(client, flight_payload)
    flight = create("АС 581", "08:00")
    ticketed(client, credentials, flight)
    login(client, credentials, "dispatcher")
    report_input = {"start": str(day), "end": str(day)}
    assert client.post("/api/reports", json=report_input | {"kind": "departures"}).json() == {"report": None}
    actuals = f"/api/flights/{flight['id']}/actuals"
    yesterday = date.today() - timedelta(days=1)
    times = {"departure": f"{yesterday}T08:03", "arrival": f"{yesterday}T10:06"}
    assert client.put(actuals, json=times).status_code == 409
    assert client.put(f"/api/flights/{flight['id']}/status", json={"status": "departed"}).status_code == 409
    with Session(engine) as db, db.begin():
        past_flight = db.get(Flight, flight["id"])
        past_flight.scheduled_departure = datetime.combine(yesterday, datetime.min.time(), timezone.utc) + timedelta(hours=5)
        past_flight.scheduled_arrival = past_flight.scheduled_departure + timedelta(hours=2)
    report_input = {"start": str(yesterday), "end": str(yesterday)}
    client.put(f"/api/flights/{flight['id']}/status", json={"status": "departed"}).raise_for_status()
    assert client.put(actuals, json=times | {"arrival": f"{yesterday}T07:59"}).status_code == 422
    assert client.put(actuals, json={"departure": f"{day}T08:00"}).status_code == 422
    client.put(actuals, json=times).raise_for_status()

    with Session(engine) as db, db.begin():
        actor = db.scalar(select(FlightNotice.actor_id).where(FlightNotice.flight_id == flight["id"]).limit(1))
        db.add(LoadCalculation(
            flight_id=flight["id"], actor_id=actor, input_hash="x" * 64,
            result={"cg_ok": True, "weight_ok": False},
        ))

    for kind in ("departures", "commercial", "safety"):
        report = client.post("/api/reports", json=report_input | {"kind": kind}).raise_for_status().json()["report"]
        assert report["rows"][0][1] == "АС 581"
        url = f"/api/reports/{report['id']}"
        assert client.get(url).raise_for_status().json() == report
        assert client.get(f"{url}/export/pdf").raise_for_status().content.startswith(b"%PDF")
        excel = client.get(f"{url}/export/xlsx").raise_for_status()
        workbook = load_workbook(BytesIO(excel.content), read_only=True)
        assert workbook.active["B4"].value == "АС 581"
        workbook.close()
        if kind == "departures":
            assert report["rows"][0][3].endswith("08:03")
            assert report["rows"][0][5].endswith("10:06")
            client.put(actuals, json=times | {"arrival": f"{yesterday}T10:10"}).raise_for_status()
            assert client.get(url).json() == report
        if kind == "commercial":
            assert report["totals"]["Оплачено мест"] == 1
        if kind == "safety":
            assert report["totals"]["Нарушения массы"] == 1
    assert len(client.get("/api/reports").raise_for_status().json()) == 3


def test_report_validation_and_dispatcher_access(client, credentials):
    args = {"kind": "departures", "start": "2026-02-01", "end": "2026-01-01"}
    assert client.get("/api/reports").status_code == 401
    for role in ("passenger", "hr", "checkin"):
        login(client, credentials, role)
        assert client.get("/api/reports").status_code == 403
        assert client.post("/api/reports", json=args).status_code == 403
        assert client.get("/api/reports/1/export/pdf").status_code == 403
    login(client, credentials, "dispatcher")
    assert client.post("/api/reports", json=args).status_code == 422
    assert client.post("/api/reports", json=args | {"start": "2026-02-30"}).status_code == 422
    assert client.post("/api/reports", json=args | {"start": "2026-01-01", "kind": "unknown"}).status_code == 422
    assert client.get("/api/reports/9999/export/xlsx").status_code == 404
    assert client.get("/api/reports/999999999999/export/xlsx").status_code == 422
