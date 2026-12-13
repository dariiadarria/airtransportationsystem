from collections import Counter
from datetime import datetime, timezone
from decimal import Decimal
from hashlib import sha256
from json import dumps

from fastapi import HTTPException
from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from aviapro import crew_planning
from aviapro.models import (
    ACTIVE_BOOKING_STATUSES, AircraftType, BaggageItem, Booking, BookingStatus,
    CheckIn, Flight, FlightNotice, SeatPosition,
)
from aviapro.operations_models import AircraftOperations, BaggageLoadOverride, LoadCalculation
from aviapro.schedule import flight_view

PASSENGER_MASS = Decimal("75")
ZONES = {"front": Decimal("-6"), "rear": Decimal("6"), "offload": Decimal(0)}
PRECISION = Decimal("0.01")


def manifest(db: Session, flight: Flight):
    passengers = db.execute(
        select(Booking.id, CheckIn.id, CheckIn.checked_in_at, CheckIn.baggage_recorded, SeatPosition.arm_m)
        .select_from(Booking)
        .outerjoin(CheckIn, CheckIn.booking_id == Booking.id)
        .outerjoin(SeatPosition, and_(
            SeatPosition.aircraft_type_id == flight.aircraft_type_id,
            SeatPosition.seat_number == Booking.seat_number,
        ))
        .where(Booking.flight_id == flight.id, Booking.status == BookingStatus.PAID)
        .order_by(Booking.id)
    ).all()
    checked = [row for row in passengers if row.checked_in_at is not None]
    bags = db.execute(
        select(BaggageItem.id, BaggageItem.tag_number, BaggageItem.weight_kg, BaggageLoadOverride.zone)
        .outerjoin(BaggageLoadOverride, BaggageLoadOverride.bag_id == BaggageItem.id)
        .where(BaggageItem.check_in_id.in_([row[1] for row in checked]))
        .order_by(BaggageItem.id)
    ).all()
    return passengers, checked, [
        {"id": bag.id, "tag": bag.tag_number, "weight": str(bag.weight_kg), "zone": bag.zone or "rear"}
        for bag in bags
    ]


def inputs_hash(flight, profile, passengers, bags, fuel):
    profile_data = [
        profile.max_payload_kg, profile.empty_mass_kg, profile.mac_m,
        profile.reference_cg_pct, profile.min_cg_pct, profile.max_cg_pct,
    ]
    content = [
        flight.aircraft_type_id, str(flight.scheduled_departure), str(flight.scheduled_arrival),
        [str(value) for value in profile_data], str(fuel.quantize(PRECISION)),
        [tuple(row) for row in passengers], bags,
    ]
    return sha256(dumps(content, default=str).encode()).hexdigest()


def compute(profile, seat_arms, bags, fuel):
    passenger_weight = PASSENGER_MASS * len(seat_arms)
    luggage_weight = sum((Decimal(bag["weight"]) for bag in bags if bag["zone"] != "offload"), Decimal(0))
    moments = sum(seat_arms, Decimal(0)) * PASSENGER_MASS + sum(
        (Decimal(bag["weight"]) * ZONES[bag["zone"]] for bag in bags), Decimal(0)
    )
    payload = passenger_weight + luggage_weight
    gross = profile.empty_mass_kg + fuel + payload
    cg = profile.reference_cg_pct + moments * 100 / gross / profile.mac_m
    excess = max(Decimal(0), payload - profile.max_payload_kg)
    cg_excess = max(Decimal(0), profile.min_cg_pct - cg, cg - profile.max_cg_pct)
    return {
        "payload": str(payload.quantize(PRECISION)),
        "gross": str(gross.quantize(PRECISION)),
        "cg": str(cg.quantize(Decimal("0.001"))),
        "weight_excess": str(excess.quantize(PRECISION)),
        "cg_excess": str(cg_excess.quantize(Decimal("0.001"))),
        "weight_ok": excess == 0,
        "cg_ok": cg_excess == 0,
        "fuel": str(fuel.quantize(PRECISION)),
    }


def last_calculation(db, flight_id):
    return db.scalar(
        select(LoadCalculation).where(LoadCalculation.flight_id == flight_id)
        .order_by(LoadCalculation.id.desc()).limit(1)
    )


def calculation_state(db, flight, profile, passengers, bags):
    record = last_calculation(db, flight.id)
    if not profile or not record:
        return None
    fingerprint = inputs_hash(flight, profile, passengers, bags, Decimal(record.result["fuel"]))
    return {
        **record.result, "id": record.id, "confirmed": record.confirmed_at is not None,
        "stale": record.input_hash != fingerprint,
    }


def view(db, flight, approved_crew_count):
    profile = db.get(AircraftOperations, flight.aircraft_type_id)
    passengers, checked, bags = manifest(db, flight)
    return {
        "flight": flight_view(flight),
        "booked": len(passengers),
        "registered": len(checked),
        "capacity": flight.aircraft_type.seat_capacity,
        "missing": len(passengers) - sum(bool(row[2] and row[3]) for row in passengers),
        "passenger_weight": str(len(checked) * PASSENGER_MASS),
        "baggage_weight": str(sum((Decimal(bag["weight"]) for bag in bags if bag["zone"] != "offload"), Decimal(0))),
        "bags": bags,
        "aircraft_options": [
            {"id": item.id, "name": item.name}
            for item in db.scalars(
                select(AircraftType).join(AircraftOperations)
                .where(AircraftType.id != flight.aircraft_type_id).order_by(AircraftType.name)
            )
        ],
        "approved_crew_count": approved_crew_count,
        "profile": {
            "max_payload": str(profile.max_payload_kg),
            "min_cg": str(profile.min_cg_pct),
            "max_cg": str(profile.max_cg_pct),
            "fuel": str(profile.reference_fuel_kg),
        } if profile else None,
        "calculation": calculation_state(db, flight, profile, passengers, bags),
    }


def calculate(db, flight, user, fuel):
    profile = db.get(AircraftOperations, flight.aircraft_type_id)
    if profile is None:
        raise HTTPException(409, "Для типа ВС отсутствуют характеристики загрузки.")
    passengers, checked, bags = manifest(db, flight)
    if not passengers or any(not row[2] or not row[3] for row in passengers):
        raise HTTPException(409, "Не все данные о багаже введены. Дождитесь окончания регистрации или свяжитесь со службой регистрации.")
    if any(row.arm_m is None for row in checked):
        raise HTTPException(409, "Проверьте центровочные данные назначенных мест.")
    fingerprint = inputs_hash(flight, profile, passengers, bags, fuel)
    previous = last_calculation(db, flight.id)
    if previous and previous.input_hash == fingerprint:
        return
    result = compute(profile, [row.arm_m for row in checked], bags, fuel)
    db.add(LoadCalculation(flight_id=flight.id, actor_id=user.id, input_hash=fingerprint, result=result))
    if not result["weight_ok"] or not result["cg_ok"]:
        warnings = []
        if not result["weight_ok"]:
            warnings.append(f"перевес {result['weight_excess']} кг")
        if not result["cg_ok"]:
            warnings.append(f"выход центровки за предел на {result['cg_excess']} п. п.")
        db.add(FlightNotice(
            flight_id=flight.id, actor_id=user.id,
            message=f"Предупреждение по загрузке рейса {flight.flight_number}: " + ", ".join(warnings) + ".",
        ))
    db.commit()


def find_bag(bags, bag_id):
    bag = next((item for item in bags if item["id"] == bag_id), None)
    if bag is None:
        raise HTTPException(404, "Багаж не найден на этом рейсе.")
    return bag


def set_zone(db, flight, bag_id, zone):
    _, _, bags = manifest(db, flight)
    find_bag(bags, bag_id)
    db.merge(BaggageLoadOverride(bag_id=bag_id, zone=zone))
    db.commit()


def offload_bag(db, flight, bag_id, calculation_id):
    passengers, _, bags = manifest(db, flight)
    bag = find_bag(bags, bag_id)
    if bag["zone"] == "offload":
        return
    profile = db.get(AircraftOperations, flight.aircraft_type_id)
    state = calculation_state(db, flight, profile, passengers, bags)
    if state is None or state["id"] != calculation_id or state["stale"]:
        raise HTTPException(409, "Повторите расчёт загрузки перед снятием багажа.")
    if state["weight_ok"] and state["cg_ok"]:
        raise HTTPException(409, "Снятие багажа доступно при превышении лимита загрузки или центровки.")
    db.merge(BaggageLoadOverride(bag_id=bag_id, zone="offload"))
    db.commit()


def replace_aircraft(db, flight, aircraft_type_id, user):
    target = db.get(AircraftType, aircraft_type_id)
    profile = db.get(AircraftOperations, aircraft_type_id)
    if target is None or profile is None:
        raise HTTPException(422, "Выберите тип ВС с данными для расчёта.")
    if target.id == flight.aircraft_type_id:
        return
    active_seats = set(db.scalars(select(Booking.seat_number).where(
        Booking.flight_id == flight.id, Booking.status.in_(ACTIVE_BOOKING_STATUSES),
    )))
    target_seats = set(db.scalars(select(SeatPosition.seat_number).where(SeatPosition.aircraft_type_id == target.id)))
    if not active_seats <= target_seats:
        raise HTTPException(409, "Замена ВС несовместима с уже назначенными местами.")
    flight.aircraft_type = target
    db.flush()
    crew = crew_planning.current_crew(db, flight.id)
    if crew:
        members = crew_planning.approved_members(db, crew)
        available, _ = crew_planning.candidates(db, flight)
        if (
            Counter(item["duty"] for item in members) != Counter(crew_planning.requirements(profile))
            or set(item["id"] for item in members) - {item["id"] for item in available}
        ):
            raise HTTPException(409, "Утверждённый экипаж не соответствует требованиям нового типа ВС.")
    db.add(FlightNotice(
        flight_id=flight.id, actor_id=user.id,
        message=f"Рейс {flight.flight_number}: воздушное судно заменено на {target.name}.",
    ))
    db.commit()


def confirm(db, flight, calculation_id):
    current = view(db, flight, 0)["calculation"]
    if current is None or current["id"] != calculation_id or current["stale"]:
        raise HTTPException(409, "Исходные данные изменились. Повторите расчёт.")
    if not (current["weight_ok"] and current["cg_ok"]):
        raise HTTPException(409, "Устраните превышение и повторите расчёт.")
    record = db.get(LoadCalculation, calculation_id)
    if record.confirmed_at is None:
        record.confirmed_at = datetime.now(timezone.utc)
        db.commit()
