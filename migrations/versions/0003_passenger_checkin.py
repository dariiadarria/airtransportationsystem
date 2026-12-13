import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "seat_positions", sa.Column("arm_m", sa.Numeric(7, 3), nullable=True)
    )
    op.create_table(
        "check_ins",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("booking_id", sa.Integer(), sa.ForeignKey("bookings.id"), nullable=False, unique=True),
        sa.Column("checked_in_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("boarding_pass_barcode", sa.String(18), nullable=True, unique=True),
        sa.Column("baggage_recorded", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("excess_confirmed", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("label_failures", sa.Integer(), server_default="0", nullable=False),
        sa.Column("manual_labels", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.CheckConstraint(
            "(checked_in_at IS NULL) = (boarding_pass_barcode IS NULL)",
            name="ck_check_ins_completion",
        ),
    )
    op.create_table(
        "baggage_items",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("check_in_id", sa.Integer(), sa.ForeignKey("check_ins.id", ondelete="CASCADE"), nullable=False),
        sa.Column("tag_number", sa.String(12), nullable=True, unique=True),
        sa.Column("weight_kg", sa.Numeric(6, 2), nullable=False),
        sa.CheckConstraint("weight_kg > 0", name="ck_baggage_items_weight"),
    )
    op.create_index("ix_baggage_items_check_in_id", "baggage_items", ["check_in_id"])


def downgrade():
    op.drop_table("baggage_items")
    op.drop_table("check_ins")
    op.drop_column("seat_positions", "arm_m")
