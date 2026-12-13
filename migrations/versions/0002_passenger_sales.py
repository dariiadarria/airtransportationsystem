import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None

ACTIVE = sa.text("status IN ('awaiting_payment', 'paid')")


def upgrade():
    op.add_column("aircraft_types", sa.Column("seat_capacity", sa.Integer(), nullable=True))
    op.create_check_constraint(
        "ck_aircraft_types_seat_capacity", "aircraft_types", "seat_capacity > 0"
    )
    op.add_column("flights", sa.Column("fare", sa.Numeric(10, 2), nullable=True))
    op.add_column("flights", sa.Column("gate", sa.String(12), nullable=True))
    op.create_check_constraint("ck_flights_fare", "flights", "fare > 0")

    op.create_table(
        "seat_positions",
        sa.Column("aircraft_type_id", sa.Integer(), sa.ForeignKey("aircraft_types.id"), primary_key=True),
        sa.Column("seat_number", sa.String(5), primary_key=True),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.UniqueConstraint("aircraft_type_id", "position", name="uq_seat_positions_position"),
    )
    op.create_table(
        "passengers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("full_name", sa.Text(), nullable=False),
        sa.Column("passport_number", sa.Text(), nullable=False),
        sa.Column("email", sa.Text(), nullable=False),
        sa.Column("phone", sa.Text(), nullable=False),
    )
    op.add_column("user_accounts", sa.Column("passenger_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        "fk_user_accounts_passenger", "user_accounts", "passengers", ["passenger_id"], ["id"]
    )
    op.create_unique_constraint("uq_user_accounts_passenger", "user_accounts", ["passenger_id"])

    op.create_table(
        "bookings",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("reference", sa.String(20), nullable=False, unique=True),
        sa.Column("flight_id", sa.Integer(), sa.ForeignKey("flights.id"), nullable=False),
        sa.Column("owner_id", sa.Integer(), sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("passenger_id", sa.Integer(), sa.ForeignKey("passengers.id"), nullable=False),
        sa.Column("seat_number", sa.String(5), nullable=False),
        sa.Column("fare", sa.Numeric(10, 2), nullable=False),
        sa.Column("status", sa.String(20), nullable=False),
        sa.CheckConstraint("fare > 0", name="ck_bookings_fare"),
        sa.CheckConstraint(
            "status IN ('awaiting_payment', 'paid', 'cancelled')", name="ck_bookings_status"
        ),
    )
    op.create_index("ix_bookings_flight_id", "bookings", ["flight_id"])
    op.create_index("ix_bookings_owner_id", "bookings", ["owner_id"])
    op.create_index(
        "uq_bookings_active_flight_seat", "bookings", ["flight_id", "seat_number"],
        unique=True, postgresql_where=ACTIVE,
    )
    op.create_index(
        "uq_bookings_active_flight_owner", "bookings", ["flight_id", "owner_id"],
        unique=True, postgresql_where=ACTIVE,
    )
    op.create_table(
        "tickets",
        sa.Column("ticket_number", sa.String(13), primary_key=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=False, unique=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("email_sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_attempted_at", sa.DateTime(timezone=True), nullable=True),
    )


def downgrade():
    op.drop_table("tickets")
    op.drop_table("bookings")
    op.drop_constraint("uq_user_accounts_passenger", "user_accounts")
    op.drop_constraint("fk_user_accounts_passenger", "user_accounts")
    op.drop_column("user_accounts", "passenger_id")
    op.drop_table("passengers")
    op.drop_table("seat_positions")
    op.drop_constraint("ck_flights_fare", "flights")
    op.drop_column("flights", "gate")
    op.drop_column("flights", "fare")
    op.drop_constraint("ck_aircraft_types_seat_capacity", "aircraft_types")
    op.drop_column("aircraft_types", "seat_capacity")
