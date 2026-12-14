from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Annotated

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    false,
    func,
    text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


class Base(DeclarativeBase):
    pass


class Role(str, Enum):
    PASSENGER = "passenger"
    DISPATCHER = "dispatcher"
    CHECK_IN_AGENT = "check_in_agent"
    HR_MANAGER = "hr_manager"


class FlightStatus(str, Enum):
    SCHEDULED = "scheduled"
    CHECK_IN = "check_in"
    DELAYED = "delayed"
    DEPARTED = "departed"
    CANCELLED = "cancelled"


PrimaryKey = Annotated[int, mapped_column(Integer, primary_key=True)]
Timestamp = Annotated[datetime, mapped_column(DateTime(timezone=True))]


class Employee(Base):
    __tablename__ = "employees"

    id: Mapped[PrimaryKey]
    full_name: Mapped[str] = mapped_column(String(160))
    position: Mapped[str] = mapped_column(String(80))


class UserAccount(Base):
    __tablename__ = "user_accounts"
    __table_args__ = (
        CheckConstraint(
            "role IN ('passenger', 'dispatcher', 'check_in_agent', 'hr_manager')",
            name="ck_user_accounts_role",
        ),
        UniqueConstraint("passenger_id", name="uq_user_accounts_passenger"),
    )

    id: Mapped[PrimaryKey]
    login: Mapped[str] = mapped_column(String(80), unique=True)
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[str] = mapped_column(String(20))
    employee_id: Mapped[int | None] = mapped_column(ForeignKey("employees.id"), unique=True)
    passenger_id: Mapped[int | None] = mapped_column(
        ForeignKey("passengers.id", name="fk_user_accounts_passenger")
    )

    passenger: Mapped["Passenger | None"] = relationship()

    employee: Mapped[Employee | None] = relationship(lazy="joined")


class LoginSession(Base):
    __tablename__ = "login_sessions"

    token_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id", ondelete="CASCADE"), index=True)
    expires_at: Mapped[Timestamp] = mapped_column(index=True)

    user: Mapped[UserAccount] = relationship(lazy="joined")


class Airport(Base):
    __tablename__ = "airports"

    code: Mapped[str] = mapped_column(String(3), primary_key=True)
    name: Mapped[str] = mapped_column(String(100))
    city: Mapped[str] = mapped_column(String(80))
    time_zone: Mapped[str] = mapped_column(String(64))


class AircraftType(Base):
    __tablename__ = "aircraft_types"
    __table_args__ = (
        CheckConstraint("seat_capacity > 0", name="ck_aircraft_types_seat_capacity"),
    )

    id: Mapped[PrimaryKey]
    name: Mapped[str] = mapped_column(String(80), unique=True)
    seat_capacity: Mapped[int | None]


class Flight(Base):
    __tablename__ = "flights"
    __table_args__ = (
        UniqueConstraint("flight_number", name="uq_flights_number"),
        CheckConstraint("fare > 0", name="ck_flights_fare"),
        CheckConstraint("origin_code <> destination_code", name="ck_flights_route"),
        CheckConstraint("scheduled_departure < scheduled_arrival", name="ck_flights_schedule"),
        CheckConstraint(
            "actual_arrival IS NULL OR (actual_departure IS NOT NULL AND actual_arrival > actual_departure)",
            name="ck_flights_actual_times",
        ),
        CheckConstraint(
            "status IN ('scheduled', 'check_in', 'delayed', 'departed', 'cancelled')",
            name="ck_flights_status",
        ),
    )

    id: Mapped[PrimaryKey]
    flight_number: Mapped[str] = mapped_column(String(10))
    origin_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    destination_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    aircraft_type_id: Mapped[int] = mapped_column(ForeignKey("aircraft_types.id"))
    scheduled_departure: Mapped[Timestamp] = mapped_column(index=True)
    scheduled_arrival: Mapped[Timestamp]
    fare: Mapped[Decimal | None] = mapped_column(Numeric(10, 2))
    gate: Mapped[str | None] = mapped_column(String(12))
    status: Mapped[str] = mapped_column(String(16), server_default=FlightStatus.SCHEDULED.value)

    archived_at: Mapped[Timestamp | None]
    estimated_departure: Mapped[Timestamp | None]
    actual_departure: Mapped[Timestamp | None]
    actual_arrival: Mapped[Timestamp | None]

    origin: Mapped[Airport] = relationship(foreign_keys=[origin_code], lazy="joined")
    destination: Mapped[Airport] = relationship(foreign_keys=[destination_code], lazy="joined")
    aircraft_type: Mapped[AircraftType] = relationship(lazy="joined")


class FlightNotice(Base):
    __tablename__ = "flight_notices"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    message: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[Timestamp] = mapped_column(server_default=func.now())


class SeatPosition(Base):
    __tablename__ = "seat_positions"
    __table_args__ = (
        UniqueConstraint("aircraft_type_id", "position", name="uq_seat_positions_position"),
    )

    aircraft_type_id: Mapped[int] = mapped_column(ForeignKey("aircraft_types.id"), primary_key=True)
    seat_number: Mapped[str] = mapped_column(String(5), primary_key=True)
    position: Mapped[int]
    arm_m: Mapped[Decimal | None] = mapped_column(Numeric(7, 3))


class Passenger(Base):
    __tablename__ = "passengers"

    id: Mapped[PrimaryKey]
    full_name: Mapped[str] = mapped_column(Text)
    passport_number: Mapped[str] = mapped_column(Text)
    email: Mapped[str] = mapped_column(Text)
    phone: Mapped[str] = mapped_column(Text)


class BookingStatus(str, Enum):
    AWAITING_PAYMENT = "awaiting_payment"
    PAID = "paid"
    CANCELLED = "cancelled"


ACTIVE_BOOKING_STATUSES = (BookingStatus.AWAITING_PAYMENT, BookingStatus.PAID)
ACTIVE_BOOKING_INDEX = text("status IN ('awaiting_payment', 'paid')")


class Booking(Base):
    __tablename__ = "bookings"
    __table_args__ = (
        CheckConstraint("fare > 0", name="ck_bookings_fare"),
        CheckConstraint(
            "status IN ('awaiting_payment', 'paid', 'cancelled')", name="ck_bookings_status"
        ),
        Index(
            "uq_bookings_active_flight_seat", "flight_id", "seat_number",
            unique=True, postgresql_where=ACTIVE_BOOKING_INDEX,
        ),
        Index(
            "uq_bookings_active_flight_owner", "flight_id", "owner_id",
            unique=True, postgresql_where=ACTIVE_BOOKING_INDEX,
        ),
    )

    id: Mapped[PrimaryKey]
    reference: Mapped[str] = mapped_column(String(20), unique=True)
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), index=True)
    owner_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"), index=True)
    passenger_id: Mapped[int] = mapped_column(ForeignKey("passengers.id"))
    seat_number: Mapped[str] = mapped_column(String(5))
    fare: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    status: Mapped[str] = mapped_column(String(20))

    flight: Mapped[Flight] = relationship(lazy="joined")
    passenger: Mapped[Passenger] = relationship(lazy="joined")
    ticket: Mapped["Ticket | None"] = relationship(back_populates="booking", lazy="joined")
    check_in: Mapped["CheckIn | None"] = relationship(back_populates="booking")


class Ticket(Base):
    __tablename__ = "tickets"

    ticket_number: Mapped[str] = mapped_column(String(13), primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), unique=True)
    issued_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    email_sent_at: Mapped[Timestamp | None]

    booking: Mapped[Booking] = relationship(back_populates="ticket")
    email_attempted_at: Mapped[Timestamp | None]


class CheckIn(Base):
    __tablename__ = "check_ins"
    __table_args__ = (
        CheckConstraint(
            "(checked_in_at IS NULL) = (boarding_pass_barcode IS NULL)",
            name="ck_check_ins_completion",
        ),
    )

    id: Mapped[PrimaryKey]
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"), unique=True)
    checked_in_at: Mapped[Timestamp | None]
    boarding_pass_barcode: Mapped[str | None] = mapped_column(String(18), unique=True)
    baggage_recorded: Mapped[bool] = mapped_column(server_default=false())
    excess_confirmed: Mapped[bool] = mapped_column(server_default=false())
    label_failures: Mapped[int] = mapped_column(server_default="0")
    manual_labels: Mapped[bool] = mapped_column(server_default=false())

    booking: Mapped[Booking] = relationship(back_populates="check_in")
    baggage: Mapped[list["BaggageItem"]] = relationship(
        order_by="BaggageItem.id", cascade="all, delete-orphan"
    )


class BaggageItem(Base):
    __tablename__ = "baggage_items"
    __table_args__ = (
        CheckConstraint("weight_kg > 0", name="ck_baggage_items_weight"),
    )

    id: Mapped[PrimaryKey]
    check_in_id: Mapped[int] = mapped_column(ForeignKey("check_ins.id", ondelete="CASCADE"), index=True)
    tag_number: Mapped[str | None] = mapped_column(String(12), unique=True)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(6, 2))
