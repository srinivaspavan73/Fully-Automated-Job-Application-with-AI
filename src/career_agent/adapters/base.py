from abc import ABC, abstractmethod
from typing import List, Optional, Dict, Any
from pydantic import BaseModel, Field


class ExtractedJob(BaseModel):
    """
    Normalized Job Data structure extracted from any ATS or portal scraper.
    """
    ats_job_id: Optional[str] = Field(None, description="Original ATS job requisition ID")
    title: str = Field(..., description="Job title")
    job_url: str = Field(..., description="Job detail URL")
    apply_url: str = Field(..., description="Application page URL")
    location: Optional[str] = Field(None, description="Job location")
    is_remote: bool = Field(default=False, description="Is remote position")
    raw_description: Optional[str] = Field(None, description="Job description text / HTML")
    department: Optional[str] = Field(None, description="Department / team name")
    employment_type: Optional[str] = Field(None, description="Full-time, Part-time, Contract, etc.")
    posting_date: Optional[str] = Field(None, description="Posting date string")


class BaseATSAdapter(ABC):
    """
    Base abstract class for all ATS-specific job extraction adapters.
    """

    @abstractmethod
    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        """
        Extracts and normalizes job postings from career portal or ATS API.
        """
        pass
