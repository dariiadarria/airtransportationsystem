from datetime import datetime
from decimal import Decimal
from re import compile
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, NaiveDatetime, StringConstraints, field_validator

from aviapro.models import FlightStatus, Role

Fare = Annotated[Decimal, Field(gt=0, max_digits=10, decimal_places=2)]
IataCode = Annotated[str, StringConstraints(strip_whitespace=True, to_upper=True, pattern=r"^[A-Za-z]{3}$")]


class Credentials(BaseModel):
    model_config = ConfigDict(extra="forbid")

    login: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


class Account(BaseModel):
    id: int
    login: str
    full_name: str
    role: Role


LOCAL_MINUTE = compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}")


class FlightInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    flight_number: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=20)]
    origin_code: IataCode
    destination_code: IataCode
    scheduled_departure: NaiveDatetime
    scheduled_arrival: NaiveDatetime
    aircraft_type_id: Annotated[int, Field(gt=0, le=2_147_483_647, strict=True)]
    fare: Fare | None = None

    @field_validator("scheduled_departure", "scheduled_arrival", mode="before")
    @classmethod
    def validate_local_minute(cls, value: object) -> object:
        if not isinstance(value, str) or not LOCAL_MINUTE.fullmatch(value):
            raise ValueError("Укажите местную дату и время аэропорта.")
        return value


class AirportView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    code: str
    name: str
    city: str


class AircraftTypeView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class Catalog(BaseModel):
    airports: list[AirportView]
    aircraft_types: list[AircraftTypeView]


class FlightStatusInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["delayed", "departed", "cancelled"]


class FlightActualsInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    departure: NaiveDatetime
    arrival: NaiveDatetime | None = None


class FlightView(BaseModel):
    id: int
    flight_number: str
    origin: AirportView
    destination: AirportView
    aircraft_type: AircraftTypeView
    scheduled_departure: datetime
    scheduled_arrival: datetime
    status: FlightStatus
    archived_at: datetime | None = None
    estimated_departure: datetime | None = None
    actual_departure: datetime | None = None
    actual_arrival: datetime | None = None
    fare: Fare | None = None


class NoticeView(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    message: str
    created_at: datetime
