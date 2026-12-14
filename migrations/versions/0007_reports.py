import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("flights", sa.Column("actual_departure", sa.DateTime(timezone=True)))
    op.add_column("flights", sa.Column("actual_arrival", sa.DateTime(timezone=True)))
    op.create_check_constraint(
        "ck_flights_actual_times", "flights",
        "actual_arrival IS NULL OR (actual_departure IS NOT NULL AND actual_arrival > actual_departure)",
    )
    op.create_table(
        "saved_reports",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("actor_id", sa.Integer(), sa.ForeignKey("user_accounts.id"), nullable=False, index=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("snapshot", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("saved_reports")
    op.drop_constraint("ck_flights_actual_times", "flights", type_="check")
    op.drop_column("flights", "actual_arrival")
    op.drop_column("flights", "actual_departure")
