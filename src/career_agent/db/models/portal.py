import uuid
from datetime import datetime, timezone
from typing import Optional, TYPE_CHECKING
from sqlalchemy import String, Float, Boolean, DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.company import Company


def generate_uuid() -> str:
    return str(uuid.uuid4())


class PortalCapability(Base):
    __tablename__ = "portal_capabilities"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    company_id: Mapped[str] = mapped_column(String(36), ForeignKey("companies.id", ondelete="CASCADE"), nullable=False, index=True)
    ats_platform: Mapped[str] = mapped_column(String(100), nullable=False, default="CUSTOM")  # GREENHOUSE, LEVER, ASHBY, etc.
    extraction_tier: Mapped[str] = mapped_column(String(50), nullable=False, default="TIER_3_HTML")
    reliability_score: Mapped[float] = mapped_column(Float, default=1.0)
    has_captcha: Mapped[bool] = mapped_column(Boolean, default=False)
    has_cloudflare: Mapped[bool] = mapped_column(Boolean, default=False)
    last_scan_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    company: Mapped["Company"] = relationship("Company", back_populates="portal_capabilities")

    def __repr__(self) -> str:
        return f"<PortalCapability company_id={self.company_id} ats='{self.ats_platform}' tier='{self.extraction_tier}'>"


class PortalAccountRegistry(Base):
    """
    Persistent registry tracking ATS candidate portal account state per candidate, ATS, tenant, and email.
    Stores only credential_id reference (never stores plaintext passwords).
    """
    __tablename__ = "portal_account_registry"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    candidate_id: Mapped[str] = mapped_column(String(100), nullable=False, index=True, default="default_candidate")
    ats_platform: Mapped[str] = mapped_column(String(100), nullable=False, index=True, default="WORKDAY")
    tenant: Mapped[str] = mapped_column(String(100), nullable=False, index=True, default="invesco")
    email: Mapped[str] = mapped_column(String(255), nullable=False, index=True, default="bitrasrinivaspavan@gmail.com")
    credential_id: Mapped[str] = mapped_column(String(100), nullable=False, default="job_portal_default")
    state: Mapped[str] = mapped_column(String(100), nullable=False, default="UNKNOWN")
    last_attempt_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_response_summary: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc), onupdate=lambda: datetime.now(timezone.utc)
    )

    def __repr__(self) -> str:
        return f"<PortalAccountRegistry candidate='{self.candidate_id}' ats='{self.ats_platform}' tenant='{self.tenant}' email='{self.email}' state='{self.state}'>"

