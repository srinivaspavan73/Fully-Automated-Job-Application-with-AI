import uuid
from datetime import datetime, timezone
from typing import Dict, Any, TYPE_CHECKING
from sqlalchemy import String, Text, Boolean, JSON, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.application import Application


def generate_uuid() -> str:
    return str(uuid.uuid4())


class GeneratedResume(Base):
    __tablename__ = "generated_resumes"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    application_id: Mapped[str] = mapped_column(String(36), ForeignKey("applications.id", ondelete="CASCADE"), nullable=False, index=True)
    resume_content_json: Mapped[Dict[str, Any]] = mapped_column(JSON, nullable=False)
    typst_source: Mapped[str] = mapped_column(Text, nullable=False)
    pdf_blob_path: Mapped[str] = mapped_column(String(1024), nullable=False)
    provenance_verified: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    application: Mapped["Application"] = relationship("Application", back_populates="generated_resumes")

    def __repr__(self) -> str:
        return f"<GeneratedResume id={self.id} application_id={self.application_id} verified={self.provenance_verified}>"
