from datetime import datetime, time, timedelta, timezone
from secrets import randbelow, token_hex
from smtplib import SMTPException
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from aviapro.disruption_models import DisruptionPassenger, FlightDisruption, NotificationDelivery
from aviapro.config import Settings
from aviapro.documents import ticket_pdf
from aviapro.errors import invalid_fields
from aviapro.mail import send_ticket
from aviapro.models import (
    ACTIVE_BOOKING_STATUSES,
    Airport,
    Booking,
    BookingStatus,
    Flight,
    FlightStatus,
    SeatPosition,
    Ticket,
    UserAccount,
)
from aviapro.passenger_data import PassengerData
from aviapro.passenger_schemas import (
    BookingView,
    FlightSearch,
    PassengerDetails,
    ReserveInput,
    SaleFlight,
    TicketStatusView,
    TicketView,
)
from aviapro.schedule import find_flight, flight_view

SELLABLE_STATUSES = (FlightStatus.SCHEDULED, FlightStatus.CHECK_IN)


def available_seats():
    occupied = (
        select(Booking.id)
        .where(
            Booking.flight_id == Flight.id,
            Booking.seat_number == SeatPosition.seat_number,
            Booking.status.in_(ACTIVE_BOOKING_STATUSES),
        )
        .correlate(Flight, SeatPosition)
        .exists()
    )
    return (
        select(SeatPosition)
        .where(SeatPosition.aircraft_type_id == Flight.aircraft_type_id, ~occupied)
        .correlate(Flight)
    )


def current_time() -> datetime:
    return datetime.now(timezone.utc)


def search(db: Session, criteria: FlightSearch) -> list[SaleFlight]:
    origin = db.get(Airport, criteria.origin_code)
    destination = db.get(Airport, criteria.destination_code)
    if origin is None:
        raise invalid_fields({"origin_code": "Выберите аэропорт вылета."})
    if destination is None or destination.code == origin.code:
        raise invalid_fields({"destination_code": "Выберите другой аэропорт прилёта."})
    if not 1900 <= criteria.day.year < 9999:
        raise invalid_fields({"day": "Укажите корректную дату вылета."})

    zone = ZoneInfo(origin.time_zone)
    start = datetime.combine(criteria.day, time.min, zone)
    count = available_seats().with_only_columns(func.count()).scalar_subquery()
    query = (
        select(Flight, count.label("available_seats"))
        .where(
            Flight.origin_code == origin.code,
            Flight.destination_code == destination.code,
            Flight.scheduled_departure >= start,
            Flight.scheduled_departure >= current_time(),
            Flight.scheduled_departure < start + timedelta(days=1),
            Flight.status.in_(SELLABLE_STATUSES),
            Flight.fare.is_not(None),
            count > 0,
        )
        .order_by(Flight.scheduled_departure, Flight.id)
    )
    if criteria.max_fare is not None:
        query = query.where(Flight.fare <= criteria.max_fare)
    return [
        SaleFlight(**flight_view(flight).model_dump(exclude={"fare"}), fare=flight.fare, available_seats=seats)
        for flight, seats in db.execute(query)
    ]


def sale_flight(db: Session, flight_id: int) -> SaleFlight:
    flight = find_flight(db, flight_id)
    ensure_sellable(flight)
    seats = db.execute(
        select(available_seats().with_only_columns(func.count()).scalar_subquery())
        .select_from(Flight)
        .where(Flight.id == flight.id)
    ).scalar_one()
    return SaleFlight(
        **flight_view(flight).model_dump(exclude={"fare"}), fare=flight.fare, available_seats=seats
    )


def ensure_sellable(flight: Flight) -> None:
    if (
        flight.fare is None
        or flight.status not in SELLABLE_STATUSES
        or flight.scheduled_departure <= current_time()
    ):
        raise HTTPException(status_code=409, detail="Бронирование на этот рейс недоступно.")


def reserve(
    db: Session, account: UserAccount, form: ReserveInput, data: PassengerData
) -> Booking:
    flight = find_flight(db, form.flight_id, lock=True)
    existing = db.scalar(
        select(Booking).where(
            Booking.flight_id == flight.id,
            Booking.owner_id == account.id,
            Booking.status.in_(ACTIVE_BOOKING_STATUSES),
        )
    )
    if existing is not None:
        return existing

    ensure_sellable(flight)
    seat = db.scalar(
        select(available_seats().with_only_columns(SeatPosition.seat_number)
               .order_by(SeatPosition.position).limit(1).scalar_subquery())
        .select_from(Flight)
        .where(Flight.id == flight.id)
    )
    if seat is None:
        raise HTTPException(status_code=409, detail="Свободных мест нет.")

    passenger = data.encrypt(form)
    account.passenger = passenger
    booking = Booking(
        reference=f"AP{token_hex(5).upper()}",
        flight_id=flight.id,
        owner_id=account.id,
        passenger=passenger,
        seat_number=seat,
        fare=flight.fare,
        status=BookingStatus.AWAITING_PAYMENT,
    )
    db.add(booking)
    db.commit()
    return booking


def find_booking(db: Session, reference: str, owner: int, *, lock: bool = False, lock_flight: bool = False) -> Booking:
    filters = (Booking.reference == reference.upper(), Booking.owner_id == owner)
    if lock_flight:
        flight_id = db.scalar(select(Booking.flight_id).where(*filters))
        if flight_id is None:
            raise HTTPException(404, "Бронирование не найдено.")
        find_flight(db, flight_id, lock=True)
    query = select(Booking).where(*filters)
    if lock:
        query = query.with_for_update(of=Booking)
    booking = db.scalar(query)
    if booking is None:
        raise HTTPException(status_code=404, detail="Бронирование не найдено.")
    return booking


def cancel(db: Session, booking: Booking) -> None:
    if booking.status == BookingStatus.PAID:
        raise HTTPException(status_code=409, detail="Оплаченный билет нельзя отменить через эту форму.")
    if booking.status != BookingStatus.CANCELLED:
        booking.status = BookingStatus.CANCELLED
        db.commit()


def pay(db: Session, booking: Booking, data: PassengerData, *, approved: bool) -> None:
    if booking.status == BookingStatus.PAID:
        db.expire(booking, ["ticket"])
        return
    if booking.status == BookingStatus.CANCELLED:
        raise HTTPException(status_code=409, detail="Бронирование отменено.")
    if booking.flight.status not in SELLABLE_STATUSES or booking.flight.scheduled_departure <= current_time():
        raise HTTPException(status_code=409, detail="Оплата на этот рейс недоступна.")
    try:
        PassengerDetails.model_validate(data.decrypt(booking.passenger).model_dump())
    except ValidationError as exc:
        raise HTTPException(
            status_code=409,
            detail="В брони некорректные данные пассажира. Отмени её и создай новую.",
        ) from exc
    if not approved:
        raise HTTPException(
            status_code=402,
            detail="Оплата не прошла. Выбери другой демонстрационный способ или отмени бронь.",
        )
    for _ in range(5):
        number = str(1_000_000_000_000 + randbelow(9_000_000_000_000))
        inserted = db.scalar(
            insert(Ticket)
            .values(ticket_number=number, booking_id=booking.id)
            .on_conflict_do_nothing(index_elements=[Ticket.ticket_number])
            .returning(Ticket.ticket_number)
        )
        if inserted is not None:
            booking.status = BookingStatus.PAID
            db.commit()
            return
    raise HTTPException(status_code=503, detail="Не удалось выпустить билет. Повтори попытку.")


def latest_disruption(db, booking):
    return db.execute(
        select(FlightDisruption.kind, Flight.flight_number, DisruptionPassenger.replacement_flight_id)
        .join(DisruptionPassenger, DisruptionPassenger.disruption_id == FlightDisruption.id)
        .join(Flight, Flight.id == FlightDisruption.flight_id)
        .where(DisruptionPassenger.booking_id == booking.id)
        .order_by(FlightDisruption.id.desc()).limit(1)
    ).first()


def booking_view(db: Session, booking: Booking, data: PassengerData, settings: Settings) -> BookingView:
    ticket = None
    if booking.ticket is not None:
        record = booking.ticket
        email_status = "not_configured"
        if record.email_sent_at:
            email_status = "sent"
        elif record.email_attempted_at:
            email_status = "failed"
        elif settings.mail:
            email_status = "pending"
        ticket = TicketView(
            ticket_number=record.ticket_number, issued_at=record.issued_at, email_status=email_status
        )
    demo_sms = db.scalars(
        select(NotificationDelivery.message).join(DisruptionPassenger)
        .where(DisruptionPassenger.booking_id == booking.id, NotificationDelivery.channel == "sms",
               NotificationDelivery.status == "simulated")
        .order_by(NotificationDelivery.attempted_at.desc(), NotificationDelivery.id.desc())
    ).all() if settings.sms and settings.sms.demo else []
    return BookingView(
        reference=booking.reference, status=booking.status, fare=booking.fare, seat_number=booking.seat_number,
        flight=flight_view(booking.flight), passenger=data.decrypt(booking.passenger), ticket=ticket, demo_sms=demo_sms,
    )


def deliver(
    db: Session, booking: Booking, data: PassengerData, settings: Settings
) -> None:
    if settings.mail is None:
        return
    ticket = db.scalar(
        select(Ticket).where(Ticket.booking_id == booking.id)
        .with_for_update(of=Ticket).execution_options(populate_existing=True)
    )
    if ticket is None or ticket.email_sent_at:
        return

    ticket.email_attempted_at = current_time()
    view = booking_view(db, booking, data, settings)
    try:
        send_ticket(settings.mail, view, ticket_pdf(view, settings.pdf_font))
    except (OSError, SMTPException, RuntimeError):
        db.commit()
        return
    ticket.email_sent_at = current_time()
    db.commit()


def ticket_status(db: Session, number: str) -> TicketStatusView:
    ticket = db.get(Ticket, number)
    if ticket is None or ticket.booking.status != BookingStatus.PAID:
        raise HTTPException(status_code=404, detail="Билет не найден.")
    booking = ticket.booking
    flight = booking.flight
    disruption = latest_disruption(db, booking)
    view = flight_view(flight)
    return TicketStatusView(
        ticket_number=ticket.ticket_number,
        flight_number=flight.flight_number,
        flight_status=flight.status,
        booking_status=booking.status,
        seat_number=booking.seat_number,
        origin_city=flight.origin.city,
        destination_city=flight.destination.city,
        departure_at=view.estimated_departure or view.scheduled_departure,
        estimated=view.estimated_departure is not None,
        previous_flight_number=disruption.flight_number if disruption and disruption.replacement_flight_id else None,
        previous_flight_status=disruption.kind if disruption and disruption.replacement_flight_id else None,
        gate=flight.gate,
    )
