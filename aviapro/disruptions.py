from datetime import datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select, text

from aviapro.disruption_models import Compensation, DisruptionPassenger, FlightDisruption, NotificationDelivery
from aviapro.models import ACTIVE_BOOKING_STATUSES, Booking, BookingStatus, Flight, FlightNotice, FlightStatus, SeatPosition
from aviapro.schedule import find_flight, flight_view, utc_at_airport

REASONS = {"carrier": "Причина со стороны авиакомпании", "weather": "Погодные условия", "external": "Внешние обстоятельства"}
ALTERNATIVE_STATUSES = (FlightStatus.SCHEDULED, FlightStatus.CHECK_IN)
CHANNELS = ("email", "sms")


def now():
    return datetime.now(timezone.utc)


def latest(db, flight_id):
    return db.scalar(
        select(FlightDisruption).where(FlightDisruption.flight_id == flight_id)
        .order_by(FlightDisruption.id.desc()).limit(1)
    )


def start(db, flight, user, payload):
    if flight.archived_at is not None or flight.status in (FlightStatus.DEPARTED, FlightStatus.CANCELLED):
        existing = latest(db, flight.id)
        if existing and existing.kind == payload.status and existing.reason == payload.reason:
            return existing
        raise HTTPException(409, "Рейс уже вылетел, отменён или перенесён в архив.")
    estimated = None
    if payload.status == "delayed":
        if payload.estimated_departure is None:
            raise HTTPException(422, "Укажите расчётное время вылета.")
        try:
            estimated = utc_at_airport(payload.estimated_departure, flight.origin.time_zone)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc
        if estimated <= max(flight.scheduled_departure, now()):
            raise HTTPException(422, "Расчётное время должно быть позже планового вылета и текущего времени.")
    elif payload.estimated_departure is not None:
        raise HTTPException(422, "Расчётное время указывают при задержке рейса.")

    previous = latest(db, flight.id)
    if previous:
        if (previous.kind, previous.reason_code, previous.reason, previous.estimated_departure) == (
            payload.status, payload.reason_code, payload.reason, estimated
        ):
            return previous
        if previous.confirmed_at is None:
            raise HTTPException(409, "Сначала завершите обработку предыдущего изменения рейса.")

    event = FlightDisruption(
        flight_id=flight.id, actor_id=user.id, kind=payload.status,
        reason_code=payload.reason_code, reason=payload.reason, estimated_departure=estimated,
    )
    flight.status = payload.status
    flight.estimated_departure = estimated
    db.add(event)
    db.flush()
    bookings = db.scalars(
        select(Booking).where(Booking.flight_id == flight.id, Booking.status.in_(ACTIVE_BOOKING_STATUSES))
        .order_by((Booking.status == BookingStatus.PAID).desc(), Booking.id)
    )
    for booking in bookings:
        db.add(DisruptionPassenger(disruption_id=event.id, booking_id=booking.id, original_seat=booking.seat_number))
    label = "задержан" if payload.status == "delayed" else "отменён"
    notice = f"Рейс {flight.flight_number} {label}."
    if estimated:
        departure = estimated.astimezone(ZoneInfo(flight.origin.time_zone))
        notice += f" Расчётный вылет {departure:%d.%m.%Y %H:%M} ({flight.origin_code})."
    db.add(FlightNotice(flight_id=flight.id, actor_id=user.id, message=notice))
    db.commit()
    return event


def participants(db, event, *, lock=False):
    query = (
        select(DisruptionPassenger, Booking)
        .join(Booking, Booking.id == DisruptionPassenger.booking_id)
        .where(DisruptionPassenger.disruption_id == event.id)
        .order_by(DisruptionPassenger.id)
    )
    if lock:
        query = query.with_for_update(of=Booking)
    return db.execute(query).all()


def active_participants(db, event, *, lock=False):
    return [(row, booking) for row, booking in participants(db, event, lock=lock)
            if booking.status in ACTIVE_BOOKING_STATUSES and booking.flight_id == event.flight_id]


def alternatives(db, source, *, lock=False):
    query = select(Flight).where(
        Flight.id != source.id, Flight.origin_code == source.origin_code,
        Flight.destination_code == source.destination_code, Flight.status.in_(ALTERNATIVE_STATUSES),
        Flight.archived_at.is_(None), Flight.scheduled_departure > now(),
    )
    if lock:
        query = query.order_by(Flight.id).with_for_update(of=Flight)
    else:
        query = query.order_by(Flight.scheduled_departure, Flight.id)
    flights = list(db.scalars(query))
    return sorted(flights, key=lambda flight: (flight.scheduled_departure, flight.id))


def inventory(db, flights):
    types = {flight.aircraft_type_id for flight in flights}
    index = {identifier: [] for identifier in types}
    for aircraft, number in db.execute(
        select(SeatPosition.aircraft_type_id, SeatPosition.seat_number)
        .where(SeatPosition.aircraft_type_id.in_(types)).order_by(SeatPosition.position)
    ):
        index[aircraft].append(number)
    occupied = {flight.id: set() for flight in flights}
    owners = {flight.id: set() for flight in flights}
    for identifier, seat, owner in db.execute(
        select(Booking.flight_id, Booking.seat_number, Booking.owner_id)
        .where(Booking.flight_id.in_(occupied), Booking.status.in_(ACTIVE_BOOKING_STATUSES))
    ):
        occupied[identifier].add(seat)
        owners[identifier].add(owner)
    return {
        flight.id: [seat for seat in index[flight.aircraft_type_id] if seat not in occupied[flight.id]]
        for flight in flights
    }, owners


def proposal(db, source, entries):
    flights = alternatives(db, source)
    seats, owners = inventory(db, flights)
    suggestions = {}
    reserved = set()
    for item, booking in entries:
        for flight in flights:
            if booking.owner_id in owners[flight.id]:
                continue
            seat = next((value for value in seats[flight.id] if (flight.id, value) not in reserved), None)
            if seat:
                suggestions[item.id] = (flight.id, seat)
                reserved.add((flight.id, seat))
                owners[flight.id].add(booking.owner_id)
                break
    return flights, seats, suggestions


def compensation(event, source, booking, settings):
    if booking.status != BookingStatus.PAID:
        return Decimal(0), "Билет не оплачен"
    if event.reason_code != "carrier":
        return Decimal(0), "Основание не входит в учебные правила компенсации"
    if event.kind == "cancelled":
        return settings.cancellation_compensation, "Отмена по причине авиакомпании"
    delay = event.estimated_departure - source.scheduled_departure
    if delay > timedelta(minutes=settings.delay_threshold_minutes):
        return settings.delay_compensation, "Задержка по причине авиакомпании"
    return Decimal(0), "Продолжительность задержки не превышает порог"


def previous_checkin(booking):
    checkin = booking.check_in
    if checkin is None:
        return None
    return {
        "checked_in_at": checkin.checked_in_at.isoformat() if checkin.checked_in_at else None,
        "barcode": checkin.boarding_pass_barcode,
        "baggage_recorded": checkin.baggage_recorded,
        "excess_confirmed": checkin.excess_confirmed,
        "manual_labels": checkin.manual_labels,
        "baggage": [{"tag": bag.tag_number, "weight": str(bag.weight_kg)} for bag in checkin.baggage],
    }


def message(event, source, booking, target, amount):
    indicator = "задержан" if event.kind == "delayed" else "отменён"
    text = f"АвиаПро. Рейс {source.flight_number} {indicator}."
    if target:
        departure = flight_view(target).scheduled_departure
        text += f" Новый рейс {target.flight_number}, {departure:%d.%m.%Y %H:%M}, {target.origin_code}, место {booking.seat_number}."
    elif event.kind == "delayed":
        departure = event.estimated_departure.astimezone(ZoneInfo(source.origin.time_zone))
        text += f" Расчётный вылет {departure:%d.%m.%Y %H:%M} ({source.origin_code}). Альтернативное место не подобрано."
    else:
        text += " Альтернативное место не подобрано. Обратитесь к авиакомпании для подбора рейса или возврата."
    if booking.ticket:
        text += f" Билет № {booking.ticket.ticket_number}."
    if amount > 0:
        text += f" Компенсация {amount:.2f} ₽ начислена для последующей выплаты."
    else:
        text += " Компенсация не начислена."
    return text


def confirm(db, flight_id, event_id, payload, settings):
    db.execute(text("SELECT pg_advisory_xact_lock(42051)"))
    source = find_flight(db, flight_id, lock=True)
    event = latest(db, flight_id)
    if event is None or event.id != event_id:
        raise HTTPException(409, "Откройте актуальное изменение рейса.")
    if event.confirmed_at is not None:
        return event
    entries = active_participants(db, event, lock=True)
    by_id = {item.id: booking for item, booking in entries}
    selections = {item.passenger_id: item for item in payload.selections}
    if len(selections) != len(payload.selections) or set(selections) != set(by_id):
        raise HTTPException(409, "Список пассажиров изменился. Обновите предложения.")
    targets = {flight.id: flight for flight in alternatives(db, source, lock=True)}
    seats, owners = inventory(db, list(targets.values()))
    for item, booking in entries:
        choice = selections[item.id]
        target = targets.get(choice.flight_id) if choice.flight_id else None
        if choice.flight_id:
            if target is None or choice.seat_number not in seats[target.id] or booking.owner_id in owners[target.id]:
                raise HTTPException(409, "Выбранный рейс или место уже недоступны. Обновите предложения.")
            seats[target.id].remove(choice.seat_number)
            owners[target.id].add(booking.owner_id)
            item.replacement_flight_id = target.id
            item.replacement_seat = choice.seat_number
            item.previous_checkin = previous_checkin(booking)
            if booking.check_in is not None:
                db.delete(booking.check_in)
            booking.flight = target
            booking.seat_number = choice.seat_number
            if booking.ticket is not None:
                booking.ticket.email_sent_at = None
                booking.ticket.email_attempted_at = None

        amount, reason = compensation(event, source, booking, settings)
        if amount > 0:
            previous = db.scalar(
                select(func.sum(Compensation.amount)).join(DisruptionPassenger).join(FlightDisruption)
                .where(DisruptionPassenger.booking_id == booking.id, FlightDisruption.flight_id == source.id)
            ) or Decimal(0)
            amount = max(Decimal(0), amount - previous)
            if not amount:
                reason = "Компенсация по рейсу уже начислена"
        db.add(Compensation(passenger_id=item.id, amount=amount, reason=reason))
        content = message(event, source, booking, target, amount)
        for channel in CHANNELS:
            configured = settings.mail if channel == "email" else settings.sms
            db.add(NotificationDelivery(
                passenger_id=item.id, channel=channel, message=content, attempts=[],
                status="pending" if configured else "not_configured",
            ))
    event.confirmed_at = now()
    db.commit()
    return event


def view(db, source, event, data):
    if event is None:
        return {"flight": flight_view(source), "event": None, "passengers": [], "alternatives": []}

    entries = participants(db, event) if event.confirmed_at else active_participants(db, event)
    if event.confirmed_at:
        flights, seats, suggestions = [], {}, {}
    else:
        flights, seats, suggestions = proposal(db, source, entries)
    confirmations = {
        row.passenger_id: row for row in db.scalars(
            select(Compensation).join(DisruptionPassenger).where(DisruptionPassenger.disruption_id == event.id)
        )
    }
    deliveries = {}
    for delivery in db.scalars(
        select(NotificationDelivery).join(DisruptionPassenger).where(DisruptionPassenger.disruption_id == event.id)
    ):
        deliveries.setdefault(delivery.passenger_id, {})[delivery.channel] = {
            "id": delivery.id, "status": delivery.status, "attempted_at": delivery.attempted_at,
            "attempts": len(delivery.attempts), "message": delivery.message,
        }
    replacements = {
        flight.id: flight_view(flight)
        for flight in db.scalars(select(Flight).where(Flight.id.in_(
            {item.replacement_flight_id for item, _ in entries if item.replacement_flight_id}
        )))
    }
    return {
        "flight": flight_view(source),
        "event": {
            "id": event.id, "kind": event.kind, "reason": event.reason, "reason_code": event.reason_code,
            "confirmed_at": event.confirmed_at,
        },
        "alternatives": [{"flight": flight_view(flight), "seats": seats[flight.id]} for flight in flights if seats[flight.id]],
        "passengers": [{
            "id": row.id, "name": data.decrypt(booking.passenger).full_name, "reference": booking.reference,
            "original_seat": row.original_seat,
            "suggestion": {"flight_id": suggestions[row.id][0], "seat_number": suggestions[row.id][1]}
            if row.id in suggestions else None,
            "replacement": replacements.get(row.replacement_flight_id), "replacement_seat": row.replacement_seat,
            "compensation": {"amount": str(confirmations[row.id].amount), "reason": confirmations[row.id].reason}
            if row.id in confirmations else None,
            "notifications": deliveries.get(row.id, {}),
        } for row, booking in entries],
    }
