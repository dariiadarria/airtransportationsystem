from os import environ
from pathlib import Path
from uuid import uuid4

import psycopg
import pytest
from alembic import command
from alembic.config import Config
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient
from psycopg import sql
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.orm import Session

from aviapro.config import Settings
from aviapro.main import create_app
from aviapro.models import Employee, Role, UserAccount
from aviapro.security import PASSWORD_HASHER
from aviapro.seed import seed_catalog


PASSWORD = "test-database-only-2026"


@pytest.fixture(scope="session")
def database_url():
    source = environ.get("AVIAPRO_TEST_ADMIN_URL")
    if source:
        url = make_url(source)
    else:
        password_file = Path(__file__).resolve().parents[1] / ".local" / "postgres-password"
        if not password_file.is_file():
            pytest.fail("Запустите start-local.ps1 или укажите AVIAPRO_TEST_ADMIN_URL.")
        url = URL.create(
            "postgresql+psycopg",
            username="aviapro",
            password=password_file.read_text(encoding="ascii").strip(),
            host="127.0.0.1",
            port=55439,
            database="postgres",
        )
    name = f"aviapro_test_{uuid4().hex}"
    admin_url = url.set(drivername="postgresql").render_as_string(hide_password=False)
    test_url = url.set(database=name).render_as_string(hide_password=False)
    try:
        connection = psycopg.connect(admin_url, autocommit=True)
    except psycopg.OperationalError as exc:
        pytest.fail(f"Тестовый PostgreSQL недоступен. {exc}", pytrace=False)
    with connection as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
        try:
            with pytest.MonkeyPatch.context() as patch:
                patch.setenv("AVIAPRO_DATABASE_URL", test_url)
                command.upgrade(Config("alembic.ini"), "head")
            yield test_url
        finally:
            admin.execute(sql.SQL("DROP DATABASE {}").format(sql.Identifier(name)))


@pytest.fixture(scope="session")
def engine(database_url):
    result = create_engine(database_url, hide_parameters=True)
    yield result
    result.dispose()


@pytest.fixture
def app_settings(database_url):
    return Settings(database_url, pii_key=Fernet.generate_key().decode("ascii"))


@pytest.fixture
def client(app_settings, engine):
    with Session(engine) as db, db.begin():
        db.execute(text("TRUNCATE user_accounts, employees, passengers, flights, airports, aircraft_types RESTART IDENTITY CASCADE"))
        seed_catalog(db)
        password_hash = PASSWORD_HASHER.hash(PASSWORD)
        db.add_all(
            [
                UserAccount(
                    login="dispatcher",
                    password_hash=password_hash,
                    role=Role.DISPATCHER,
                    employee=Employee(full_name="Илья Смирнов", position="Диспетчер"),
                ),
                UserAccount(
                    login="dispatcher2",
                    password_hash=password_hash,
                    role=Role.DISPATCHER,
                    employee=Employee(full_name="Мария Соколова", position="Диспетчер"),
                ),
                UserAccount(
                    login="checkin",
                    password_hash=password_hash,
                    role=Role.CHECK_IN_AGENT,
                    employee=Employee(full_name="Алексей Орлов", position="Сотрудник регистрации"),
                ),
                UserAccount(
                    login="hr",
                    password_hash=password_hash,
                    role=Role.HR_MANAGER,
                    employee=Employee(full_name="Марина Петрова", position="Менеджер по персоналу"),
                ),
                UserAccount(login="passenger", password_hash=password_hash, role=Role.PASSENGER),
                UserAccount(login="passenger2", password_hash=password_hash, role=Role.PASSENGER),
            ]
        )

    with TestClient(create_app(app_settings), base_url="https://testserver") as test_client:
        yield test_client


@pytest.fixture
def credentials():
    def for_user(login="dispatcher"):
        return {"login": login, "password": PASSWORD}

    return for_user


@pytest.fixture
def flight_payload(client, credentials):
    client.post("/api/session", json=credentials()).raise_for_status()
    type_id = client.get("/api/schedule/catalog").json()["aircraft_types"][0]["id"]
    return {
        "flight_number": "ас 204",
        "origin_code": "SVO",
        "destination_code": "PEE",
        "scheduled_departure": "2026-12-18T20:00",
        "scheduled_arrival": "2026-12-19T00:10",
        "aircraft_type_id": type_id,
    }
