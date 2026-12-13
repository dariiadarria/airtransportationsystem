from concurrent.futures import ThreadPoolExecutor
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO

import pytest
from pypdf import PdfReader

from aviapro import checkin_documents
from aviapro.checkin import overweight, recommend_place
from aviapro.models import SeatPosition

DETAILS = {
    "full_name": "Орлова Анна Игоревна",
    "passport_number": "45 18 123456",
    "email": "anna@example.com",
    "phone": "+7 900 000-00-01",
}


def login(client, credentials, role):
    client.post("/api/session", json=credentials(role)).raise_for_status()


def issue_ticket(client, credentials, flight, account="passenger"):
    login(client, credentials, account)
    booking = client.post(
        "/api/passenger/bookings", json={**DETAILS, "flight_id": flight["id"]}
    ).raise_for_status().json()
    paid = client.post(
        f"/api/passenger/bookings/{booking['reference']}/pay", json={"method": "demo-approved"}
    ).raise_for_status().json()
    return paid["ticket"]["ticket_number"]


@pytest.fixture
def registration(client, credentials, flight_payload):
    day = date.today() + timedelta(days=2)
    flight = client.post("/api/flights", json={
        **flight_payload, "destination_code": "KZN", "fare": "5490",
        "scheduled_departure": f"{day}T08:30", "scheduled_arrival": f"{day}T10:00",
    }).raise_for_status().json()
    ticket = issue_ticket(client, credentials, flight)
    return flight, ticket


def open_registration(client, credentials, flight):
    login(client, credentials, "dispatcher")
    response = client.post(f"/api/flights/{flight['id']}/open-registration").raise_for_status()
    assert response.json()["status"] == "check_in"
    login(client, credentials, "checkin")
    return f"/api/check-in/flights/{flight['id']}"


def assign_seat(client, path):
    checked = client.get(path).raise_for_status().json()
    recommended = checked["recommended_seat"]
    assert recommended in checked["available_seats"]
    return client.put(f"{path}/seat", json={"seat_number": recommended}).raise_for_status().json()


def test_training_recommendation_balances_existing_moment():
    available = [
        SeatPosition(aircraft_type_id=1, position=1, seat_number="1A", arm_m=Decimal("-1.6")),
        SeatPosition(aircraft_type_id=1, position=2, seat_number="2A", arm_m=Decimal("0")),
        SeatPosition(aircraft_type_id=1, position=3, seat_number="3A", arm_m=Decimal("0.8")),
    ]
    assert recommend_place(available, []) == "2A"
    assert recommend_place(available, [Decimal("1.45")]) == "1A"
    assert recommend_place(available, [Decimal("-0.7")]) == "3A"
    assert recommend_place(available, [None]) is None
    assert recommend_place([], []) is None


def test_overweight_uses_sum_and_exact_decimal_precision():
    assert overweight([]) == 0
    assert overweight([Decimal("12.18"), Decimal("10.82")]) == 0
    assert overweight([Decimal("12.18"), Decimal("10.83")]) == Decimal("0.01")


def test_manifest_access_and_ticket_lookup(client, credentials, registration):
    flight, ticket = registration
    endpoint = f"/api/check-in/flights/{flight['id']}"
    assert client.get("/api/check-in/flights").status_code == 403
    assert client.post(f"/api/flights/{flight['id']}/open-registration").status_code == 403
    login(client, credentials, "checkin")
    assert client.get("/api/check-in/flights").json() == []
    assert client.get(f"{endpoint}/passengers").status_code == 409
    assert client.post(f"/api/flights/{flight['id']}/open-registration").status_code == 403
    open_registration(client, credentials, flight)
    assert [row["id"] for row in client.get("/api/check-in/flights").json()] == [flight["id"]]
    result = client.get(f"{endpoint}/passengers").raise_for_status().json()
    assert result["passengers"] == [{
        "full_name": DETAILS["full_name"], "ticket_number": ticket, "status": "ticketed", "seat_number": None,
    }]
    assert client.post(f"{endpoint}/lookup", json={"method": "ticket", "code": "8X123"}).status_code == 422
    missing_ticket = "1111111111111" if ticket != "1111111111111" else "2222222222222"
    assert client.post(f"{endpoint}/lookup", json={"method": "ticket", "code": missing_ticket}).status_code == 404
    assert client.post(f"{endpoint}/lookup", json={"method": "barcode", "code": ticket}).status_code == 422
    result = client.post(f"{endpoint}/lookup", json={"method": "ticket", "code": ticket}).raise_for_status().json()
    assert result["passenger"]["ticket_number"] == ticket
    assert result["recommended_seat"]


def test_baggage_documents_and_pass_lookup(client, credentials, registration):
    flight, ticket = registration
    endpoint = open_registration(client, credentials, flight)
    path = f"{endpoint}/passengers/{ticket}"
    assert client.get(f"{path}/boarding-pass.pdf").status_code == 409
    assert client.post(f"{path}/complete", json={}).status_code == 409
    assert client.put(f"{path}/baggage", json={"weights": ["5"]}).status_code == 409
    seat = assign_seat(client, path)["passenger"]["seat_number"]
    assert client.put(f"{path}/seat", json={"seat_number": "999Z"}).status_code == 409
    assert client.post(f"{path}/complete", json={}).status_code == 409
    for invalid in ("-1", "5 кг", "0", "0.001", "11111.00"):
        assert client.put(f"{path}/baggage", json={"weights": [invalid]}).status_code == 422
    assert client.put(f"{path}/baggage", json={"weights": ["1"] * 11}).status_code == 422
    assert client.put(f"{path}/baggage", json={"weights": ["21", "4.25"]}).status_code == 422
    saved = client.put(
        f"{path}/baggage", json={"weights": ["21", "4.25"], "excess_confirmed": True}
    ).raise_for_status().json()
    assert saved["baggage_recorded"] and saved["excess_confirmed"]
    assert [Decimal(bag["weight_kg"]) for bag in saved["baggage"]] == [Decimal("21"), Decimal("4.25")]

    result = client.post(f"{path}/complete", json={}).raise_for_status().json()
    assert result["passenger"]["status"] == "checked_in"
    assert result["passenger"]["seat_number"] == seat
    tags = {bag["tag_number"] for bag in result["baggage"]}
    assert len(tags) == 2 and all(number.isdigit() and len(number) == 12 for number in tags)
    assert result == client.post(f"{path}/complete", json={}).raise_for_status().json()
    assert client.put(f"{path}/seat", json={"seat_number": seat}).status_code == 409
    assert client.put(f"{path}/baggage", json={"weights": []}).status_code == 409

    pdf = client.get(f"{path}/boarding-pass.pdf").raise_for_status()
    assert pdf.headers["content-type"] == "application/pdf"
    content = PdfReader(BytesIO(pdf.content)).pages[0].extract_text()
    assert all(value in content for value in (ticket, seat, DETAILS["full_name"], result["boarding_pass_barcode"]))
    labels = client.get(f"{path}/baggage-tags.pdf").raise_for_status()
    pages = PdfReader(BytesIO(labels.content)).pages
    assert len(pages) == 2
    for number in tags:
        assert any(number in page.extract_text() for page in pages)
        code = client.get(f"{path}/tags/{number}.svg").raise_for_status()
        assert code.headers["content-type"] == "image/svg+xml"
        assert "<svg" in code.text
    by_barcode = client.post(f"{endpoint}/lookup", json={
        "method": "barcode", "code": result["boarding_pass_barcode"].lower(),
    }).raise_for_status().json()
    assert by_barcode == result
    assert client.get(f"{endpoint}/passengers").json()["passengers"] == [result["passenger"]]


def test_document_failure_keeps_weights_and_allows_manual_label(client, credentials, registration, monkeypatch):
    flight, ticket = registration
    endpoint = open_registration(client, credentials, flight)
    path = f"{endpoint}/passengers/{ticket}"
    assign_seat(client, path)
    client.put(f"{path}/baggage", json={"weights": ["4.25"]}).raise_for_status()

    def fail_generation(*_):
        raise ValueError("Ошибка печати")

    with monkeypatch.context() as patch:
        patch.setattr(checkin_documents, "baggage_labels_pdf", fail_generation)
        error = client.post(f"{path}/complete", json={})
        assert error.status_code == 503
        assert error.json()["detail"]["code"] == "baggage_label_failed"
        assert client.post(f"{path}/complete", json={"manual_labels": True}).status_code == 409
        repeated = client.post(f"{path}/complete", json={})
        assert repeated.status_code == 503
        assert repeated.json()["detail"]["code"] == "manual_labels_allowed"
        saved = client.get(path).raise_for_status().json()
        assert saved["manual_labels_allowed"] and saved["baggage_recorded"] and saved["baggage"] == [{"weight_kg": "4.25", "tag_number": None}]
        assert saved["passenger"]["status"] == "seated" and saved["boarding_pass_barcode"] is None
        result = client.post(f"{path}/complete", json={"manual_labels": True}).raise_for_status().json()
    assert result["manual_labels"] and result["baggage"][0]["tag_number"]
    assert client.get(f"{path}/baggage-tags.pdf").status_code == 200


def test_concurrent_seat_assignment_and_passenger_without_baggage(client, credentials, registration):
    flight, ticket_one = registration
    ticket_two = issue_ticket(client, credentials, flight, "passenger2")
    endpoint = open_registration(client, credentials, flight)
    paths = [f"{endpoint}/passengers/{ticket}" for ticket in (ticket_one, ticket_two)]
    seats = set.intersection(*(set(client.get(path).json()["available_seats"]) for path in paths))
    seat = sorted(seats)[-1]

    with ThreadPoolExecutor(max_workers=2) as workers:
        responses = list(workers.map(lambda path: client.put(f"{path}/seat", json={"seat_number": seat}), paths))
    assert sorted(response.status_code for response in responses) == [200, 409]
    winner = next(path for path, response in zip(paths, responses) if response.is_success)
    client.put(f"{winner}/baggage", json={"weights": []}).raise_for_status()
    result = client.post(f"{winner}/complete", json={}).raise_for_status().json()
    assert result["passenger"]["status"] == "checked_in" and not result["baggage"]
    assert client.get(f"{winner}/boarding-pass.pdf").status_code == 200
    assert client.get(f"{winner}/baggage-tags.pdf").status_code == 404
