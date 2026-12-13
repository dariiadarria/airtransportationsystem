from datetime import datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from aviapro.passenger_schemas import TicketNumber
from aviapro.schemas import FlightView

SeatNumber = Annotated[str, StringConstraints(pattern=r"^[1-9][0-9]{0,2}[A-Z]$")]
Weight = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=2)]


class PassengerLookup(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["ticket", "barcode"]
    code: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=18)]


class SeatSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    seat_number: SeatNumber


class BaggageInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    weights: Annotated[list[Weight], Field(max_length=10)]
    excess_confirmed: bool = False


class CompleteCheckIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manual_labels: bool = False


class ManifestPassenger(BaseModel):
    full_name: str
    ticket_number: TicketNumber
    seat_number: SeatNumber | None
    status: Literal["ticketed", "seated", "checked_in"]


class FlightManifest(BaseModel):
    flight: FlightView
    passengers: list[ManifestPassenger]


class RegisteredBag(BaseModel):
    weight_kg: Weight
    tag_number: str | None


class CheckInView(BaseModel):
    flight: FlightView
    passenger: ManifestPassenger
    available_seats: list[SeatNumber]
    recommended_seat: SeatNumber | None
    baggage_allowance_kg: Decimal
    baggage: list[RegisteredBag]
    baggage_recorded: bool
    excess_confirmed: bool
    manual_labels_allowed: bool
    manual_labels: bool
    checked_in_at: datetime | None
    boarding_pass_barcode: str | None
