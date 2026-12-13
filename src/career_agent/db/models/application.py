import uuid
from datetime import datetime, timezone
from typing import Optional, Dict, Any, List, TYPE_CHECKING
from sqlalchemy import String, Float, Integer, JSON, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.job import JobPosting
    from career_agent.db.models.candidate import CandidateProfile
    from career_agent.db.models.resume import GeneratedResume
    from career_agent.db.models.hitl import HITLIntervention
    from career_agent.db.models.audit import AuditLog


def generate_uuid() -> str:
    return str(uuid.uuid4())


class Application(Base):
    __tablename__ = "applications"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    job_id: Mapped[str] = mapped_column(String(36), ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False, index=True)
    candidate_id: Mapped[str] = mapped_column(String(36), ForeignKey("candidate_profiles.id"), nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(50), nullable=False, default="DISCOVERED")
    match_score: Mapped[float] = mapped_column(Float, nullable=False, default=0.0)
    match_rationale: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    generated_resume_id: Mapped[Optional[str]] = mapped_column(String(36), nullable=True)
    current_step: Mapped[int] = mapped_column(Integer, default=1)
    form_answers_json: Mapped[Optional[Dict[str, Any]]] = mapped_column(JSON, nullable=True)
    submitted_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    job: Mapped["JobPosting"] = relationship("JobPosting", back_populates="applications")
    candidate: Mapped["CandidateProfile"] = relationship("CandidateProfile", back_populates="applications")
    generated_resumes: Mapped[List["GeneratedResume"]] = relationship(
        "GeneratedResume", back_populates="application", cascade="all, delete-orphan"
    )
    hitl_interventions: Mapped[List["HITLIntervention"]] = relationship(
        "HITLIntervention", back_populates="application", cascade="all, delete-orphan"
    )
    audit_logs: Mapped[List["AuditLog"]] = relationship(
        "AuditLog", back_populates="application", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Application id={self.id} status='{self.status}' match_score={self.match_score}>"
