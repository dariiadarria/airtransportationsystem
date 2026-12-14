import asyncio
from contextlib import asynccontextmanager, suppress

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import sessionmaker

from aviapro.api import create_router
from aviapro.config import Settings
from aviapro.disruption_notifications import run_outbox
from aviapro.errors import invalid_fields
from aviapro.telegram import TelegramBot

FIELD_ERRORS = {
    "login": "Введите логин.",
    "password": "Введите пароль.",
    "flight_number": "Введите номер рейса.",
    "origin_code": "Выберите аэропорт вылета.",
    "destination_code": "Выберите аэропорт прилёта.",
    "scheduled_departure": "Укажите корректные дату и время вылета.",
    "scheduled_arrival": "Укажите корректные дату и время прилёта.",
    "aircraft_type_id": "Выберите тип воздушного судна.",
    "day": "Укажите корректную дату.",
    "fare": "Укажите положительный тариф с точностью до копеек.",
    "max_fare": "Укажите положительный предел стоимости.",
    "full_name": "Введите фамилию и имя буквами. Отчество укажите при наличии.",
    "passport_number": "Укажите 4 цифры серии и 6 цифр номера паспорта РФ.",
    "email": "Укажите действительный адрес электронной почты.",
    "phone": "Укажите 10 цифр российского номера после +7.",
    "ticket_number": "Укажите 13-значный номер билета.",
    "code": "Укажите номер билета или штрихкод посадочного талона.",
    "seat_number": "Выберите место из списка.",
    "starts_at": "Укажите местное время начала смены.",
    "ends_at": "Укажите местное время окончания смены.",
    "employee_id": "Выберите сотрудника.",
    "status": "Выберите допустимый статус рейса.",
    "fuel_kg": "Введите массу топлива от 0 до 50 000 кг с точностью до сотых.",
    "employees": "Проверьте список сотрудников экипажа.",
    "weights": "Укажите вес каждого места багажа с точностью до сотых килограмма.",
}


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = create_engine(settings.database_url, pool_pre_ping=True, hide_parameters=True)
    session_factory = sessionmaker(engine)
    bot = TelegramBot(settings.telegram_token)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        tasks = []
        if bot.token:
            tasks.append(asyncio.create_task(bot.run(app)))
        if settings.mail or settings.sms:
            tasks.append(asyncio.create_task(run_outbox(session_factory, settings)))
        try:
            yield
        finally:
            for task in tasks:
                task.cancel()
            for task in tasks:
                with suppress(asyncio.CancelledError):
                    await task
            engine.dispose()

    app = FastAPI(title="АвиаПро", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError) -> JSONResponse:
        fields = {}
        for error in exc.errors():
            location = error["loc"]
            field = str(location[-2] if isinstance(location[-1], int) else location[-1])
            fields[field] = FIELD_ERRORS.get(field, "Проверьте введённое значение.")
        error = invalid_fields(fields)
        return JSONResponse(status_code=error.status_code, content={"detail": error.detail})

    @app.exception_handler(OperationalError)
    async def database_unavailable(_request: Request, _exc: OperationalError) -> JSONResponse:
        return JSONResponse(
            status_code=503,
            content={"detail": "База данных временно недоступна. Повторите попытку."},
        )

    @app.middleware("http")
    async def request_headers(request: Request, call_next):
        response = await call_next(request)
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        return response

    app.include_router(create_router(session_factory, settings, bot))
    web = settings.web_dist
    if (web / "index.html").is_file():
        app.mount("/assets", StaticFiles(directory=web / "assets"), name="web-assets")

        @app.get("/", include_in_schema=False)
        def frontend() -> FileResponse:
            return FileResponse(web / "index.html", headers={"Cache-Control": "no-cache"})

    return app
