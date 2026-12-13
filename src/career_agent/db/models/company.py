import uuid
from datetime import datetime, timezone
from typing import List, TYPE_CHECKING
from sqlalchemy import String, DateTime
from sqlalchemy.orm import Mapped, mapped_column, relationship
from career_agent.db.base import Base

if TYPE_CHECKING:
    from career_agent.db.models.portal import PortalCapability
    from career_agent.db.models.job import JobPosting


def generate_uuid() -> str:
    return str(uuid.uuid4())


class Company(Base):
    __tablename__ = "companies"

    id: Mapped[str] = mapped_column(String(36), primary_key=True, default=generate_uuid)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    domain: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    website_url: Mapped[str] = mapped_column(String(1024), nullable=True)
    career_page_url: Mapped[str] = mapped_column(String(1024), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    # Relationships
    portal_capabilities: Mapped[List["PortalCapability"]] = relationship(
        "PortalCapability", back_populates="company", cascade="all, delete-orphan"
    )
    job_postings: Mapped[List["JobPosting"]] = relationship(
        "JobPosting", back_populates="company", cascade="all, delete-orphan"
    )

    def __repr__(self) -> str:
        return f"<Company id={self.id} name='{self.name}' domain='{self.domain}'>"
