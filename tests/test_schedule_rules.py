from datetime import datetime, timezone

import pytest
from fastapi import HTTPException

from aviapro.models import Airport
from aviapro.schedule import normalize_flight_number, utc_at_airport, validate_times


@pytest.mark.parametrize(
    ("value", "expected"),
    [(" ас204 ", "АС 204"), ("su\t105", "SU 105"), ("s7110", "S7 110")],
)
def test_normalizes_flight_number(value, expected):
    assert normalize_flight_number(value) == expected


@pytest.mark.parametrize("value", ["204", "AS", "1234", "AS 12345", "AS-204"])
def test_rejects_malformed_flight_number(value):
    with pytest.raises(ValueError):
        normalize_flight_number(value)


def test_times_are_compared_in_utc_for_different_airports():
    origin = Airport(code="UFA", name="Уфа", city="Уфа", time_zone="Asia/Yekaterinburg")
    destination = Airport(code="SVO", name="Шереметьево", city="Москва", time_zone="Europe/Moscow")

    times = validate_times(
        datetime(2026, 12, 18, 11, 0), datetime(2026, 12, 18, 10, 30), origin, destination
    )

    assert times.departure == datetime(2026, 12, 18, 6, 0, tzinfo=timezone.utc)
    assert times.arrival == datetime(2026, 12, 18, 7, 30, tzinfo=timezone.utc)


def test_rejects_arrival_before_departure_in_utc():
    origin = Airport(code="SVO", name="Шереметьево", city="Москва", time_zone="Europe/Moscow")
    destination = Airport(code="UFA", name="Уфа", city="Уфа", time_zone="Asia/Yekaterinburg")

    with pytest.raises(HTTPException) as problem:
        validate_times(
            datetime(2026, 12, 18, 10, 0), datetime(2026, 12, 18, 11, 0), origin, destination
        )

    assert problem.value.status_code == 422
    assert "scheduled_arrival" in problem.value.detail["fields"]


@pytest.mark.parametrize("hour", [2, 3])
def test_local_time_resolves_to_single_valid_instant(hour):
    instant = utc_at_airport(datetime(2026, 4, 1, hour), "Europe/Moscow")
    assert instant.hour == (hour - 3) % 24


@pytest.mark.parametrize("value", [datetime(2026, 3, 29, 2, 30), datetime(2026, 10, 25, 2, 30)])
def test_rejects_missing_or_ambiguous_time_when_clocks_change(value):
    with pytest.raises(ValueError):
        utc_at_airport(value, "Europe/Berlin")
