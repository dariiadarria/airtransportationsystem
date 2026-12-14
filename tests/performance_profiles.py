from concurrent.futures import ThreadPoolExecutor
from time import perf_counter

from test_checkin import DETAILS, assign_seat, login, open_registration
from test_disruptions import timed_flights


def test_local_search_booking_and_checkin_response_times(client, credentials, flight_payload):
    login(client, credentials, "dispatcher")
    day, create = timed_flights(client, flight_payload)
    flight = create("АС 583", "08:00")
    login(client, credentials, "passenger")

    def search():
        started = perf_counter()
        response = client.get("/api/passenger/flights", params={
            "origin_code": "SVO", "destination_code": "KZN", "day": str(day),
        }).raise_for_status()
        assert any(item["id"] == flight["id"] for item in response.json())
        return perf_counter() - started

    with ThreadPoolExecutor(max_workers=4) as workers:
        search_max = max(workers.map(lambda _: search(), range(12)))

    started = perf_counter()
    booked = client.post("/api/passenger/bookings", json={
        **DETAILS, "flight_id": flight["id"],
    }).raise_for_status().json()
    booking_time = perf_counter() - started

    paid = client.post(f"/api/passenger/bookings/{booked['reference']}/pay", json={
        "method": "demo-approved",
    }).raise_for_status().json()
    base = open_registration(client, credentials, flight)
    ticket = f"{base}/passengers/{paid['ticket']['ticket_number']}"
    started = perf_counter()
    assign_seat(client, ticket)
    client.put(f"{ticket}/baggage", json={"weights": ["16.5"]}).raise_for_status()
    client.post(f"{ticket}/complete", json={}).raise_for_status()
    result = client.get(f"{ticket}/baggage-tags.pdf").raise_for_status()
    checkin_time = perf_counter() - started
    assert result.content.startswith(b"%PDF")
    print(f"PR-01 search: max {search_max:.3f}s (12 requests / 4 workers)")
    print(f"PR-01 booking: {booking_time:.3f}s")
    print(f"PR-02 check-in + baggage tag PDF: {checkin_time:.3f}s")
    assert search_max <= 2 and booking_time <= 2
    assert checkin_time <= 5
