import re
from typing import Optional
from pydantic import BaseModel
from career_agent.db.models import JobPosting
from career_agent.schemas.preferences import JobPreferencesSchema


class PreFilterResult(BaseModel):
    is_eligible: bool
    rejection_reason: Optional[str] = None


class PreFilterEvaluator:
    """
    Deterministic Hard Rule Pre-Filter Engine.
    Evaluates instant rejection criteria before vector embeddings or LLM calls.
    """

    INDIA_LOCATION_MARKERS = (
        "india", "hyderabad", "bengaluru", "bangalore", "chennai", "pune",
        "mumbai", "navi mumbai", "thane", "gurugram", "gurgaon", "noida",
        "delhi", "new delhi", "kolkata", "ahmedabad", "kochi", "cochin",
        "trivandrum", "thiruvananthapuram", "jaipur", "chandigarh", "indore",
        "coimbatore", "nagpur", "bhubaneswar", "visakhapatnam", "vizag",
        "telangana", "karnataka", "maharashtra", "tamil nadu",
    )

    @staticmethod
    def evaluate(job: JobPosting, prefs: JobPreferencesSchema) -> PreFilterResult:
        title_lower = job.title.lower()
        desc_lower = (job.raw_description or "").lower()
        loc_lower = (job.location or "").lower()
        url_lower = f"{job.job_url or ''} {job.apply_url or ''}".lower()

        # 1. Excluded Roles Check
        for exc_role in prefs.excluded_roles:
            if exc_role.strip().lower() in title_lower:
                return PreFilterResult(
                    is_eligible=False,
                    rejection_reason=f"Job title '{job.title}' matches excluded role filter '{exc_role}'"
                )

        # 2. Excluded Keywords Check (In title or description)
        for exc_kw in prefs.excluded_keywords:
            kw_lower = exc_kw.strip().lower()
            if kw_lower and (kw_lower in title_lower or kw_lower in desc_lower):
                return PreFilterResult(
                    is_eligible=False,
                    rejection_reason=f"Job posting contains excluded keyword '{exc_kw}'"
                )

        # 3. Excluded Locations Check
        for exc_loc in prefs.excluded_locations:
            loc_k = exc_loc.strip().lower()
            if loc_k and loc_k in loc_lower:
                return PreFilterResult(
                    is_eligible=False,
                    rejection_reason=f"Job location '{job.location}' matches excluded location '{exc_loc}'"
                )

        # 4. Required Country Filter (e.g. India-only)
        if prefs.required_country:
            req_country = prefs.required_country.strip().lower()
            if req_country == "india":
                is_in_country = any(
                    marker in loc_lower or marker in url_lower
                    for marker in PreFilterEvaluator.INDIA_LOCATION_MARKERS
                )
            else:
                is_in_country = req_country in loc_lower or req_country in url_lower
            if not is_in_country:
                return PreFilterResult(
                    is_eligible=False,
                    rejection_reason=f"Job location '{job.location or job.apply_url}' is outside required country '{prefs.required_country}'"
                )

        # 5. Remote Work Arrangement Filter
        if prefs.remote_preference == "remote_only" and not job.is_remote and "remote" not in loc_lower:
            return PreFilterResult(
                is_eligible=False,
                rejection_reason="Position is not remote, but user preference is remote_only"
            )

        return PreFilterResult(is_eligible=True, rejection_reason=None)
