from collections import Counter, defaultdict
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from secrets import token_urlsafe
from zoneinfo import ZoneInfo

from fastapi import HTTPException
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from aviapro.models import Airport, Employee, Flight, FlightNotice, FlightStatus
from aviapro.operations_models import (
    AircraftOperations, AircraftQualification, Certificate, Crew, CrewAssignment,
    CrewDutyPeriod, CrewNotification, CrewProfile,
)
from aviapro.schedule import flight_view, validate_times

DUTIES = {
    "captain": "Командир ВС", "first_officer": "Второй пилот",
    "lead": "Старший бортпроводник", "cabin": "Бортпроводник",
}
OPEN_STATUSES = (FlightStatus.SCHEDULED, FlightStatus.CHECK_IN, FlightStatus.DELAYED)


def eligible_flights(db):
    return list(db.scalars(
        select(Flight).where(
            Flight.status.in_(OPEN_STATUSES), Flight.scheduled_departure > datetime.now(timezone.utc),
        ).order_by(Flight.scheduled_departure, Flight.id)
    ))


def requirements(profile):
    if profile is None:
        return {}
    return {"captain": 1, "first_officer": 1, "lead": 1, "cabin": profile.required_cabin_crew - 1}


def flight_period(flight):
    return (
        flight.scheduled_departure.astimezone(timezone.utc) - timedelta(hours=1),
        flight.scheduled_arrival.astimezone(timezone.utc) + timedelta(minutes=30),
        flight.origin_code, flight.destination_code,
    )


def minimum_rest(period, base, zones):
    start, end, _, destination = period
    local_base = end.astimezone(zones[base]).utcoffset()
    local_destination = end.astimezone(zones[destination]).utcoffset()
    difference = abs(local_base - local_destination)
    return 2 * (end - start) + (difference / 2 if difference >= timedelta(hours=4) else timedelta(0))


def conflict(candidate, duties, base, zones, *, check_airports=False):
    start, end, origin, destination = candidate
    if any(start < other[1] and other[0] < end for other in duties):
        return "Пересечение смен"
    previous = max((period for period in duties if period[1] <= start), key=lambda period: period[1], default=None)
    following = min((period for period in duties if period[0] >= end), key=lambda period: period[0], default=None)
    if check_airports and previous and previous[3] != origin:
        return f"Предыдущая смена заканчивается в аэропорту {previous[3]}, новый рейс вылетает из {origin}"
    if check_airports and following and destination != following[2]:
        return f"Новый рейс прилетает в аэропорт {destination}, следующая смена начинается в {following[2]}"
    if previous and start - previous[1] < minimum_rest(previous, base, zones):
        return "Недостаточно отдыха до смены"
    if following and following[0] - end < minimum_rest(candidate, base, zones):
        return "Недостаточно отдыха перед следующей сменой"
    return None


def current_crew(db, flight_id):
    return db.scalar(select(Crew).where(Crew.flight_id == flight_id))


def crew_count(db, flight_id):
    return db.scalar(
        select(func.count()).select_from(CrewAssignment).join(Crew).where(Crew.flight_id == flight_id)
    )


def flight_list(db):
    profile_by_type = {row.aircraft_type_id: row for row in db.scalars(select(AircraftOperations))}
    crews = dict(db.execute(select(Crew.flight_id, Crew.approved_at)).all())
    return [{
        "flight": flight_view(flight),
        "required": sum(requirements(profile_by_type.get(flight.aircraft_type_id)).values()),
        "approved": flight.id in crews,
    } for flight in eligible_flights(db)]


def assigned_shifts():
    return (
        select(CrewAssignment.employee_id, Crew.starts_at, Crew.ends_at, Flight.origin_code, Flight.destination_code)
        .select_from(CrewAssignment)
        .join(Crew, Crew.id == CrewAssignment.crew_id)
        .join(Flight, Flight.id == Crew.flight_id)
        .where(Flight.status != FlightStatus.CANCELLED)
    )


def periods_by_employee(db, flight_id):
    result = defaultdict(list)
    recorded = db.execute(select(
        CrewDutyPeriod.employee_id, CrewDutyPeriod.starts_at, CrewDutyPeriod.ends_at,
        CrewDutyPeriod.origin_code, CrewDutyPeriod.destination_code,
    ))
    scheduled = db.execute(assigned_shifts().where(Flight.id != flight_id))
    for source in (recorded, scheduled):
        for employee_id, start, end, origin, destination in source:
            result[employee_id].append((start.astimezone(timezone.utc), end.astimezone(timezone.utc), origin, destination))
    return result


def candidates(db, flight):
    period = flight_period(flight)
    zones = {code: ZoneInfo(zone) for code, zone in db.execute(select(Airport.code, Airport.time_zone))}
    through = max(period[0].astimezone(zones[flight.origin_code]).date(), period[1].astimezone(zones[flight.destination_code]).date())
    timetable = periods_by_employee(db, flight.id)
    expiry = (
        select(Certificate.employee_id, func.max(Certificate.expires_on).label("expires"))
        .group_by(Certificate.employee_id).subquery()
    )
    rows = db.execute(
        select(CrewProfile, Employee.full_name, expiry.c.expires)
        .join(Employee, Employee.id == CrewProfile.employee_id)
        .outerjoin(expiry, expiry.c.employee_id == CrewProfile.employee_id)
        .join(AircraftQualification, AircraftQualification.employee_id == CrewProfile.employee_id)
        .where(AircraftQualification.aircraft_type_id == flight.aircraft_type_id)
        .order_by(CrewProfile.staff_code)
    )
    options = []
    excluded = []
    for profile, name, expires in rows:
        record = {"id": profile.employee_id, "name": name, "duty": profile.duty, "certificate_until": expires}
        if expires is None or expires < through:
            reason = "Нет действующего сертификата на дату смены"
        else:
            reason = conflict(period, timetable[profile.employee_id], profile.base_code, zones, check_airports=True)
        if reason:
            excluded.append({**record, "reason": reason})
        else:
            options.append(record)
    return options, excluded


def approved_members(db, crew):
    return [
        {"id": employee_id, "duty": duty, "name": name}
        for employee_id, duty, name in db.execute(
            select(CrewAssignment.employee_id, CrewAssignment.duty, Employee.full_name)
            .join(Employee, Employee.id == CrewAssignment.employee_id)
            .where(CrewAssignment.crew_id == crew.id)
        )
    ]


def notifications(db, crew):
    return [
        {"id": notice.id, "employee_id": notice.employee_id, "name": name, "message": notice.message,
         "delivered_at": notice.delivered_at, "read_at": notice.read_at}
        for notice, name in db.execute(
            select(CrewNotification, Employee.full_name)
            .join(Employee, Employee.id == CrewNotification.employee_id)
            .where(CrewNotification.crew_id == crew.id).order_by(CrewNotification.id)
        )
    ]


def view(db, flight, *, propose=False):
    crew = current_crew(db, flight.id)
    required = requirements(db.get(AircraftOperations, flight.aircraft_type_id))
    result = {"flight": flight_view(flight), "required": required, "approved": crew is not None}
    if crew:
        members = approved_members(db, crew)
        return {
            **result, "members": sorted(members, key=lambda member: list(DUTIES).index(member["duty"])),
            "notifications": notifications(db, crew), "approved_at": crew.approved_at,
        }
    if not propose:
        return result
    options, excluded = candidates(db, flight)
    members = []
    missing = {}
    for duty, count in required.items():
        found = [record for record in options if record["duty"] == duty][:count]
        members.extend(found)
        if len(found) < count:
            missing[duty] = count - len(found)
    return {**result, "options": options, "members": members, "excluded": excluded, "missing": missing}


def approve(db: Session, flight, user, selected):
    crew = current_crew(db, flight.id)
    if crew:
        if set(selected) == {member["id"] for member in approved_members(db, crew)}:
            return view(db, flight)
        raise HTTPException(409, "Экипаж уже утверждён.")
    required = requirements(db.get(AircraftOperations, flight.aircraft_type_id))
    if not required:
        raise HTTPException(409, "Для этого типа ВС отсутствуют требования к экипажу.")
    locked = list(db.scalars(
        select(CrewProfile.employee_id).where(CrewProfile.employee_id.in_(selected))
        .order_by(CrewProfile.employee_id).with_for_update()
    ))
    if len(locked) != len(selected):
        raise HTTPException(422, "Проверьте список сотрудников.")
    options, excluded = candidates(db, flight)
    eligible = {record["id"]: record for record in options}
    invalid = next((identifier for identifier in selected if identifier not in eligible), None)
    if invalid is not None:
        unavailable = next((record for record in excluded if record["id"] == invalid), None)
        detail = f"{unavailable['name']} — {unavailable['reason']}. " if unavailable else ""
        raise HTTPException(409, detail + "Состав устарел. Повторите подбор экипажа.")
    members = [eligible[identifier] for identifier in selected]
    if Counter(member["duty"] for member in members) != Counter(required):
        raise HTTPException(422, "Выберите полный экипаж по требованиям типа ВС.")
    start, end, _, _ = flight_period(flight)
    crew = Crew(flight_id=flight.id, approved_by=user.id, starts_at=start, ends_at=end)
    db.add(crew)
    db.flush()
    departure = flight_view(flight).scheduled_departure
    for member in members:
        db.add(CrewAssignment(crew_id=crew.id, employee_id=member["id"], duty=member["duty"]))
        db.add(CrewNotification(
            crew_id=crew.id, employee_id=member["id"],
            message=f"Рейс {flight.flight_number} · {departure:%d.%m.%Y %H:%M} ({flight.origin_code}) · {DUTIES[member['duty']]}.",
        ))
    db.add(FlightNotice(
        flight_id=flight.id, actor_id=user.id,
        message=f"Утверждён экипаж рейса {flight.flight_number}: {len(members)} чел.",
    ))
    db.commit()
    return view(db, flight)


def create_inbox_key(db, profile):
    token = token_urlsafe(32)
    profile.inbox_key_hash = sha256(token.encode()).hexdigest()
    db.commit()
    return token


def recipient_link(db, crew, employee_id):
    if crew is None or db.get(CrewAssignment, (crew.id, employee_id)) is None:
        raise HTTPException(404, "Сотрудник не входит в утверждённый экипаж.")
    profile = db.scalar(select(CrewProfile).where(CrewProfile.employee_id == employee_id).with_for_update())
    return {"href": "#/crew-inbox/" + create_inbox_key(db, profile)}


def timetable(db):
    zones = {code: ZoneInfo(zone) for code, zone in db.execute(select(Airport.code, Airport.time_zone))}
    manual = db.execute(
        select(
            CrewDutyPeriod.starts_at, CrewDutyPeriod.ends_at, CrewDutyPeriod.origin_code,
            CrewDutyPeriod.destination_code, Employee.full_name, CrewDutyPeriod.id,
        )
        .join(Employee, Employee.id == CrewDutyPeriod.employee_id)
        .order_by(CrewDutyPeriod.starts_at.desc(), CrewDutyPeriod.id.desc()).limit(100)
    )
    assigned = db.execute(
        assigned_shifts()
        .join(Employee, Employee.id == CrewAssignment.employee_id)
        .add_columns(Employee.full_name, Crew.id, Flight.flight_number)
        .order_by(Crew.starts_at.desc(), Crew.id.desc(), CrewAssignment.employee_id).limit(100)
    )
    shifts = [
        {"id": f"manual-{identifier}", "name": name, "start": start.astimezone(zones[origin]),
         "end": end.astimezone(zones[destination]), "origin": origin, "destination": destination, "flight_number": None}
        for start, end, origin, destination, name, identifier in manual
    ]
    shifts.extend(
        {"id": f"flight-{crew_id}-{employee_id}", "name": name, "start": start.astimezone(zones[origin]),
         "end": end.astimezone(zones[destination]), "origin": origin, "destination": destination, "flight_number": number}
        for employee_id, start, end, origin, destination, name, crew_id, number in assigned
    )
    return {
        "employees": [
            {"id": profile.employee_id, "name": name, "duty": profile.duty}
            for profile, name in db.execute(
                select(CrewProfile, Employee.full_name)
                .join(Employee, Employee.id == CrewProfile.employee_id).order_by(Employee.full_name)
            )
        ],
        "airports": [
            {"code": code, "city": city}
            for code, city in db.execute(select(Airport.code, Airport.city).order_by(Airport.city))
        ],
        "periods": sorted(shifts, key=lambda row: row["start"], reverse=True)[:100],
    }


def save_duty_period(db, payload):
    profile = db.scalar(
        select(CrewProfile).where(CrewProfile.employee_id == payload.employee_id).with_for_update()
    )
    if profile is None:
        raise HTTPException(404, "Сотрудник не найден.")
    origin = db.get(Airport, payload.origin_code)
    destination = db.get(Airport, payload.destination_code)
    if origin is None or destination is None:
        raise HTTPException(422, "Выберите аэропорты начала и окончания смены.")
    schedule = validate_times(payload.starts_at, payload.ends_at, origin, destination)
    if schedule.arrival - schedule.departure > timedelta(hours=24):
        raise HTTPException(422, "Проверьте даты смены: интервал превышает 24 часа.")
    period = (schedule.departure, schedule.arrival, origin.code, destination.code)
    old = periods_by_employee(db, 0)[profile.employee_id]
    if period in old:
        return timetable(db)
    zones = {code: ZoneInfo(zone) for code, zone in db.execute(select(Airport.code, Airport.time_zone))}
    reason = conflict(period, old, profile.base_code, zones)
    if reason:
        raise HTTPException(409, reason + ". Проверьте график сотрудника.")
    db.add(CrewDutyPeriod(
        employee_id=profile.employee_id, starts_at=schedule.departure, ends_at=schedule.arrival,
        origin_code=origin.code, destination_code=destination.code,
    ))
    db.commit()
    return timetable(db)


def inbox_profile(db, token):
    digest = sha256(token.encode()).hexdigest()
    profile = db.scalar(select(CrewProfile).where(CrewProfile.inbox_key_hash == digest))
    if profile is None:
        raise HTTPException(401, "Ссылка на личные уведомления недействительна.")
    return profile


def inbox(db, token):
    profile = inbox_profile(db, token)
    employee = db.get(Employee, profile.employee_id)
    messages = db.scalars(select(CrewNotification).where(
        CrewNotification.employee_id == employee.id
    ).order_by(CrewNotification.id.desc())).all()
    return {
        "name": employee.full_name, "messages": [
            {"id": item.id, "message": item.message, "delivered_at": item.delivered_at, "read_at": item.read_at}
            for item in messages
        ],
    }


def read_message(db, token, notification_id):
    employee = inbox_profile(db, token)
    notice = db.scalar(select(CrewNotification).where(
        CrewNotification.id == notification_id, CrewNotification.employee_id == employee.employee_id,
    ).with_for_update())
    if notice is None:
        raise HTTPException(404, "Уведомление не найдено.")
    if notice.read_at is None:
        notice.read_at = datetime.now(timezone.utc)
        db.commit()
