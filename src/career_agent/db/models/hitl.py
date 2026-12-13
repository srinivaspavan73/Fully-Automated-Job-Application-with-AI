import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, TYPE_CHECKING
from sqlalchemy import String, JSON, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.application import Application


def generate_uuid() -> str:
    return str(uuid.uuid4())


class HITLIntervention(Base):
    __tablename__ = "hitl_interventions"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    reason: Mapped[str] = mapped_column(String(100), nullable=False)
    context_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    user_decision: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    resolved_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    application: Mapped["Application"] = relationship("Application", back_populates="hitl_interventions")

    def __repr__(self) -> str:
        return f"<HITLIntervention id={self.id} reason='{self.reason}' application_id={self.application_id}>"
