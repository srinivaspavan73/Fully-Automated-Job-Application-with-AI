"""
Question Normalizer Service.
Maps semantic question variations across Greenhouse, Lever, Ashby, Workday, and custom ATS forms
to canonical Truth Base keys and assigns Risk Categories.
"""

import re
from typing import Optional, Dict, Any, Tuple
import logging

logger = logging.getLogger(__name__)


class QuestionNormalizer:
    """
    Canonical Question Normalizer & Risk Classifier.
    Resolves diverse ATS form question labels to standardized canonical keys and risk categories.
    """

    PATTERNS: Dict[str, Tuple[re.Pattern, str]] = {
        # Contact & Personal Identity
        "first_name": (
            re.compile(r'\b(?:first\s+name|given\s+name|first_name)\b', re.I),
            "identity.first_name"
        ),
        "middle_name": (
            re.compile(r'\b(?:middle\s+name|middle_name)\b', re.I),
            "identity.middle_name"
        ),
        "last_name": (
            re.compile(r'\b(?:last\s+name|surname|family\s+name|last_name)\b', re.I),
            "identity.last_name"
        ),
        "email": (
            re.compile(r'\b(?:email|e-mail|email\s+address)\b', re.I),
            "identity.email"
        ),
        "phone": (
            re.compile(r'\b(?:phone|mobile|phone\s+number|contact\s+number|telephone)\b', re.I),
            "identity.phone"
        ),

        # Identity & Family Relationships
        "relatives_at_company": (
            re.compile(r'\b(?:relatives|family\s+members)\s+(?:working|employed)\b|\brelatives\s+at\s+this\s+company\b', re.I),
            "identity.relatives_at_company"
        ),

        # Application History
        "previously_applied": (
            re.compile(r'\b(?:previously|ever)\s+applied\s+(?:for\s+a\s+job|to\s+this\s+company|at\s+this\s+company)\b', re.I),
            "employment.previously_applied"
        ),

        # Work Authorization
        "work_auth_india": (
            re.compile(r'\b(?:authorized|legally authorized|permitted|right)\s+to\s+work\s+in\s+india\b', re.I),
            "employment.work_authorization_india"
        ),
        
        # Sponsorship
        "sponsorship": (
            re.compile(r'\b(?:require|need|visa)\s+sponsorship\b|\bsponsorship\s+now\s+or\s+in\s+the\s+future\b', re.I),
            "employment.sponsorship_required"
        ),

        # Previous Employment
        "prev_employment": (
            re.compile(r'\b(?:previously|ever)\s+(?:worked|employed)\s+(?:at|for|by)\b', re.I),
            "employment.previously_worked_for_company"
        ),

        # Notice Period
        "notice_period": (
            re.compile(r'\bnotice\s+period\b|\bhow\s+soon\s+can\s+you\s+join\b', re.I),
            "employment.notice_period"
        ),

        # Immediate Start Question
        "start_immediately": (
            re.compile(r'\b(?:can|able\s+to|available\s+to)\s+start\s+immediately\b|\bstart\s+immediately\b|\bimmediate\s+start\b', re.I),
            "employment.can_start_immediately"
        ),

        # Start Date / Availability
        "start_date": (
            re.compile(r'\b(?:earliest|available|start)\s+date\b|\bwhen\s+can\s+you\s+start\b', re.I),
            "employment.earliest_start_date"
        ),

        # Relocation & City Specific Location
        "relocation": (
            re.compile(r'\b(?:willing|agree)\s+to\s+relocate\b|\brelocation\b', re.I),
            "location.willing_to_relocate"
        ),
        "located_in_hyderabad": (
            re.compile(r'\b(?:currently\s+located\s+in\s+hyderabad|living\s+in\s+hyderabad|residing\s+in\s+hyderabad)\b', re.I),
            "location.is_located_in_hyderabad"
        ),

        # Education & Skills
        "field_of_study": (
            re.compile(r'\b(?:field\s+of\s+study|major|undergraduate\s+field|degree\s+subject)\b', re.I),
            "education.field_of_study"
        ),
        "programming_languages": (
            re.compile(r'\b(?:programming\s+languages|technical\s+skills|software\s+languages)\b', re.I),
            "skills.programming_languages"
        ),

        # Demographics
        "gender": (
            re.compile(r'\bgender(?:\s+identity)?\b', re.I),
            "demographics.gender"
        ),
        "veteran": (
            re.compile(r'\b(?:veteran|protected\s+veteran)\s+status\b|\bare\s+you\s+a\s+veteran\b', re.I),
            "demographics.veteran_status"
        ),
        "disability": (
            re.compile(r'\bdisability\s+status\b|\bidentify\s+as\s+a\s+person\s+with\s+a\s+disability\b', re.I),
            "demographics.disability_status"
        ),
        "race_ethnicity": (
            re.compile(r'\brace(?:\s*/\s*ethnicity)?\b|\bethnicity\b', re.I),
            "demographics.race_ethnicity"
        ),

        # Compensation
        "compensation": (
            re.compile(r'\b(?:expected|desired)\s+(?:ctc|salary|compensation)\b|\bsalary\s+expectations?\b', re.I),
            "compensation.expected_salary_lpa"
        ),

        # English & Schedule
        "english": (
            re.compile(r'\benglish\s+(?:proficiency|language|skills)\b', re.I),
            "language.english_proficiency"
        ),
        "shifts": (
            re.compile(r'\b(?:work|rotational)\s+shifts\b|\bcomfortable\s+with\s+shifts\b', re.I),
            "work_schedule.willing_to_work_shifts"
        ),
        "travel": (
            re.compile(r'\b(?:willing|able)\s+to\s+travel\b', re.I),
            "travel.willing_to_travel"
        ),

        # Restrictions / Non-compete
        "non_compete": (
            re.compile(r'\bnon-?compete\b|\bemployment\s+restrictions\b', re.I),
            "employment.non_compete_restrictions"
        ),

        # Ordinary Consent & Privacy Declarations
        "privacy_consent": (
            re.compile(r'\b(?:privacy|data\s+processing|gdpr|demographic)\s+consent\b|\bconsent\s+to\s+(?:collecting|storing|processing|demographic)\b', re.I),
            "consent.privacy_data_processing"
        ),
        "terms_acknowledgment": (
            re.compile(r'\b(?:terms\s+and\s+conditions|terms\s+of\s+service)\b|\bagree\s+to\s+the\s+terms\b', re.I),
            "consent.terms_acknowledgment"
        ),
        "accuracy_certification": (
            re.compile(r'\b(?:certify|declare|confirm)\s+that\s+submitted\s+information\s+is\s+accurate\b|\baccurate\s+to\s+the\s+best\s+of\s+my\s+knowledge\b', re.I),
            "consent.accuracy_certification"
        ),

        # Dangerous Legal Clauses (Requires HITL)
        "dangerous_arbitration": (
            re.compile(r'\b(?:binding\s+arbitration|waiver\s+of\s+jury\s+trial|class\s+action\s+waiver)\b', re.I),
            "dangerous.arbitration_clause"
        ),
        "dangerous_legal_waiver": (
            re.compile(r'\b(?:waive\s+legal\s+rights|release\s+from\s+liability)\b', re.I),
            "dangerous.legal_waiver"
        ),
    }

    HIGH_RISK_CATEGORIES = {
        "LEGAL", "SECURITY", "IDENTITY", "FINANCIAL", "DEMOGRAPHIC", "MEDICAL", "IMMIGRATION"
    }

    def normalize(self, label_text: str, name_attr: str = "", field_id: str = "") -> Tuple[Optional[str], float]:
        """
        Normalizes a question label to a canonical key and confidence score (0.0 to 1.0).
        """
        clean_text = f"{label_text} {name_attr} {field_id}".strip()
        if not clean_text:
            return None, 0.0

        for key_name, (pattern, canonical_key) in self.PATTERNS.items():
            if pattern.search(clean_text):
                return canonical_key, 0.95

        return None, 0.0

    def classify_risk_category(self, canonical_key: Optional[str], label_text: str = "") -> Tuple[str, bool]:
        """
        Classifies question into a risk category and returns (category, is_high_risk).
        """
        key = canonical_key or ""
        lbl = label_text.lower()

        if key.startswith("dangerous.") or "arbitration" in lbl or "waiver" in lbl or "non-compete" in lbl:
            return "LEGAL", True
        elif key.startswith("demographics.") or "race" in lbl or "ethnicity" in lbl or "gender" in lbl:
            return "DEMOGRAPHIC", True
        elif key.startswith("employment.work_authorization") or "passport" in lbl or "visa" in lbl:
            return "IMMIGRATION", True
        elif key.startswith("employment.sponsorship"):
            return "SPONSORSHIP", False
        elif key.startswith("identity.") or "father" in lbl or "ssn" in lbl or "pan" in lbl or "aadhaar" in lbl:
            return "IDENTITY", True
        elif key.startswith("compensation.") or "salary" in lbl or "ctc" in lbl:
            return "FINANCIAL", True
        elif "disability" in lbl or "medical" in lbl:
            return "MEDICAL", True
        elif key.startswith("consent."):
            return "CONSENT", False
        elif key.startswith("education.") or "degree" in lbl or "university" in lbl:
            return "EDUCATION", False
        elif key.startswith("experience."):
            return "EXPERIENCE", False
        elif key.startswith("skills.") or "languages" in lbl:
            return "SKILLS", False
        elif key.startswith("location.") or "address" in lbl or "city" in lbl:
            return "LOCATION", False
        elif key.startswith("employment."):
            return "EMPLOYMENT_HISTORY", False
        elif "contact" in lbl or "phone" in lbl or "email" in lbl:
            return "CONTACT_INFORMATION", False
        elif "notice" in lbl or "start date" in lbl:
            return "AVAILABILITY", False
        else:
            return "UNKNOWN", False
