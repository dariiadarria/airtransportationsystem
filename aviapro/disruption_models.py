from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Numeric, String, Text, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from aviapro.models import Base, PrimaryKey, Timestamp


class FlightDisruption(Base):
    __tablename__ = "flight_disruptions"

    id: Mapped[PrimaryKey]
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    kind: Mapped[str] = mapped_column(String(12))
    reason_code: Mapped[str] = mapped_column(String(16))
    reason: Mapped[str] = mapped_column(String(240))
    estimated_departure: Mapped[Timestamp | None]
    created_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    confirmed_at: Mapped[Timestamp | None]


class DisruptionPassenger(Base):
    __tablename__ = "disruption_passengers"
    __table_args__ = (UniqueConstraint("disruption_id", "booking_id", name="uq_disruption_booking"),)

    id: Mapped[PrimaryKey]
    disruption_id: Mapped[int] = mapped_column(ForeignKey("flight_disruptions.id"), index=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id"))
    original_seat: Mapped[str] = mapped_column(String(5))
    replacement_flight_id: Mapped[int | None] = mapped_column(ForeignKey("flights.id"))
    replacement_seat: Mapped[str | None] = mapped_column(String(5))
    previous_checkin: Mapped[dict | None] = mapped_column(JSON)


class Compensation(Base):
    __tablename__ = "compensations"

    passenger_id: Mapped[int] = mapped_column(ForeignKey("disruption_passengers.id"), primary_key=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    reason: Mapped[str] = mapped_column(String(100))
    calculated_at: Mapped[Timestamp] = mapped_column(server_default=func.now())


class NotificationDelivery(Base):
    __tablename__ = "notification_deliveries"
    __table_args__ = (
        UniqueConstraint("passenger_id", "channel", name="uq_disruption_channel"),
        CheckConstraint("channel IN ('email', 'sms')", name="ck_disruption_channel"),
    )

    id: Mapped[PrimaryKey]
    passenger_id: Mapped[int] = mapped_column(ForeignKey("disruption_passengers.id"))
    channel: Mapped[str] = mapped_column(String(5))
    status: Mapped[str] = mapped_column(String(20), index=True)
    message: Mapped[str] = mapped_column(Text)
    attempted_at: Mapped[Timestamp | None]
    attempts: Mapped[list[dict]] = mapped_column(JSON)
    provider_id: Mapped[str | None] = mapped_column(String(34))
    next_check_at: Mapped[Timestamp | None]
