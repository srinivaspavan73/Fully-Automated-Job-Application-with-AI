from typing import List, Optional
from pydantic import BaseModel, Field


class JobPreferencesSchema(BaseModel):
    """
    Candidate Job Preferences & Automation Thresholds.
    """
    target_roles: List[str] = Field(
        default_factory=lambda: ["Backend Engineer", "Software Engineer", "DevOps Engineer", "Python Developer"],
        description="Target job titles to match against"
    )
    excluded_roles: List[str] = Field(
        default_factory=lambda: ["Intern", "Frontend Developer", "Sales", "Recruiter", "Data Entry", "Salesforce"],
        description="Explicitly excluded job titles"
    )
    excluded_keywords: List[str] = Field(
        default_factory=lambda: ["COBOL", "PHP", "WordPress"],
        description="Excluded technology or domain keywords"
    )
    preferred_locations: List[str] = Field(
        default_factory=lambda: ["Hyderabad", "Bengaluru", "Remote", "India"],
        description="Preferred employment locations"
    )
    excluded_locations: List[str] = Field(
        default_factory=list,
        description="Explicitly excluded locations"
    )
    required_country: Optional[str] = Field(
        default=None,
        description="If set, only accept jobs located in this country (e.g., 'India')"
    )
    max_experience_years: Optional[int] = Field(
        default=None,
        description="If set, reject jobs requiring more than this many minimum years of experience"
    )
    remote_preference: str = Field(
        default="hybrid",
        description="remote_only | hybrid_only | remote_or_hybrid | any"
    )
    min_salary: Optional[float] = Field(None, description="Minimum desired salary")
    min_match_score: float = Field(default=0.70, description="Minimum match score threshold (0.0 to 1.0)")
    auto_apply_threshold: float = Field(default=0.85, description="Threshold above which auto-apply is eligible")
    review_threshold: float = Field(default=0.70, description="Threshold between review and ignore")
    max_applications_per_day: int = Field(default=20, description="Daily submission cap")
    max_applications_per_company: int = Field(default=2, description="Max applications allowed per company")
