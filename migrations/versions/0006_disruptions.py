import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("flights", sa.Column("estimated_departure", sa.DateTime(timezone=True)))
    op.create_table(
        "flight_disruptions",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("flight_id", sa.Integer(), sa.ForeignKey("flights.id"), nullable=False, index=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("kind", sa.String(12), nullable=False),
        sa.Column("reason_code", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(240), nullable=False),
        sa.Column("estimated_departure", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "disruption_passengers",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("disruption_id", sa.Integer(), sa.ForeignKey("flight_disruptions.id"), nullable=False, index=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=False),
        sa.Column("original_seat", sa.String(5), nullable=False),
        sa.Column("replacement_flight_id", sa.Integer(), sa.ForeignKey("flights.id")),
        sa.Column("replacement_seat", sa.String(5)),
        sa.Column("previous_checkin", sa.JSON()),
        sa.UniqueConstraint("disruption_id", "booking_id", name="uq_disruption_booking"),
    )
    op.create_table(
        "compensations",
        sa.Column("passenger_id", sa.Integer(), sa.ForeignKey("disruption_passengers.id"), primary_key=True),
        sa.Column("amount", sa.Numeric(10, 2), nullable=False),
        sa.Column("reason", sa.String(100), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
    )
    op.create_table(
        "notification_deliveries",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("passenger_id", sa.Integer(), sa.ForeignKey("disruption_passengers.id"), nullable=False),
        sa.Column("channel", sa.String(5), nullable=False),
        sa.Column("status", sa.String(20), nullable=False, index=True),
        sa.Column("message", sa.Text(), nullable=False),
        sa.Column("attempted_at", sa.DateTime(timezone=True)),
        sa.Column("attempts", sa.JSON(), nullable=False),
        sa.Column("provider_id", sa.String(34)),
        sa.Column("next_check_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("passenger_id", "channel", name="uq_disruption_channel"),
        sa.CheckConstraint("channel IN ('email', 'sms')", name="ck_disruption_channel"),
    )


def downgrade():
    for table in ("notification_deliveries", "compensations", "disruption_passengers", "flight_disruptions"):
        op.drop_table(table)
    op.drop_column("flights", "estimated_departure")
