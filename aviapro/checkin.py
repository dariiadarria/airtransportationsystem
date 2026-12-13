from datetime import datetime, timezone
from decimal import Decimal
from re import compile
from secrets import randbelow, token_hex
from typing import Sequence

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from aviapro import checkin_documents
from aviapro.checkin_schemas import (
    BaggageInput,
    CheckInView,
    FlightManifest,
    ManifestPassenger,
    PassengerLookup,
    RegisteredBag,
)
from aviapro.models import (
    ACTIVE_BOOKING_STATUSES,
    BaggageItem,
    Booking,
    BookingStatus,
    CheckIn,
    Flight,
    FlightNotice,
    FlightStatus,
    SeatPosition,
    Ticket,
)
from aviapro.passenger_data import PassengerData
from aviapro.schedule import find_flight, flight_view

BAGGAGE_ALLOWANCE = Decimal("23")
TICKET_CODE = compile(r"[0-9]{13}")
BOARDING_CODE = compile(r"BP[0-9A-F]{16}")


def now() -> datetime:
    return datetime.now(timezone.utc)


def open_registration(db: Session, flight_id: int, actor_id: int) -> Flight:
    flight = find_flight(db, flight_id, lock=True)
    if flight.scheduled_departure <= now():
        raise HTTPException(status_code=409, detail="Плановое время вылета уже наступило.")
    if flight.status == FlightStatus.CHECK_IN:
        return flight
    if flight.status != FlightStatus.SCHEDULED:
        raise HTTPException(status_code=409, detail="Регистрацию можно открыть для запланированного рейса.")
    flight.status = FlightStatus.CHECK_IN
    db.add(FlightNotice(
        flight_id=flight.id,
        actor_id=actor_id,
        message=f"Открыта регистрация на рейс {flight.flight_number}.",
    ))
    db.commit()
    return flight


def registration_flights(db: Session) -> list[Flight]:
    return list(db.scalars(
        select(Flight)
        .where(Flight.status == FlightStatus.CHECK_IN, Flight.scheduled_departure > now())
        .order_by(Flight.scheduled_departure, Flight.id)
    ))


def open_flight(db: Session, flight_id: int, *, lock: bool = False) -> Flight:
    flight = find_flight(db, flight_id, lock=lock)
    if flight.status != FlightStatus.CHECK_IN or flight.scheduled_departure <= now():
        raise HTTPException(status_code=409, detail="Регистрация на этот рейс закрыта.")
    return flight


def passenger_row(
    booking: Booking, ticket_number: str, checkin: CheckIn | None, data: PassengerData
) -> ManifestPassenger:
    status = "ticketed"
    if checkin is not None:
        status = "checked_in" if checkin.checked_in_at else "seated"
    return ManifestPassenger(
        full_name=data.decrypt(booking.passenger).full_name,
        ticket_number=ticket_number,
        seat_number=booking.seat_number if checkin is not None else None,
        status=status,
    )


def flight_manifest(db: Session, flight: Flight, data: PassengerData) -> FlightManifest:
    rows = db.execute(
        select(Booking, Ticket.ticket_number, CheckIn)
        .join(Ticket, Ticket.booking_id == Booking.id)
        .outerjoin(CheckIn, CheckIn.booking_id == Booking.id)
        .where(Booking.flight_id == flight.id, Booking.status == BookingStatus.PAID)
        .order_by(Ticket.issued_at, Ticket.ticket_number)
    )
    return FlightManifest(
        flight=flight_view(flight),
        passengers=sorted(
            (passenger_row(booking, number, checkin, data) for booking, number, checkin in rows),
            key=lambda row: row.full_name.casefold(),
        ),
    )


def lookup_booking(
    db: Session, flight_id: int, method: str, code: str, *, lock: bool = False
) -> Booking:
    query = (
        select(Booking)
        .join(Ticket, Ticket.booking_id == Booking.id)
        .where(Booking.flight_id == flight_id, Booking.status == BookingStatus.PAID)
    )
    if method == "barcode":
        if not BOARDING_CODE.fullmatch(code.upper()):
            raise HTTPException(status_code=422, detail="Введите штрихкод посадочного талона.")
        query = query.join(CheckIn, CheckIn.booking_id == Booking.id).where(
            CheckIn.boarding_pass_barcode == code.upper()
        )
    else:
        if not TICKET_CODE.fullmatch(code):
            raise HTTPException(status_code=422, detail="Введите 13-значный номер билета.")
        query = query.where(Ticket.ticket_number == code)
    if lock:
        query = query.with_for_update(of=Booking)
    booking = db.scalar(query)
    if booking is None:
        raise HTTPException(
            status_code=404, detail="Пассажир с таким билетом не найден. Проверьте номер и выбранный рейс."
        )
    return booking


def find_passenger(db: Session, flight_id: int, lookup: PassengerLookup) -> Booking:
    return lookup_booking(db, flight_id, lookup.method, lookup.code)


def available_places(db: Session, flight: Flight, booking: Booking) -> list[SeatPosition]:
    occupied = select(Booking.seat_number).where(
        Booking.flight_id == flight.id, Booking.id != booking.id,
        Booking.status.in_(ACTIVE_BOOKING_STATUSES),
    )
    return list(db.scalars(
        select(SeatPosition)
        .where(SeatPosition.aircraft_type_id == flight.aircraft_type_id, SeatPosition.seat_number.not_in(occupied))
        .order_by(SeatPosition.position)
    ))


def recommend_place(
    places: Sequence[SeatPosition], registered_arms: Sequence[Decimal | None]
) -> str | None:
    if any(arm is None for arm in registered_arms):
        return None
    moment = sum((arm for arm in registered_arms if arm is not None), Decimal(0))
    candidates = [
        (abs(moment + place.arm_m), abs(place.arm_m), place.position, place.seat_number)
        for place in places if place.arm_m is not None
    ]
    return min(candidates)[-1] if candidates else None


def recommended_place(db: Session, flight: Flight, places: list[SeatPosition]) -> str | None:
    arms = list(db.scalars(
        select(SeatPosition.arm_m)
        .select_from(CheckIn)
        .join(Booking, Booking.id == CheckIn.booking_id)
        .outerjoin(SeatPosition, and_(
            SeatPosition.aircraft_type_id == flight.aircraft_type_id,
            SeatPosition.seat_number == Booking.seat_number,
        ))
        .where(Booking.flight_id == flight.id, CheckIn.checked_in_at.is_not(None))
    ))
    return recommend_place(places, arms)


def view(
    db: Session, flight: Flight, booking: Booking, data: PassengerData
) -> CheckInView:
    checkin = booking.check_in
    places: list[SeatPosition] = []
    recommended = None
    if checkin is None or checkin.checked_in_at is None:
        places = available_places(db, flight, booking)
        recommended = recommended_place(db, flight, places)
    return CheckInView(
        flight=flight_view(flight),
        passenger=passenger_row(booking, booking.ticket.ticket_number, checkin, data),
        available_seats=[place.seat_number for place in places],
        recommended_seat=recommended,
        baggage_allowance_kg=BAGGAGE_ALLOWANCE,
        baggage=[
            RegisteredBag(weight_kg=bag.weight_kg, tag_number=bag.tag_number)
            for bag in checkin.baggage
        ] if checkin else [],
        baggage_recorded=bool(checkin and checkin.baggage_recorded),
        excess_confirmed=bool(checkin and checkin.excess_confirmed),
        manual_labels_allowed=bool(checkin and checkin.label_failures >= 2),
        manual_labels=bool(checkin and checkin.manual_labels),
        checked_in_at=checkin.checked_in_at.astimezone(timezone.utc) if checkin and checkin.checked_in_at else None,
        boarding_pass_barcode=checkin.boarding_pass_barcode if checkin else None,
    )


def draft_checkin(booking: Booking) -> CheckIn:
    checkin = booking.check_in
    if checkin is None:
        raise HTTPException(status_code=409, detail="Сначала сохраните место пассажира.")
    if checkin.checked_in_at is not None:
        raise HTTPException(status_code=409, detail="Пассажир уже зарегистрирован.")
    return checkin


def select_seat(db: Session, flight: Flight, booking: Booking, seat_number: str) -> None:
    if booking.check_in is not None:
        draft_checkin(booking)
    if not any(place.seat_number == seat_number for place in available_places(db, flight, booking)):
        raise HTTPException(status_code=409, detail="Это место недоступно. Выберите другое свободное место.")
    booking.seat_number = seat_number
    if booking.check_in is None:
        booking.check_in = CheckIn()
    db.commit()


def overweight(weights: Sequence[Decimal]) -> Decimal:
    return max(Decimal(0), sum(weights, Decimal(0)) - BAGGAGE_ALLOWANCE)


def save_baggage(db: Session, booking: Booking, baggage: BaggageInput) -> None:
    checkin = draft_checkin(booking)
    excess = overweight(baggage.weights)
    if excess and not baggage.excess_confirmed:
        over = f"{excess.normalize():f}".replace(".", ",")
        raise HTTPException(status_code=422, detail=f"Превышение нормы на {over} кг. Подтвердите доплату вне системы.")
    checkin.baggage = [BaggageItem(weight_kg=weight) for weight in baggage.weights]
    checkin.label_failures = 0
    checkin.baggage_recorded = True
    checkin.excess_confirmed = bool(excess)
    db.commit()


def finish(
    db: Session, flight: Flight, booking: Booking, data: PassengerData,
    font_path: str | None, *, manual_labels: bool,
) -> CheckInView:
    checkin = booking.check_in
    if checkin and checkin.checked_in_at:
        return view(db, flight, booking, data)
    checkin = draft_checkin(booking)
    if not checkin.baggage_recorded:
        raise HTTPException(status_code=409, detail="Сначала сохраните вес багажа или укажите, что багажа нет.")
    if manual_labels and (not checkin.baggage or checkin.label_failures < 2):
        raise HTTPException(status_code=409, detail="Выдать бирку вручную можно после повторной ошибки печати.")

    printing_labels = False
    try:
        with db.begin_nested():
            checkin.checked_in_at = now()
            checkin.boarding_pass_barcode = f"BP{token_hex(8).upper()}"
            checkin.manual_labels = manual_labels
            for bag in checkin.baggage:
                bag.tag_number = str(10**11 + randbelow(9 * 10**11))

            db.flush()
            result = view(db, flight, booking, data)
            checkin_documents.boarding_pass_pdf(result, font_path)
            if result.baggage and not manual_labels:
                printing_labels = True
                checkin_documents.baggage_labels_pdf(result, font_path)
                printing_labels = False
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(status_code=503, detail="Не удалось присвоить номер документу. Повторите попытку.") from exc
    except (OSError, RuntimeError, ValueError) as exc:
        if not printing_labels:
            db.rollback()
            raise HTTPException(
                status_code=503, detail="Не удалось сформировать посадочный талон. Повторите попытку."
            ) from exc

        checkin.label_failures = min(2, checkin.label_failures + 1)
        manual_labels_allowed = checkin.label_failures == 2
        db.commit()
        message = (
            "Не удалось сформировать багажную бирку. Повторите печать или выдайте бирку вручную."
            if manual_labels_allowed else "Не удалось сформировать багажную бирку. Повторите печать."
        )
        raise HTTPException(status_code=503, detail={
            "message": message,
            "code": "manual_labels_allowed" if manual_labels_allowed else "baggage_label_failed",
        }) from exc

    db.commit()
    return result
