from datetime import date
from decimal import Decimal

from sqlalchemy import JSON, CheckConstraint, ForeignKey, Numeric, String, UniqueConstraint, func
from sqlalchemy.orm import Mapped, mapped_column

from aviapro.models import Base, PrimaryKey, Timestamp


class AircraftOperations(Base):
    __tablename__ = "aircraft_operations"

    aircraft_type_id: Mapped[int] = mapped_column(ForeignKey("aircraft_types.id"), primary_key=True)
    max_payload_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    empty_mass_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    reference_fuel_kg: Mapped[Decimal] = mapped_column(Numeric(10, 2))
    mac_m: Mapped[Decimal] = mapped_column(Numeric(7, 3))
    reference_cg_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    min_cg_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    max_cg_pct: Mapped[Decimal] = mapped_column(Numeric(5, 2))
    required_cabin_crew: Mapped[int]


class BaggageLoadOverride(Base):
    __tablename__ = "baggage_load_overrides"
    __table_args__ = (
        CheckConstraint("zone IN ('front', 'rear', 'offload')", name="ck_baggage_load_zone"),
    )

    bag_id: Mapped[int] = mapped_column(ForeignKey("baggage_items.id", ondelete="CASCADE"), primary_key=True)
    zone: Mapped[str] = mapped_column(String(8))


class LoadCalculation(Base):
    __tablename__ = "load_calculations"

    id: Mapped[PrimaryKey]
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), index=True)
    actor_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    input_hash: Mapped[str] = mapped_column(String(64))
    result: Mapped[dict] = mapped_column(JSON)
    calculated_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    confirmed_at: Mapped[Timestamp | None]


class CrewProfile(Base):
    __tablename__ = "crew_profiles"
    __table_args__ = (
        CheckConstraint("duty IN ('captain','first_officer','lead','cabin')", name="ck_crew_profile_duty"),
    )

    employee_id: Mapped[int] = mapped_column(ForeignKey("employees.id"), primary_key=True)
    staff_code: Mapped[str] = mapped_column(String(24), unique=True)
    duty: Mapped[str] = mapped_column(String(16))
    base_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    inbox_key_hash: Mapped[str | None] = mapped_column(String(64), unique=True)


class Certificate(Base):
    __tablename__ = "certificates"

    id: Mapped[PrimaryKey]
    employee_id: Mapped[int] = mapped_column(ForeignKey("crew_profiles.employee_id"), index=True)
    number: Mapped[str] = mapped_column(String(40), unique=True)
    expires_on: Mapped[date]


class AircraftQualification(Base):
    __tablename__ = "employee_aircraft_qualifications"

    employee_id: Mapped[int] = mapped_column(ForeignKey("crew_profiles.employee_id"), primary_key=True)
    aircraft_type_id: Mapped[int] = mapped_column(ForeignKey("aircraft_types.id"), primary_key=True)


class CrewDutyPeriod(Base):
    __tablename__ = "crew_duty_periods"
    __table_args__ = (CheckConstraint("starts_at < ends_at", name="ck_crew_duty_period_order"),)

    id: Mapped[PrimaryKey]
    employee_id: Mapped[int] = mapped_column(ForeignKey("crew_profiles.employee_id"), index=True)
    starts_at: Mapped[Timestamp]
    ends_at: Mapped[Timestamp]
    origin_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))
    destination_code: Mapped[str] = mapped_column(ForeignKey("airports.code"))


class Crew(Base):
    __tablename__ = "crews"
    __table_args__ = (CheckConstraint("starts_at < ends_at", name="ck_crews_period_order"),)

    id: Mapped[PrimaryKey]
    flight_id: Mapped[int] = mapped_column(ForeignKey("flights.id"), unique=True)
    approved_by: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"))
    approved_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    starts_at: Mapped[Timestamp]
    ends_at: Mapped[Timestamp]


class CrewAssignment(Base):
    __tablename__ = "crew_assignments"

    crew_id: Mapped[int] = mapped_column(ForeignKey("crews.id", ondelete="CASCADE"), primary_key=True)
    employee_id: Mapped[int] = mapped_column(ForeignKey("crew_profiles.employee_id"), primary_key=True)
    duty: Mapped[str] = mapped_column(String(16))


class CrewNotification(Base):
    __tablename__ = "crew_notifications"
    __table_args__ = (UniqueConstraint("crew_id", "employee_id", name="uq_crew_notification_recipient"),)

    id: Mapped[PrimaryKey]
    crew_id: Mapped[int] = mapped_column(ForeignKey("crews.id", ondelete="CASCADE"))
    employee_id: Mapped[int] = mapped_column(ForeignKey("crew_profiles.employee_id"), index=True)
    message: Mapped[str] = mapped_column(String(255))
    delivered_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    read_at: Mapped[Timestamp | None]
