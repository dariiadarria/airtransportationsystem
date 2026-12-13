from datetime import datetime, timezone
from decimal import Decimal
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Path, Response
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime
from sqlalchemy.orm import Session

from aviapro import crew_planning as crew, load_control as load
from aviapro.models import Role, UserAccount
from aviapro.schedule import find_flight
from aviapro.schemas import IataCode

RecordId = Annotated[int, Path(gt=0, le=2_147_483_647)]


class FuelInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    fuel_kg: Annotated[Decimal, Field(ge=0, le=50000, max_digits=7, decimal_places=2)]


class ZoneInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    zone: Literal["front", "rear"]


class AircraftReplacement(BaseModel):
    model_config = ConfigDict(extra="forbid")
    aircraft_type_id: Annotated[int, Field(gt=0, le=2_147_483_647)]


class CalculationInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    calculation_id: Annotated[int, Field(gt=0, le=2_147_483_647)]


class OffloadInput(CalculationInput):
    confirmed: Literal[True]


class CrewInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employees: Annotated[list[Annotated[int, Field(gt=0, le=2_147_483_647)]], Field(min_length=1, max_length=20)]


class DutyInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    employee_id: Annotated[int, Field(gt=0, le=2_147_483_647)]
    origin_code: IataCode
    destination_code: IataCode
    starts_at: NaiveDatetime
    ends_at: NaiveDatetime


def planning_flight(db, identifier, *, lock=False):
    flight = find_flight(db, identifier, lock=lock)
    if flight.status not in crew.OPEN_STATUSES or flight.scheduled_departure <= datetime.now(timezone.utc):
        raise HTTPException(409, "Рейс недоступен для подготовки к вылету.")
    return flight


def operations_routes(router: APIRouter, get_db, current_user, dispatcher):
    Db = Annotated[Session, Depends(get_db)]
    Dispatcher = Annotated[UserAccount, Depends(dispatcher)]

    def hr_manager(user: Annotated[UserAccount, Depends(current_user)]) -> UserAccount:
        if user.role != Role.HR_MANAGER:
            raise HTTPException(403, "Формирование экипажа доступно менеджеру по персоналу.")
        return user

    HrManager = Annotated[UserAccount, Depends(hr_manager)]

    @router.get("/load-control/flights")
    def load_flights(db: Db, _user: Dispatcher):
        return crew.flight_list(db)

    def load_view(db, flight):
        return load.view(db, flight, crew.crew_count(db, flight.id))

    @router.get("/load-control/flights/{flight_id}")
    def load_details(flight_id: RecordId, db: Db, _user: Dispatcher):
        return load_view(db, planning_flight(db, flight_id))

    @router.post("/load-control/flights/{flight_id}/calculate")
    def calculate_load(flight_id: RecordId, payload: FuelInput, db: Db, user: Dispatcher):
        flight = planning_flight(db, flight_id, lock=True)
        load.calculate(db, flight, user, payload.fuel_kg)
        return load_view(db, flight)

    @router.put("/load-control/flights/{flight_id}/baggage/{bag_id}")
    def baggage_zone(flight_id: RecordId, bag_id: RecordId, payload: ZoneInput, db: Db, _user: Dispatcher):
        flight = planning_flight(db, flight_id, lock=True)
        load.set_zone(db, flight, bag_id, payload.zone)
        return load_view(db, flight)

    @router.post("/load-control/flights/{flight_id}/baggage/{bag_id}/offload")
    def offload_baggage(flight_id: RecordId, bag_id: RecordId, payload: OffloadInput, db: Db, _user: Dispatcher):
        flight = planning_flight(db, flight_id, lock=True)
        load.offload_bag(db, flight, bag_id, payload.calculation_id)
        return load_view(db, flight)

    @router.put("/load-control/flights/{flight_id}/aircraft")
    def replace_aircraft(flight_id: RecordId, payload: AircraftReplacement, db: Db, user: Dispatcher):
        flight = planning_flight(db, flight_id, lock=True)
        load.replace_aircraft(db, flight, payload.aircraft_type_id, user)
        return load_view(db, flight)

    @router.post("/load-control/flights/{flight_id}/confirm")
    def confirm_load(flight_id: RecordId, payload: CalculationInput, db: Db, _user: Dispatcher):
        flight = planning_flight(db, flight_id, lock=True)
        load.confirm(db, flight, payload.calculation_id)
        return load_view(db, flight)

    @router.get("/crew/flights")
    def crew_flights(db: Db, _user: HrManager):
        return crew.flight_list(db)

    @router.get("/crew/flights/{flight_id}")
    def crew_details(flight_id: RecordId, db: Db, _user: HrManager):
        return crew.view(db, planning_flight(db, flight_id))

    @router.post("/crew/flights/{flight_id}/suggest")
    def suggest_crew(flight_id: RecordId, db: Db, _user: HrManager):
        return crew.view(db, planning_flight(db, flight_id, lock=True), propose=True)

    @router.post("/crew/flights/{flight_id}/approve")
    def approve_crew(flight_id: RecordId, payload: CrewInput, db: Db, user: HrManager):
        return crew.approve(db, planning_flight(db, flight_id, lock=True), user, payload.employees)

    @router.get("/crew/timetable")
    def read_timetable(db: Db, _user: HrManager):
        return crew.timetable(db)

    @router.post("/crew/timetable")
    def add_duty(payload: DutyInput, db: Db, _user: HrManager):
        return crew.save_duty_period(db, payload)

    @router.post("/crew/flights/{flight_id}/members/{employee_id}/inbox-link")
    def make_inbox_link(flight_id: RecordId, employee_id: RecordId, db: Db, _user: HrManager):
        flight = planning_flight(db, flight_id, lock=True)
        return crew.recipient_link(db, crew.current_crew(db, flight.id), employee_id)

    def inbox_token(authorization: Annotated[str | None, Header()] = None) -> str:
        scheme, _, value = (authorization or "").partition(" ")
        if scheme.lower() != "bearer" or not 40 <= len(value) <= 64 or not value.isascii():
            raise HTTPException(401, "Откройте личную ссылку на уведомления экипажа.")
        return value

    InboxToken = Annotated[str, Depends(inbox_token)]

    @router.get("/crew/inbox")
    def crew_inbox(db: Db, token: InboxToken):
        return crew.inbox(db, token)

    @router.post("/crew/inbox/{notification_id}/read", status_code=204)
    def mark_notification_read(notification_id: RecordId, db: Db, token: InboxToken):
        crew.read_message(db, token, notification_id)
        return Response(status_code=204)
