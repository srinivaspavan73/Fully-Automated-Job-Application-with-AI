import uuid
from datetime import datetime, timezone
from typing import Dict, Any, List, TYPE_CHECKING
from sqlalchemy import String, Boolean, JSON, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.application import Application


def generate_uuid() -> str:
    return str(uuid.uuid4())


class CandidateProfile(Base):
    __tablename__ = "candidate_profiles"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    profile_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    applications: Mapped[List["Application"]] = relationship("Application", back_populates="candidate")

    def __repr__(self) -> str:
        return f"<CandidateProfile id={self.id} is_active={self.is_active}>"
