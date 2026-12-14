from sqlalchemy import JSON, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column

from aviapro.models import Base, PrimaryKey, Timestamp


class SavedReport(Base):
    __tablename__ = "saved_reports"

    id: Mapped[PrimaryKey]
    actor_id: Mapped[int] = mapped_column(ForeignKey("user_accounts.id"), index=True)
    created_at: Mapped[Timestamp] = mapped_column(server_default=func.now())
    snapshot: Mapped[dict] = mapped_column(JSON)
