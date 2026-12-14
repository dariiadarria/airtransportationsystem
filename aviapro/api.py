from datetime import date
from typing import Annotated

from fastapi import APIRouter, Cookie, Depends, HTTPException, Path, Response
from sqlalchemy import or_, select
from sqlalchemy.orm import Session, sessionmaker

from aviapro.checkin import open_registration
from aviapro.checkin_api import checkin_routes
from aviapro.config import Settings
from aviapro.disruption_api import disruption_routes
from aviapro.operations_api import operations_routes
from aviapro.passenger_api import passenger_routes
from aviapro.reports import report_routes
from aviapro.telegram import TelegramBot
from aviapro.models import AircraftType, Airport, FlightNotice, Role, UserAccount
from aviapro.schedule import archive_flight, change_status, find_flight, flight_view, list_flights, record_actuals, save_flight
from aviapro.schemas import Account, Catalog, Credentials, FlightActualsInput, FlightInput, FlightStatusInput, FlightView, NoticeView
from aviapro.security import (
    SESSION_COOKIE,
    SESSION_LIFETIME,
    authenticate,
    create_session,
    end_session,
    session_user,
)


def create_router(
    session_factory: sessionmaker[Session], settings: Settings, bot: TelegramBot
) -> APIRouter:
    router = APIRouter(prefix="/api")

    def get_db():
        with session_factory() as session:
            yield session

    def current_user(
        db: Annotated[Session, Depends(get_db)],
        token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> UserAccount:
        user = session_user(db, token) if token else None
        if user is None:
            raise HTTPException(status_code=401, detail="Войдите в систему.")
        return user

    def staff(user: Annotated[UserAccount, Depends(current_user)]) -> UserAccount:
        if user.role == Role.PASSENGER:
            raise HTTPException(status_code=403, detail="У вас нет доступа к этой операции.")
        return user

    def dispatcher(user: Annotated[UserAccount, Depends(staff)]) -> UserAccount:
        if user.role != Role.DISPATCHER:
            raise HTTPException(status_code=403, detail="У вас нет доступа к этой операции.")
        return user

    @router.post("/session", response_model=Account)
    def login(
        payload: Credentials,
        response: Response,
        db: Annotated[Session, Depends(get_db)],
        previous_token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> Account:
        user = authenticate(db, payload.login, payload.password)
        if user is None:
            raise HTTPException(status_code=401, detail="Неверный логин или пароль.")
        token = create_session(db, user, previous_token)
        account = account_view(user)
        db.commit()
        response.set_cookie(
            SESSION_COOKIE,
            token,
            max_age=int(SESSION_LIFETIME.total_seconds()),
            httponly=True,
            samesite="strict",
            secure=settings.secure_cookies,
        )
        return account

    @router.get("/session", response_model=Account)
    def read_session(user: Annotated[UserAccount, Depends(current_user)]) -> Account:
        return account_view(user)

    @router.delete("/session", status_code=204)
    def logout(
        db: Annotated[Session, Depends(get_db)],
        token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None,
    ) -> Response:
        if token:
            end_session(db, token)
            db.commit()
        response = Response(status_code=204)
        response.delete_cookie(SESSION_COOKIE, httponly=True, samesite="strict", secure=settings.secure_cookies)
        return response

    @router.get("/schedule/catalog", response_model=Catalog)
    def catalog(
        db: Annotated[Session, Depends(get_db)],
        _user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> Catalog:
        return Catalog(
            airports=list(db.scalars(select(Airport).order_by(Airport.city, Airport.name))),
            aircraft_types=list(db.scalars(select(AircraftType).order_by(AircraftType.name))),
        )

    @router.get("/flights", response_model=list[FlightView])
    def schedule(
        db: Annotated[Session, Depends(get_db)],
        _user: Annotated[UserAccount, Depends(dispatcher)],
        day: date | None = None,
        archived: bool = False,
    ) -> list[FlightView]:
        if day is not None and not 1900 <= day.year < 9999:
            raise HTTPException(status_code=422, detail="Укажите корректную дату расписания.")
        return list_flights(db, day, archived=archived)

    @router.get("/flights/{flight_id}", response_model=FlightView)
    def get_flight(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        db: Annotated[Session, Depends(get_db)],
        _user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return flight_view(find_flight(db, flight_id))

    @router.post("/flights", response_model=FlightView, status_code=201)
    def create_flight(
        payload: FlightInput,
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return save_flight(db, payload, user.id)

    @router.put("/flights/{flight_id}", response_model=FlightView)
    def update_flight(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        payload: FlightInput,
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return save_flight(db, payload, user.id, find_flight(db, flight_id, lock=True))

    @router.post("/flights/{flight_id}/open-registration", response_model=FlightView)
    def open_flight_registration(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return flight_view(open_registration(db, flight_id, user.id))

    @router.put("/flights/{flight_id}/status", response_model=FlightView)
    def set_flight_status(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        payload: FlightStatusInput,
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return change_status(db, find_flight(db, flight_id, lock=True), payload.status, user.id)

    @router.put("/flights/{flight_id}/actuals", response_model=FlightView)
    def set_flight_actuals(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        payload: FlightActualsInput,
        db: Annotated[Session, Depends(get_db)],
        _user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> FlightView:
        return record_actuals(db, find_flight(db, flight_id, lock=True), payload)

    @router.post("/flights/{flight_id}/archive", status_code=204)
    def move_flight_to_archive(
        flight_id: Annotated[int, Path(gt=0, le=2_147_483_647)],
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(dispatcher)],
    ) -> Response:
        archive_flight(db, find_flight(db, flight_id, lock=True), user.id)
        return Response(status_code=204)

    @router.get("/flight-notices", response_model=list[NoticeView])
    def notices(
        db: Annotated[Session, Depends(get_db)],
        user: Annotated[UserAccount, Depends(staff)],
    ) -> list[FlightNotice]:
        visibility = FlightNotice.actor_id != user.id
        if user.role == Role.DISPATCHER:
            visibility = or_(visibility, FlightNotice.message.startswith("Предупреждение по загрузке рейса "))
        query = (
            select(FlightNotice)
            .where(visibility)
            .order_by(FlightNotice.id.desc())
            .limit(20)
        )
        return list(db.scalars(query))

    passenger_routes(router, get_db, current_user, settings, bot)
    checkin_routes(router, get_db, current_user, settings)
    operations_routes(router, get_db, current_user, dispatcher)
    disruption_routes(router, get_db, dispatcher, settings)
    report_routes(router, get_db, dispatcher, settings)
    return router


def account_view(user: UserAccount) -> Account:
    return Account(
        id=user.id,
        login=user.login,
        full_name=user.employee.full_name if user.employee else user.login,
        role=user.role,
    )
