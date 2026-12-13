import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "aircraft_operations",
        sa.Column("aircraft_type_id", sa.Integer(), sa.ForeignKey("aircraft_types.id"), primary_key=True),
        sa.Column("max_payload_kg", sa.Numeric(10, 2), nullable=False),
        sa.Column("empty_mass_kg", sa.Numeric(10, 2), nullable=False),
        sa.Column("reference_fuel_kg", sa.Numeric(10, 2), nullable=False),
        sa.Column("mac_m", sa.Numeric(7, 3), nullable=False),
        sa.Column("reference_cg_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("min_cg_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("max_cg_pct", sa.Numeric(5, 2), nullable=False),
        sa.Column("required_cabin_crew", sa.Integer(), nullable=False),
    )
    op.create_table(
        "baggage_load_overrides",
        sa.Column("bag_id", sa.Integer(), sa.ForeignKey("baggage_items.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("zone", sa.String(8), nullable=False),
        sa.CheckConstraint("zone IN ('front', 'rear', 'offload')", name="ck_baggage_load_zone"),
    )
    op.create_table(
        "load_calculations",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("flight_id", sa.Integer(), sa.ForeignKey("flights.id"), nullable=False, index=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("input_hash", sa.String(64), nullable=False),
        sa.Column("result", sa.JSON(), nullable=False),
        sa.Column("calculated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("confirmed_at", sa.DateTime(timezone=True)),
    )
    op.create_table(
        "crew_profiles",
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("employees.id"), primary_key=True),
        sa.Column("staff_code", sa.String(24), nullable=False, unique=True),
        sa.Column("duty", sa.String(16), nullable=False),
        sa.Column("base_code", sa.String(3), sa.ForeignKey("airports.code"), nullable=False),
        sa.Column("inbox_key_hash", sa.String(64), nullable=True, unique=True),
        sa.CheckConstraint("duty IN ('captain','first_officer','lead','cabin')", name="ck_crew_profile_duty"),
    )
    op.create_table(
        "certificates",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("crew_profiles.employee_id"), nullable=False, index=True),
        sa.Column("number", sa.String(40), nullable=False, unique=True),
        sa.Column("expires_on", sa.Date(), nullable=False),
    )
    op.create_table(
        "employee_aircraft_qualifications",
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("crew_profiles.employee_id"), primary_key=True),
        sa.Column("aircraft_type_id", sa.Integer(), sa.ForeignKey("aircraft_types.id"), primary_key=True),
    )
    op.create_table(
        "crew_duty_periods",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("crew_profiles.employee_id"), nullable=False, index=True),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("origin_code", sa.String(3), sa.ForeignKey("airports.code"), nullable=False),
        sa.Column("destination_code", sa.String(3), sa.ForeignKey("airports.code"), nullable=False),
        sa.CheckConstraint("starts_at < ends_at", name="ck_crew_duty_period_order"),
    )
    op.create_table(
        "crews",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("flight_id", sa.Integer(), sa.ForeignKey("flights.id"), nullable=False, unique=True),
        sa.Column("approved_by", sa.Integer(), sa.ForeignKey("user_accounts.id"), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("starts_at < ends_at", name="ck_crews_period_order"),
    )
    op.create_table(
        "crew_assignments",
        sa.Column("crew_id", sa.Integer(), sa.ForeignKey("crews.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("crew_profiles.employee_id"), primary_key=True),
        sa.Column("duty", sa.String(16), nullable=False),
    )
    op.create_table(
        "crew_notifications",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("crew_id", sa.Integer(), sa.ForeignKey("crews.id", ondelete="CASCADE"), nullable=False),
        sa.Column("employee_id", sa.Integer(), sa.ForeignKey("crew_profiles.employee_id"), nullable=False, index=True),
        sa.Column("message", sa.String(255), nullable=False),
        sa.Column("delivered_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("read_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("crew_id", "employee_id", name="uq_crew_notification_recipient"),
    )


def downgrade():
    for table in (
        "crew_notifications", "crew_assignments", "crews", "crew_duty_periods",
        "employee_aircraft_qualifications", "certificates", "crew_profiles",
        "load_calculations", "baggage_load_overrides", "aircraft_operations",
    ):
        op.drop_table(table)
