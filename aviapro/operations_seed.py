from datetime import date, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from aviapro.crew_planning import DUTIES, create_inbox_key
from aviapro.models import AircraftType, Employee
from aviapro.operations_models import AircraftOperations, AircraftQualification, Certificate, CrewProfile

TRAINING_AIRCRAFT = {
    "Airbus A320": (16000, 42000, 6000, "4.20", 4),
    "Airbus A321": (19500, 48000, 7000, "4.20", 5),
    "SSJ 100": (10500, 27800, 4000, "3.50", 3),
}
DEMO_CREW = {
    "captain": ("Алексей Воронов", "Антон Назаров", "Павел Юдин"),
    "first_officer": ("Игорь Белов", "Виктор Серов", "Сергей Лебедев"),
    "lead": ("Елена Миронова", "Вера Крылова", "Нина Романова"),
    "cabin": (
        "Олег Зорин", "Дарья Соколова", "Ирина Волкова", "Юлия Морозова", "Пётр Ким",
        "Анна Маркова", "Лев Громов", "Павел Яшин", "Софья Лукина",
    ),
}


def seed_operations(db: Session):
    types = {item.name: item.id for item in db.scalars(select(AircraftType))}
    for name, (payload, empty, fuel, mac, cabin) in TRAINING_AIRCRAFT.items():
        identifier = types[name]
        if db.get(AircraftOperations, identifier) is None:
            db.add(AircraftOperations(
                aircraft_type_id=identifier, max_payload_kg=payload, empty_mass_kg=empty,
                reference_fuel_kg=fuel, mac_m=mac, reference_cg_pct=27.5,
                min_cg_pct=20, max_cg_pct=35, required_cabin_crew=cabin,
            ))
    existing = set(db.scalars(select(CrewProfile.staff_code)))
    for duty, names in DEMO_CREW.items():
        for number, name in enumerate(names, 1):
            code = f"{duty}-{number:02}"
            if code in existing:
                continue
            employee = Employee(full_name=name, position=DUTIES[duty])
            db.add(employee)
            db.flush()
            db.add(CrewProfile(employee_id=employee.id, staff_code=code, duty=duty, base_code="SVO"))
            db.flush()
            db.add(Certificate(
                employee_id=employee.id, number=f"TRAINING-{code.upper()}",
                expires_on=date.today() + timedelta(days=3 * 365),
            ))
            db.add_all(
                AircraftQualification(employee_id=employee.id, aircraft_type_id=types[aircraft])
                for aircraft in TRAINING_AIRCRAFT
            )


def issue_inbox_link(db: Session, code: str) -> str | None:
    profile = db.scalar(select(CrewProfile).where(CrewProfile.staff_code == code).with_for_update())
    if profile is None:
        return None
    return f"https://127.0.0.1:8443/#/crew-inbox/{create_inbox_key(db, profile)}"
