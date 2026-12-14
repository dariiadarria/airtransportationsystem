from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from re import compile, sub
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aviapro.disruption_models import FlightDisruption
from aviapro.errors import invalid_fields
from aviapro.models import (
    ACTIVE_BOOKING_STATUSES,
    AircraftType,
    Airport,
    Booking,
    Flight,
    FlightNotice,
    FlightStatus,
)
from aviapro.operations_models import Crew
from aviapro.schemas import FlightInput, FlightView

FLIGHT_NUMBER = compile(r"([A-ZА-ЯЁ0-9]{2})([0-9]{1,4})")


@dataclass(frozen=True)
class ScheduleTimes:
    departure: datetime
    arrival: datetime


def normalize_flight_number(value: str) -> str:
    match = FLIGHT_NUMBER.fullmatch(sub(r"\s+", "", value).upper())
    if not match or match[1].isdigit():
        raise ValueError("Укажите код авиакомпании и номер рейса, например АС 204.")
    return f"{match[1]} {match[2]}"


def utc_at_airport(value: datetime, time_zone: str) -> datetime:
    if value.tzinfo is not None or not 1900 <= value.year < 9999:
        raise ValueError("Укажите местную дату и время аэропорта.")
    zone = ZoneInfo(time_zone)
    candidates = {
        instant
        for fold in (0, 1)
        if (instant := value.replace(tzinfo=zone, fold=fold).astimezone(timezone.utc))
        .astimezone(zone)
        .replace(tzinfo=None) == value
    }
    if len(candidates) != 1:
        raise ValueError("Укажите однозначное местное время с учётом часового пояса.")
    return candidates.pop()


def validate_times(
    departure: datetime, arrival: datetime, origin: Airport, destination: Airport
) -> ScheduleTimes:
    instants: dict[str, datetime] = {}
    errors: dict[str, str] = {}
    for field, local_time, airport in (
        ("scheduled_departure", departure, origin),
        ("scheduled_arrival", arrival, destination),
    ):
        try:
            instants[field] = utc_at_airport(local_time, airport.time_zone)
        except ValueError as exc:
            errors[field] = str(exc)
    if errors:
        raise invalid_fields(errors)
    times = ScheduleTimes(instants["scheduled_departure"], instants["scheduled_arrival"])
    if times.arrival <= times.departure:
        raise invalid_fields({"scheduled_arrival": "Время прилёта должно быть позже времени вылета."})
    return times


def find_flight(db: Session, flight_id: int, *, lock: bool = False) -> Flight:
    query = select(Flight).where(Flight.id == flight_id)
    if lock:
        query = query.with_for_update(of=Flight)
    flight = db.scalar(query)
    if flight is None:
        raise HTTPException(status_code=404, detail="Рейс не найден.")
    return flight


def save_flight(
    db: Session, payload: FlightInput, actor_id: int, flight: Flight | None = None
) -> FlightView:
    errors: dict[str, str] = {}
    try:
        number = normalize_flight_number(payload.flight_number)
    except ValueError as exc:
        errors["flight_number"] = str(exc)
        number = ""

    origin = db.get(Airport, payload.origin_code)
    destination = db.get(Airport, payload.destination_code)
    aircraft_type = db.get(AircraftType, payload.aircraft_type_id)
    if origin is None:
        errors["origin_code"] = "Выберите аэропорт вылета из справочника."
    if destination is None:
        errors["destination_code"] = "Выберите аэропорт прилёта из справочника."
    elif payload.origin_code == payload.destination_code:
        errors["destination_code"] = "Аэропорты вылета и прилёта должны отличаться."
    if aircraft_type is None:
        errors["aircraft_type_id"] = "Выберите тип воздушного судна из справочника."
    if errors:
        raise invalid_fields(errors)

    times = validate_times(payload.scheduled_departure, payload.scheduled_arrival, origin, destination)
    values = {
        "flight_number": number,
        "origin_code": origin.code,
        "destination_code": destination.code,
        "aircraft_type_id": aircraft_type.id,
        "scheduled_departure": times.departure,
        "scheduled_arrival": times.arrival,
        "fare": payload.fare,
    }
    creating = flight is None
    if flight is None:
        flight = Flight(**values)
        db.add(flight)
    else:
        if flight.archived_at is not None:
            raise HTTPException(409, "Архивный рейс нельзя редактировать.")
        if "fare" not in payload.model_fields_set:
            values["fare"] = flight.fare
        if all(getattr(flight, name) == value for name, value in values.items()):
            return flight_view(flight)
        crew_fields = ("flight_number", "origin_code", "destination_code", "aircraft_type_id", "scheduled_departure", "scheduled_arrival")
        crew_changes = [field for field in crew_fields if getattr(flight, field) != values[field]]
        if crew_changes and db.scalar(select(Crew.id).where(Crew.flight_id == flight.id)) is not None:
            raise invalid_fields({
                field: "У рейса утверждён экипаж. Изменение назначения или расписания требует корректировки экипажа."
                for field in crew_changes
            })
        protected = ("origin_code", "destination_code", "aircraft_type_id")
        changed = [name for name in protected if getattr(flight, name) != values[name]]
        if changed and db.scalar(
            select(Booking.id).where(
                Booking.flight_id == flight.id, Booking.status.in_(ACTIVE_BOOKING_STATUSES)
            ).limit(1)
        ) is not None:
            raise invalid_fields({
                name: "При действующих бронированиях нельзя изменить маршрут или тип ВС."
                for name in changed
            })
        for name, value in values.items():
            setattr(flight, name, value)

    try:
        db.flush()
        action = "Создан рейс" if creating else "Обновлён рейс"
        db.add(
            FlightNotice(
                flight_id=flight.id,
                actor_id=actor_id,
                message=f"{action} {number} · {origin.city} → {destination.city}.",
            )
        )
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        if getattr(getattr(exc.orig, "diag", None), "constraint_name", None) == "uq_flights_number":
            raise invalid_fields({"flight_number": "Рейс с таким номером уже существует."}) from exc
        raise
    db.refresh(flight)
    return flight_view(flight)


def change_status(db: Session, flight: Flight, status: str, actor_id: int) -> FlightView:
    if flight.archived_at is not None:
        raise HTTPException(409, "Изменение статуса архивного рейса недоступно.")
    if flight.status == status:
        return flight_view(flight)
    if flight.status in (FlightStatus.DEPARTED, FlightStatus.CANCELLED):
        raise HTTPException(409, "Рейс уже завершён или отменён.")
    if status in (FlightStatus.DELAYED, FlightStatus.CANCELLED):
        raise HTTPException(409, "Укажите причину и обработайте пассажиров в разделе «Управление рейсами».")
    departure_time = flight.estimated_departure or flight.scheduled_departure
    if departure_time > datetime.now(timezone.utc):
        raise HTTPException(409, "Время вылета ещё не наступило. Дождитесь планового или расчётного времени.")
    if db.scalar(select(FlightDisruption.id).where(
        FlightDisruption.flight_id == flight.id, FlightDisruption.confirmed_at.is_(None)
    )) is not None:
        raise HTTPException(409, "Сначала завершите обработку задержки.")
    flight.status = status
    flight.actual_departure = datetime.now(timezone.utc).replace(second=0, microsecond=0)
    db.add(FlightNotice(
        flight_id=flight.id, actor_id=actor_id,
        message=f"Рейс {flight.flight_number} вылетел.",
    ))
    db.commit()
    return flight_view(flight)


def record_actuals(db: Session, flight: Flight, payload) -> FlightView:
    if flight.status != FlightStatus.DEPARTED:
        raise HTTPException(409, "Фактическое время можно указать для вылетевшего рейса.")
    try:
        departure = utc_at_airport(payload.departure, flight.origin.time_zone)
        arrival = utc_at_airport(payload.arrival, flight.destination.time_zone) if payload.arrival else None
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    if arrival is not None and arrival <= departure:
        raise HTTPException(422, "Фактический прилёт должен быть позже вылета.")
    if (arrival or departure) > datetime.now(timezone.utc):
        raise HTTPException(422, "Фактическое время не может быть в будущем.")
    if flight.actual_arrival is not None and arrival is None:
        raise HTTPException(422, "Укажите ранее зарегистрированное время прилёта.")
    flight.actual_departure = departure
    flight.actual_arrival = arrival
    db.commit()
    return flight_view(flight)


def archive_flight(db: Session, flight: Flight, actor_id: int) -> None:
    if flight.archived_at is not None:
        return
    if flight.status != FlightStatus.CANCELLED:
        raise HTTPException(409, "В архив можно перенести только отменённый рейс.")
    if db.scalar(select(FlightDisruption.id).where(
        FlightDisruption.flight_id == flight.id, FlightDisruption.confirmed_at.is_(None)
    )) is not None:
        raise HTTPException(409, "Сначала завершите перебронирование пассажиров.")
    flight.archived_at = datetime.now(timezone.utc)
    db.add(FlightNotice(
        flight_id=flight.id, actor_id=actor_id,
        message=f"Отменённый рейс {flight.flight_number} перенесён в архив.",
    ))
    db.commit()


def list_flights(db: Session, day: date | None = None, *, archived: bool = False) -> list[FlightView]:
    visibility = Flight.archived_at.is_not(None) if archived else Flight.archived_at.is_(None)
    query = select(Flight).where(visibility).order_by(Flight.scheduled_departure, Flight.id)
    if day is not None:
        lower = datetime.combine(day, time.min, timezone.utc) - timedelta(days=1)
        upper = lower + timedelta(days=3)
        query = query.where(Flight.scheduled_departure >= lower, Flight.scheduled_departure < upper)
    flights = [flight_view(flight) for flight in db.scalars(query)]
    if day is None:
        return flights
    return [flight for flight in flights if flight.scheduled_departure.date() == day]


def flight_view(flight: Flight) -> FlightView:
    return FlightView(
        id=flight.id,
        flight_number=flight.flight_number,
        origin=flight.origin,
        destination=flight.destination,
        aircraft_type=flight.aircraft_type,
        scheduled_departure=flight.scheduled_departure.astimezone(ZoneInfo(flight.origin.time_zone)),
        actual_departure=flight.actual_departure.astimezone(ZoneInfo(flight.origin.time_zone)) if flight.actual_departure else None,
        actual_arrival=flight.actual_arrival.astimezone(ZoneInfo(flight.destination.time_zone)) if flight.actual_arrival else None,
        scheduled_arrival=flight.scheduled_arrival.astimezone(ZoneInfo(flight.destination.time_zone)),
        status=flight.status,
        archived_at=flight.archived_at,
        estimated_departure=flight.estimated_departure.astimezone(ZoneInfo(flight.origin.time_zone))
        if flight.estimated_departure else None,
        fare=flight.fare,
    )
