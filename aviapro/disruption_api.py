from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Path
from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, StringConstraints, model_validator
from sqlalchemy import select
from sqlalchemy.orm import Session

from aviapro import disruptions
from aviapro.disruption_models import DisruptionPassenger, NotificationDelivery
from aviapro.models import UserAccount
from aviapro.passenger_data import PassengerData
from aviapro.schedule import find_flight

Id = Annotated[int, Field(gt=0, le=2_147_483_647)]
RecordId = Annotated[int, Path(gt=0, le=2_147_483_647)]
Seat = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,2}[A-Z]$")]


class DisruptionInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    status: Literal["delayed", "cancelled"]
    reason_code: Literal["carrier", "weather", "external"]
    reason: Annotated[str, StringConstraints(strip_whitespace=True, min_length=3, max_length=240)]
    estimated_departure: NaiveDatetime | None = None


class RebookingInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    passenger_id: Id
    flight_id: Id | None
    seat_number: Seat | None

    @model_validator(mode="after")
    def require_flight_and_seat(self):
        if (self.flight_id is None) != (self.seat_number is None):
            raise ValueError("Укажите рейс и место или оставьте пассажира без перебронирования.")
        return self


class ConfirmInput(BaseModel):
    model_config = ConfigDict(extra="forbid")
    selections: Annotated[list[RebookingInput], Field(max_length=1000)]


def disruption_routes(router: APIRouter, get_db, dispatcher, settings):
    Db = Annotated[Session, Depends(get_db)]
    Dispatcher = Annotated[UserAccount, Depends(dispatcher)]
    data = PassengerData(settings.pii_key)

    @router.get("/disruptions/flights/{flight_id}")
    def details(flight_id: RecordId, db: Db, _user: Dispatcher):
        flight = find_flight(db, flight_id)
        return disruptions.view(db, flight, disruptions.latest(db, flight_id), data)

    @router.post("/disruptions/flights/{flight_id}")
    def start(flight_id: RecordId, payload: DisruptionInput, db: Db, user: Dispatcher):
        flight = find_flight(db, flight_id, lock=True)
        event = disruptions.start(db, flight, user, payload)
        return disruptions.view(db, flight, event, data)

    @router.post("/disruptions/flights/{flight_id}/{event_id}/confirm")
    def confirm(flight_id: RecordId, event_id: RecordId, payload: ConfirmInput, db: Db, _user: Dispatcher):
        event = disruptions.confirm(db, flight_id, event_id, payload, settings)
        return disruptions.view(db, find_flight(db, flight_id), event, data)

    @router.post("/disruptions/flights/{flight_id}/{event_id}/notifications/{delivery_id}/retry")
    def retry(flight_id: RecordId, event_id: RecordId, delivery_id: RecordId, db: Db, _user: Dispatcher):
        event = disruptions.latest(db, flight_id)
        if event is None or event.id != event_id:
            raise HTTPException(404, "Изменение рейса не найдено.")
        delivery = db.scalar(
            select(NotificationDelivery).join(DisruptionPassenger)
            .where(NotificationDelivery.id == delivery_id, DisruptionPassenger.disruption_id == event.id)
            .with_for_update(of=NotificationDelivery)
        )
        if delivery is None:
            raise HTTPException(404, "Уведомление не найдено.")
        configured = settings.mail if delivery.channel == "email" else settings.sms
        if not configured:
            raise HTTPException(409, "Канал отправки пока не настроен.")
        if delivery.status in ("failed", "not_configured"):
            delivery.status = "pending"
            delivery.provider_id = None
            delivery.next_check_at = None
            db.commit()
        return disruptions.view(db, find_flight(db, flight_id), event, data)
