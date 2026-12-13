from argparse import ArgumentParser
from decimal import Decimal
from getpass import getpass
from os import environ

from sqlalchemy import create_engine, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from aviapro.config import Settings
from aviapro.models import AircraftType, Airport, Employee, Role, SeatPosition, UserAccount
from aviapro.operations_seed import issue_inbox_link, seed_operations
from aviapro.security import PASSWORD_HASHER

AIRPORTS = (
    ("SVO", "Шереметьево", "Москва", "Europe/Moscow"),
    ("KZN", "Казань", "Казань", "Europe/Moscow"),
    ("AER", "Сочи", "Сочи", "Europe/Moscow"),
    ("KUF", "Курумоч", "Самара", "Europe/Samara"),
    ("PEE", "Большое Савино", "Пермь", "Asia/Yekaterinburg"),
    ("UFA", "Уфа", "Уфа", "Asia/Yekaterinburg"),
)
AIRCRAFT_TYPES = (
    ("Airbus A320", 180, "ABCDEF"),
    ("Airbus A321", 220, "ABCDEF"),
    ("SSJ 100", 100, "ACDEF"),
)


def seed_catalog(db: Session) -> None:
    db.execute(
        insert(Airport)
        .values([
            {"code": code, "name": name, "city": city, "time_zone": time_zone}
            for code, name, city, time_zone in AIRPORTS
        ])
        .on_conflict_do_nothing(index_elements=[Airport.code])
    )
    db.execute(
        insert(AircraftType)
        .values([{"name": name, "seat_capacity": count} for name, count, _ in AIRCRAFT_TYPES])
        .on_conflict_do_nothing(index_elements=[AircraftType.name])
    )

    types = {item.name: item for item in db.scalars(select(AircraftType))}
    for name, capacity, letters in AIRCRAFT_TYPES:
        aircraft = types[name]
        if aircraft.seat_capacity is None:
            aircraft.seat_capacity = capacity
        count = aircraft.seat_capacity
        seats_per_row = len(letters)
        rows = (count + seats_per_row - 1) // seats_per_row
        existing = list(db.scalars(
            select(SeatPosition).where(SeatPosition.aircraft_type_id == aircraft.id)
        ))
        if existing:
            for seat in existing:
                if seat.arm_m is None:
                    seat.arm_m = training_arm(seat.position - 1, seats_per_row, rows)
            continue
        seats = [
            {
                "aircraft_type_id": aircraft.id,
                "seat_number": f"{index // len(letters) + 1}{letters[index % len(letters)]}",
                "position": index + 1,
                "arm_m": training_arm(index, seats_per_row, rows),
            }
            for index in range(count)
        ]
        db.execute(insert(SeatPosition).values(seats).on_conflict_do_nothing())


def training_arm(index: int, seats_per_row: int, rows: int) -> Decimal:
    row = index // seats_per_row
    return Decimal(2 * row - rows + 1) * Decimal("0.4")


STAFF_ACCOUNTS = {
    Role.DISPATCHER: ("dispatcher", "Илья Смирнов", "Диспетчер"),
    Role.HR_MANAGER: ("hr", "Марина Петрова", "Менеджер по персоналу"),
    Role.CHECK_IN_AGENT: ("checkin", "Алексей Орлов", "Сотрудник регистрации"),
}


def main() -> None:
    parser = ArgumentParser()
    parser.add_argument(
        "--role", choices=[role.value for role in Role],
        default=Role.DISPATCHER.value,
    )
    parser.add_argument("--crew-inbox", metavar="STAFF_CODE")
    parser.add_argument("--login")
    parser.add_argument("--name")
    args = parser.parse_args()
    role = Role(args.role)
    defaults = STAFF_ACCOUNTS.get(role)
    login = (args.login or (defaults[0] if defaults else role.value)).strip().casefold()
    name = (args.name or (defaults[1] if defaults else "Пассажир")).strip()
    if not login or len(login) > 80 or not name or len(name) > 160:
        parser.error("Укажите корректные логин и имя пользователя.")

    engine = create_engine(Settings.from_env().database_url, hide_parameters=True)
    try:
        with Session(engine) as db, db.begin():
            if args.crew_inbox:
                link = issue_inbox_link(db, args.crew_inbox)
                if link is None:
                    parser.error("Сотрудник с таким кодом не найден.")
                print(link)
                return
            if role == Role.DISPATCHER:
                seed_catalog(db)
                seed_operations(db)
            existing = db.scalar(select(UserAccount).where(UserAccount.login == login))
            if existing is not None:
                if existing.role != role:
                    parser.error("Этот логин уже используется другой ролью.")
                print(f"Учётная запись {login} уже существует.")
                return
            password = environ.get(f"AVIAPRO_{role.value.upper()}_PASSWORD")
            if password is None:
                password = getpass("Пароль пользователя (не менее 12 символов): ")
            if not 12 <= len(password) <= 256:
                parser.error("Длина пароля должна быть от 12 до 256 символов.")
            db.add(
                UserAccount(
                    login=login,
                    password_hash=PASSWORD_HASHER.hash(password),
                    role=role,
                    employee=(
                        Employee(full_name=name, position=defaults[2])
                        if defaults
                        else None
                    ),
                )
            )
        print(f"Учётная запись {login} создана.")
    finally:
        engine.dispose()


if __name__ == "__main__":
    main()
