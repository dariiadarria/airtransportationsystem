from datetime import date, datetime
from re import compile, split
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, field_validator

from aviapro.schemas import AirportView, Fare, FlightView, IataCode

TicketNumber = Annotated[str, StringConstraints(pattern=r"^[0-9]{13}$")]


PASSPORT = compile(r"(?:[0-9]{4} ?|[0-9]{2} [0-9]{2} )[0-9]{6}")
RUSSIAN_PHONE = compile(
    r"(?:\+7 *|[78] *)?(?:[0-9]{3}|\([0-9]{3}\))[ -]?[0-9]{3}[ -]?[0-9]{2}[ -]?[0-9]{2}"
)


class PassengerRecord(BaseModel):
    full_name: str
    passport_number: str
    email: str
    phone: str


class PassengerDetails(PassengerRecord):
    model_config = ConfigDict(extra="forbid")

    full_name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=2, max_length=160)]
    passport_number: Annotated[str, StringConstraints(strip_whitespace=True, max_length=12)]
    email: Annotated[EmailStr, Field(max_length=254)]
    phone: Annotated[str, StringConstraints(strip_whitespace=True, max_length=25)]

    @field_validator("full_name")
    @classmethod
    def validate_name(cls, value: str) -> str:
        words = [word for word in value.split(" ") if word]
        if len(words) < 2 or any(
            not part.isalpha() for word in words for part in split(r"[-'’]", word)
        ):
            raise ValueError("Введите фамилию и имя буквами. Отчество укажите при наличии.")
        return " ".join(words)

    @field_validator("passport_number")
    @classmethod
    def validate_passport(cls, value: str) -> str:
        if not PASSPORT.fullmatch(value):
            raise ValueError("Укажите 4 цифры серии и 6 цифр номера паспорта РФ.")
        digits = value.replace(" ", "")
        return f"{digits[:4]} {digits[4:]}"

    @field_validator("email", mode="before")
    @classmethod
    def validate_email_address(cls, value: object) -> object:
        if isinstance(value, str):
            value = value.strip()
            if any(char.isspace() or char in "<>" for char in value):
                raise ValueError("Укажите только адрес электронной почты.")
        return value

    @field_validator("phone")
    @classmethod
    def validate_phone(cls, value: str) -> str:
        if not RUSSIAN_PHONE.fullmatch(value):
            raise ValueError("Укажите 10 цифр российского номера после +7.")
        digits = "".join(char for char in value if char in "0123456789")
        return "+7" + digits[-10:]


class ReserveInput(PassengerDetails):
    flight_id: Annotated[int, Field(gt=0, le=2_147_483_647, strict=True)]


class FlightSearch(BaseModel):
    origin_code: IataCode
    destination_code: IataCode
    day: date
    max_fare: Fare | None = None


class SaleFlight(FlightView):
    fare: Fare
    available_seats: int


class PassengerCatalog(BaseModel):
    airports: list[AirportView]
    details: PassengerRecord | None


class TicketView(BaseModel):
    ticket_number: TicketNumber
    issued_at: datetime
    email_status: Literal["sent", "failed", "not_configured", "pending"]


class PurchasedTicket(BaseModel):
    reference: str
    ticket_number: str
    flight: FlightView


class BookingView(BaseModel):
    reference: str
    seat_number: str
    status: Literal["awaiting_payment", "paid", "cancelled"]
    fare: Fare
    flight: FlightView
    passenger: PassengerRecord
    ticket: TicketView | None
    demo_sms: list[str] = Field(default_factory=list)


class PaymentInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    method: Literal["demo-approved", "demo-declined"]


class TicketLookup(BaseModel):
    ticket_number: TicketNumber


class TicketStatusView(BaseModel):
    ticket_number: TicketNumber
    flight_number: str
    flight_status: str
    booking_status: str
    seat_number: str
    origin_city: str
    destination_city: str
    departure_at: datetime
    estimated: bool = False
    previous_flight_number: str | None = None
    previous_flight_status: str | None = None
    gate: str | None


class TelegramView(BaseModel):
    url: str | None
