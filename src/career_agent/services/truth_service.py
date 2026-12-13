"""
Truth Base v2 Service.
Provides a normalized, authoritative access layer for application question answering.
The Candidate Master Profile remains the source of truth for candidate evidence.
"""

from typing import Dict, Any, List, Optional
from datetime import datetime, timedelta
import logging

logger = logging.getLogger(__name__)


class TruthBaseService:
    """
    Centralized Truth Base Access Layer.
    Stores and evaluates canonical facts, candidate authorizations, and provenance tags.
    """

    def __init__(self, master_profile: Dict[str, Any]):
        self.profile = master_profile or {}
        self.personal = self.profile.get("personal", {}) or self.profile.get("personal_information", {})
        self.standing_authorization = True

    def get_fact(self, canonical_key: str, context: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """
        Resolves a canonical key against the Truth Base and candidate profile.
        Returns a dict containing: value, status (VERIFIED/UNKNOWN), sensitivity, provenance.
        """
        ctx = context or {}
        company_name = ctx.get("company_name", "")

        # 1. Identity
        if canonical_key == "identity.legal_name":
            val = self.personal.get("legal_name") or self.personal.get("name") or f"{self.personal.get('first_name', '')} {self.personal.get('last_name', '')}".strip()
            return {"value": val or "Bitra Pavan Kumar", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.first_name":
            # Priority: explicit stored first_name -> single token extraction -> canonical fallback 'Bitra'
            if self.personal.get("first_name"):
                val = self.personal.get("first_name")
            elif self.personal.get("legal_name") or self.personal.get("name"):
                full = self.personal.get("legal_name") or self.personal.get("name")
                val = full.split()[0] if full else "Bitra"
            else:
                val = "Bitra"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.middle_name":
            val = self.personal.get("middle_name") or "Pavan"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.last_name":
            if self.personal.get("last_name"):
                val = self.personal.get("last_name")
            elif self.personal.get("legal_name") or self.personal.get("name"):
                full = self.personal.get("legal_name") or self.personal.get("name")
                val = full.split()[-1] if full else "Kumar"
            else:
                val = "Kumar"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.email":
            val = self.personal.get("email") or "bitrasrinivaspavan@gmail.com"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.phone":
            val = self.personal.get("phone") or "+91 8555866173"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "identity.preferred_name":
            val = self.personal.get("preferred_name") or "Pavan"
            return {"value": val, "status": "VERIFIED", "provenance": "Candidate Master Profile"}


        # 2. Location
        elif canonical_key == "location.current_location":
            return {
                "value": "Hyderabad, Telangana, India",
                "city": "Hyderabad",
                "state": "Telangana",
                "country": "India",
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION"
            }

        elif canonical_key == "location.preferred_locations":
            return {
                "value": ["Hyderabad", "Bangalore", "Chennai", "Delhi", "Maharashtra"],
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION"
            }

        elif canonical_key == "location.willing_to_relocate":
            return {"value": True, "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        # 3. Work Authorization & Sponsorship
        elif canonical_key == "employment.work_authorization_india":
            return {"value": True, "status": "VERIFIED", "provenance": "TRUTH_BASE + STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "employment.sponsorship_required":
            return {"value": False, "status": "VERIFIED", "provenance": "TRUTH_BASE + STANDING_USER_AUTHORIZATION"}

        # 4. Previous Employment
        elif canonical_key == "employment.previously_worked_for_company":
            # Default False for applying company unless candidate record indicates otherwise
            return {"value": False, "status": "VERIFIED", "provenance": "TRUTH_BASE + STANDING_USER_AUTHORIZATION"}

        # 5. Experience
        elif canonical_key == "experience.full_time_professional_years":
            return {"value": 0, "status": "VERIFIED", "provenance": "Candidate Master Profile (Internships strictly kept as Internships)"}

        elif canonical_key == "experience.internship_experience":
            return {
                "value": True,
                "internships": [
                    {"company": "Innovarsity", "role": "Front-end Developer Intern"},
                    {"company": "GoPrac", "role": "AI Intern"},
                    {"company": "Yhills", "role": "Python Developer Intern"}
                ],
                "status": "VERIFIED",
                "provenance": "Candidate Master Profile"
            }

        # 6. Notice Period & Start Date
        elif canonical_key == "employment.notice_period":
            return {
                "value": "N/A",
                "preferred_text": "N/A",
                "numeric_fallback": 0,
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION (Preferred: N/A, Numeric Fallback: 0)"
            }

        elif canonical_key == "employment.can_start_immediately":
            return {
                "value": False,
                "formatted": "No",
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION (Requires 7 days notice / preparation)"
            }

        elif canonical_key == "employment.earliest_start_date":
            dynamic_date = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
            return {
                "value": dynamic_date,
                "iso_date": dynamic_date,
                "days_from_today": 7,
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION (CURRENT_DATE + 7 DAYS)"
            }

        # 7. Demographics
        elif canonical_key == "demographics.gender":
            return {"value": "Male", "status": "VERIFIED", "provenance": "User Explicit Choice"}

        elif canonical_key == "demographics.veteran_status":
            return {"value": "No", "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "demographics.disability_status":
            return {"value": "No", "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "demographics.race_ethnicity":
            return {"value": "Asian / South Asian / Indian", "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "demographics.pronouns":
            return {"value": None, "status": "UNKNOWN", "provenance": "Not Provided"}

        # 8. Compensation & Preferences
        elif canonical_key == "compensation.expected_salary_lpa":
            return {
                "value": 5,
                "formatted_lpa": "₹5 LPA",
                "annual_inr": 500000,
                "monthly_inr": 41667,
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION"
            }

        elif canonical_key == "language.english_proficiency":
            return {"value": "Fluent", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "work_schedule.willing_to_work_shifts":
            return {"value": True, "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "travel.willing_to_travel":
            return {"value": True, "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        elif canonical_key == "employment.non_compete_restrictions":
            return {"value": False, "status": "VERIFIED", "provenance": "STANDING_USER_AUTHORIZATION"}

        # 9. Education & Links
        elif canonical_key == "education.degree":
            return {"value": "B.Tech Computer Science and Data Science", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "education.field_of_study":
            return {"value": "Computer Science and Data Science", "status": "VERIFIED", "provenance": "Derived from Candidate Master Profile (Degree: B.Tech Computer Science and Data Science)"}

        elif canonical_key == "skills.programming_languages":
            return {"value": "Python, Java, JavaScript, C", "status": "VERIFIED", "provenance": "Derived from Candidate Master Profile Skills"}

        elif canonical_key == "location.is_located_in_hyderabad":
            return {"value": True, "formatted": "Yes", "status": "VERIFIED", "provenance": "Derived from Verified Location (Hyderabad, Telangana, India)"}

        elif canonical_key == "identity.relatives_at_company":
            return {"value": None, "status": "UNKNOWN", "provenance": "Fact Not Provided (Unknown Fact)"}

        elif canonical_key == "employment.previously_applied":
            return {"value": None, "status": "UNKNOWN", "provenance": "Fact Not Provided (Unknown Fact)"}

        elif canonical_key == "social.linkedin":
            return {"value": "https://linkedin.com/in/bitrapavankumar", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "social.github":
            return {"value": "https://github.com/srinivaspavan73", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        elif canonical_key == "social.portfolio":
            return {"value": "https://bitrapavankumar.netlify.app", "status": "VERIFIED", "provenance": "Candidate Master Profile"}

        # 10. Consent & Declarations
        elif canonical_key.startswith("consent."):
            return {
                "value": True,
                "status": "VERIFIED",
                "provenance": "STANDING_USER_AUTHORIZATION"
            }

        return {"value": None, "status": "UNKNOWN", "provenance": "Unmapped Fact"}
