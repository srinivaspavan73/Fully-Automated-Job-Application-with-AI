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

    @staticmethod
    def evaluate(job: JobPosting, prefs: JobPreferencesSchema) -> PreFilterResult:
        title_lower = job.title.lower()
        desc_lower = (job.raw_description or "").lower()
        loc_lower = (job.location or "").lower()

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

        # 4. Remote Work Arrangement Filter
        if prefs.remote_preference == "remote_only" and not job.is_remote and "remote" not in loc_lower:
            return PreFilterResult(
                is_eligible=False,
                rejection_reason="Position is not remote, but user preference is remote_only"
            )

        return PreFilterResult(is_eligible=True, rejection_reason=None)
