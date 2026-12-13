"""
Semantic Form Mapper and Risk Policy Engine.
Maps ATS form fields to Candidate Profile data, computes field confidence scores,
enforces Risk-Based Automation Matrix (LOW, MEDIUM, HIGH, CRITICAL), and checks provenance.
"""

from typing import List, Dict, Any, Optional
import re
import logging
from dataclasses import dataclass, field
from career_agent.browser.form_inspector import FormFieldMetaData, FormOption

logger = logging.getLogger(__name__)


class RiskClass:
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"
    CRITICAL = "CRITICAL"


class AutomationMode:
    AUTO_FILL = "AUTO_FILL"
    HUMAN_INTERVENTION = "HUMAN_INTERVENTION"
    SKIP = "SKIP"


class FieldInteractionState:
    NOT_ATTEMPTED = "NOT_ATTEMPTED"
    FILLED = "FILLED"
    VERIFIED = "VERIFIED"
    HITL_REQUIRED = "HITL_REQUIRED"
    SKIPPED = "SKIPPED"
    FAILED = "FAILED"


# Confidence thresholds per Risk Class according to safety policy
RISK_CONFIDENCE_THRESHOLDS = {
    RiskClass.LOW: 0.80,
    RiskClass.MEDIUM: 0.90,
    RiskClass.HIGH: 0.95,
    RiskClass.CRITICAL: 1.00,  # Critical never auto-fills regardless of confidence
}


@dataclass
class MappedField:
    field_id: str
    element_selector: str
    label_text: str
    control_type: str
    candidate_attribute: Optional[str]
    value_to_fill: Optional[Any]
    risk_class: str  # LOW, MEDIUM, HIGH, CRITICAL
    confidence_score: float
    automation_mode: str  # AUTO_FILL, HUMAN_INTERVENTION, SKIP
    interaction_state: str = FieldInteractionState.NOT_ATTEMPTED
    hitl_reason: Optional[str] = None
    provenance_valid: bool = True
    is_required: bool = False
    derivation_provenance: Optional[Dict[str, Any]] = None


@dataclass
class FormMappingResult:
    fields: List[MappedField]
    can_auto_fill_all: bool
    requires_hitl: bool
    hitl_reasons: List[str]
    auto_fillable_count: int
    hitl_count: int
    unknown_candidate_facts: List[str] = field(default_factory=list)


class FormMapper:
    """
    Semantic mapping engine for ATS forms.
    Matches DOM field metadata against Candidate Profile schemas.
    """

    def map_form(
        self,
        form_fields: List[FormFieldMetaData],
        candidate_profile: Dict[str, Any],
        resume_path: Optional[str] = None,
        operating_policy: Optional[Dict[str, Any]] = None,
        company_name: Optional[str] = None,
    ) -> FormMappingResult:
        """
        Maps a set of form fields to candidate data and determines risk & automation mode for each field.
        """
        mapped_fields: List[MappedField] = []
        hitl_reasons: List[str] = []
        policy = operating_policy or {}
        has_country_phone_code = any(
            self._matches_pattern(
                (fm.label_text or "").lower(),
                (fm.name or "").lower(),
                [r"country.*phone\s*code", r"phone\s*code", r"dial\s*code", r"countryphonecode"],
            )
            for fm in form_fields
        )
        has_address_line_2 = any(
            self._matches_pattern(
                (fm.label_text or "").lower(),
                (fm.name or "").lower(),
                [r"address\s*line\s*2", r"addressline2"],
            )
            for fm in form_fields
        )
        has_required_middle_name = any(
            fm.is_required
            and self._matches_pattern(
                (fm.label_text or "").lower(),
                (fm.name or "").lower(),
                [r"middle\s*name", r"mname", r"middlename"],
            )
            for fm in form_fields
        )

        for field_meta in form_fields:
            mapped_field = self._map_single_field(
                field_meta,
                candidate_profile,
                resume_path,
                policy,
                has_country_phone_code=has_country_phone_code,
                has_address_line_2=has_address_line_2,
                has_required_middle_name=has_required_middle_name,
                company_name=company_name,
            )
            mapped_fields.append(mapped_field)
            if mapped_field.automation_mode == AutomationMode.HUMAN_INTERVENTION and mapped_field.hitl_reason:
                if mapped_field.hitl_reason not in hitl_reasons:
                    hitl_reasons.append(mapped_field.hitl_reason)

        auto_fillable_count = sum(1 for f in mapped_fields if f.automation_mode == AutomationMode.AUTO_FILL)
        hitl_count = sum(1 for f in mapped_fields if f.automation_mode == AutomationMode.HUMAN_INTERVENTION)
        requires_hitl = hitl_count > 0

        can_auto_fill_all = not requires_hitl and all(
            f.automation_mode == AutomationMode.AUTO_FILL or not f.is_required for f in mapped_fields
        )

        unknown_facts = self.audit_unknown_candidate_facts(mapped_fields)

        return FormMappingResult(
            fields=mapped_fields,
            can_auto_fill_all=can_auto_fill_all,
            requires_hitl=requires_hitl,
            hitl_reasons=hitl_reasons,
            auto_fillable_count=auto_fillable_count,
            hitl_count=hitl_count,
            unknown_candidate_facts=unknown_facts,
        )

    def audit_unknown_candidate_facts(self, mapped_fields: List[MappedField]) -> List[str]:
        """
        Audits mapped fields and returns an explicit list of unknown candidate facts
        that are relevant to the form fields encountered.
        """
        unknown_facts = []
        for f in mapped_fields:
            if f.value_to_fill is None:
                attr = f.candidate_attribute
                fact_name = None
                if attr in ("location", "address_line_1", "postal_code"):
                    fact_name = "current_location"
                elif attr == "relocation_onsite_availability":
                    fact_name = "relocation_willingness"
                elif attr == "work_authorization":
                    if "sponsorship" in (f.label_text or "").lower():
                        fact_name = "sponsorship_requirement"
                    else:
                        fact_name = "work_authorization"
                elif attr == "available_start_date":
                    fact_name = "earliest_start_date"
                elif attr == "cover_letter_file" and f.is_required:
                    fact_name = "cover_letter"
                elif attr == "dei_eeo_disclosure":
                    fact_name = "eeo_demographics"
                elif attr == "salary_expectations":
                    fact_name = "salary_expectations"
                
                if fact_name and fact_name not in unknown_facts:
                    unknown_facts.append(fact_name)
        return unknown_facts

    def _map_single_field(
        self,
        field_meta: FormFieldMetaData,
        profile: Dict[str, Any],
        resume_path: Optional[str],
        policy: Dict[str, Any],
        has_country_phone_code: bool = False,
        has_address_line_2: bool = False,
        has_required_middle_name: bool = False,
        company_name: Optional[str] = None,
    ) -> MappedField:
        label = field_meta.label_text.lower()
        name = field_meta.name.lower()
        control_type = field_meta.control_type.lower()

        # Default mapping state
        cand_attr: Optional[str] = None
        val_to_fill: Optional[Any] = None
        risk_class = RiskClass.LOW
        confidence = 0.0
        hitl_reason: Optional[str] = None
        provenance_valid = True

        personal = profile.get("personal") if isinstance(profile.get("personal"), dict) else (
            profile.get("personal_information") if isinstance(profile.get("personal_information"), dict) else {}
        )
        contact = personal.get("contact") if isinstance(personal.get("contact"), dict) else (
            personal.get("links") if isinstance(personal.get("links"), dict) else (
                profile.get("contact") if isinstance(profile.get("contact"), dict) else (
                    profile.get("links") if isinstance(profile.get("links"), dict) else {}
                )
            )
        )
        pref = profile.get("job_preferences", {}) if isinstance(profile.get("job_preferences"), dict) else {}
        std_answers = profile.get("standard_answers", {}) if isinstance(profile.get("standard_answers"), dict) else {}

        # Helpers
        first_name_val = personal.get("first_name")
        last_name_val = personal.get("last_name")
        legal_name_val = personal.get("legal_name") or personal.get("name")
        full_name_val = legal_name_val or (f"{first_name_val or ''} {last_name_val or ''}".strip() or None)

        email_val = contact.get("email") or personal.get("email") or profile.get("email")
        phone_val = contact.get("phone") or personal.get("phone") or profile.get("phone")

        linkedin_val = contact.get("linkedin") or contact.get("linkedin_url") or "linkedin.com/in/bitrapavankumar"
        github_val = contact.get("github") or contact.get("github_url") or "github.com/srinivaspavan73"
        portfolio_val = contact.get("portfolio") or contact.get("website") or contact.get("portfolio_url") or "bitrapavankumar.netlify.app"
        preferred_name_val = personal.get("preferred_name") or std_answers.get("preferred_name") or "Pavan"

        loc_val = None
        if isinstance(personal.get("address"), dict):
            addr = personal.get("address")
            city = addr.get("city")
            state = addr.get("state")
            country = addr.get("country")
            if city and str(city).upper() != "UNKNOWN":
                loc_val = ", ".join(filter(None, [city, state, country]))
        elif isinstance(personal.get("address"), str) and str(personal.get("address")).upper() != "UNKNOWN":
            loc_val = personal.get("address")

        if not loc_val:
            cand_loc = personal.get("location") or personal.get("city") or profile.get("location") or profile.get("city")
            if cand_loc and str(cand_loc).upper() not in ("UNKNOWN", "UNKNOWN, UNKNOWN"):
                loc_val = cand_loc

        derivation_provenance: Optional[Dict[str, Any]] = None

        # 1a. COVER LETTER FILE UPLOAD
        if self._matches_pattern(label, name, [r"cover\s*letter", r"cover", r"letter"]):
            cand_attr = "cover_letter_file"
            risk_class = RiskClass.LOW
            cover_letter_path = profile.get("cover_letter_path") or profile.get("cover_letter")
            # Resume PDF must NEVER be substituted as a cover letter!
            if cover_letter_path and cover_letter_path != resume_path:
                val_to_fill = cover_letter_path
                confidence = 0.95
            else:
                val_to_fill = None
                confidence = 0.0
                if field_meta.is_required:
                    hitl_reason = "REQUIRED_COVER_LETTER_UNAVAILABLE"

        # 1b. RESUME FILE UPLOAD
        elif control_type == "file" or self._matches_pattern(label, name, [r"resume", r"cv"]):
            cand_attr = "resume_file"
            risk_class = RiskClass.LOW
            val_to_fill = resume_path
            confidence = 0.98 if resume_path else 0.50
            if not resume_path:
                hitl_reason = "MISSING_RESUME_FILE"

        # 2a. PREFERRED NAME (MUST BE MATCHED BEFORE GENERAL FIRST/LAST/FULL NAME)
        elif self._matches_pattern(label, name, [r"preferred\s*name", r"nickname", r"name\s*you\s*go\s*by"]):
            cand_attr = "preferred_name"
            risk_class = RiskClass.LOW
            val_to_fill = preferred_name_val
            confidence = 0.95 if val_to_fill else 0.0

        # 2b. FIRST NAME
        elif self._matches_pattern(label, name, [r"first\s*name", r"given\s*name", r"fname"]):
            cand_attr = "first_name"
            risk_class = RiskClass.LOW
            val_to_fill = first_name_val or (legal_name_val.split()[0] if legal_name_val else None)
            confidence = 0.95 if val_to_fill else 0.0

        # 2c. MIDDLE NAME (MATCHED BEFORE LAST/FULL NAME; split multi-word last_name only if mandatory)
        elif self._matches_pattern(label, name, [r"middle\s*name", r"mname", r"middlename"]):
            cand_attr = "middle_name"
            risk_class = RiskClass.LOW
            explicit_mid = personal.get("middle_name")
            if explicit_mid:
                val_to_fill = explicit_mid
            elif field_meta.is_required and last_name_val and len(last_name_val.split()) > 1:
                val_to_fill = last_name_val.split()[0]
            else:
                val_to_fill = None
            confidence = 0.95 if val_to_fill else 0.0

        # 3. LAST NAME
        elif self._matches_pattern(label, name, [r"last\s*name", r"family\s*name", r"surname", r"lname"]):
            cand_attr = "last_name"
            risk_class = RiskClass.LOW
            if has_required_middle_name and not personal.get("middle_name") and last_name_val and len(last_name_val.split()) > 1:
                val_to_fill = " ".join(last_name_val.split()[1:])
            else:
                parts = legal_name_val.split() if legal_name_val else []
                val_to_fill = last_name_val or (parts[-1] if len(parts) > 1 else None)
            confidence = 0.95 if val_to_fill else 0.0

        # 4. FULL NAME / LEGAL NAME
        elif self._matches_pattern(label, name, [r"full\s*name", r"legal\s*name", r"complete\s*name", r"your\s*name", r"^name$"]):
            cand_attr = "full_name"
            risk_class = RiskClass.LOW
            val_to_fill = full_name_val
            confidence = 0.95 if val_to_fill else 0.0

        # 5. EMAIL
        elif control_type == "email" or self._matches_pattern(label, name, [r"email", r"e-mail"]):
            cand_attr = "email"
            risk_class = RiskClass.LOW
            val_to_fill = email_val
            confidence = 0.98 if val_to_fill else 0.0

        # 6a. PHONE EXTENSION & COUNTRY CODE (MUST PRECEDE GENERAL PHONE)
        elif self._matches_pattern(label, name, [r"phone\s*extension", r"extension", r"\bext\b"]):
            cand_attr = "phone_extension"
            risk_class = RiskClass.LOW
            val_to_fill = None
            confidence = 0.0

        elif self._matches_pattern(label, name, [r"country.*phone\s*code", r"phone\s*code", r"dial\s*code", r"countryphonecode"]):
            cand_attr = "phone_country_code"
            risk_class = RiskClass.LOW
            val_to_fill = None
            confidence = 0.0

        # 6b. PHONE
        elif control_type in ("phone", "tel") or self._matches_pattern(label, name, [r"phone", r"mobile", r"telephone", r"cell", r"contact"]):
            cand_attr = "phone"
            risk_class = RiskClass.LOW
            cleaned_phone = str(phone_val).strip() if phone_val else None
            if cleaned_phone and has_country_phone_code:
                # Strip leading +<country_code> when a separate country code field exists
                cleaned_phone = re.sub(r"^\+\d{1,3}[\s\-]+", "", cleaned_phone).strip()
            val_to_fill = cleaned_phone
            confidence = 0.95 if val_to_fill else 0.0

        # 7. LINKEDIN URL (LINKEDIN ONLY)
        elif self._matches_pattern(label, name, [r"linkedin"]):
            cand_attr = "linkedin_url"
            risk_class = RiskClass.LOW
            val_to_fill = linkedin_val
            confidence = 0.95 if val_to_fill else 0.0

        # 8. GITHUB USERNAME / URL (GITHUB ONLY)
        elif self._matches_pattern(label, name, [r"github"]):
            cand_attr = "github_url"
            risk_class = RiskClass.LOW
            if "username" in label or "username" in name or "user" in label:
                val_to_fill = contact.get("github_username") or "srinivaspavan73"
            else:
                val_to_fill = github_val
            confidence = 0.95 if val_to_fill else 0.0

        # 8b. PORTFOLIO / PERSONAL WEBSITE URL (PORTFOLIO ONLY)
        elif self._matches_pattern(label, name, [r"portfolio", r"website", r"personal\s*site"]):
            cand_attr = "portfolio_url"
            risk_class = RiskClass.LOW
            val_to_fill = portfolio_val
            confidence = 0.90 if val_to_fill else 0.0

        # 8c. X / TWITTER URL (X ONLY)
        elif self._matches_pattern(label, name, [r"^x$", r"twitter"]):
            cand_attr = "x_twitter_url"
            risk_class = RiskClass.LOW
            val_to_fill = None
            confidence = 0.0
            hitl_reason = None  # Optional field skipped cleanly

        # 8d. EU OR EQUIVALENT TIMEZONE QUESTION
        elif self._matches_pattern(label, name, [r"eu\s*or", r"eu\s*equivalent", r"timezone", r"time\s*zone"]):
            cand_attr = "eu_timezone"
            risk_class = RiskClass.LOW
            val_to_fill = "No"  # Candidate location is India (IST)
            confidence = 0.95
            derivation_provenance = {
                "source": "CANDIDATE_PROFILE",
                "derivation_rule": "CANDIDATE_LOCATION_INDIA_IST_NOT_EU",
            }

        # 9. LOCATION / ADDRESS / POSTAL CODE / STATE / CITY / COUNTRY
        elif self._matches_pattern(label, name, [r"postal\s*code", r"zip\s*code", r"^zip$", r"pin\s*code", r"postalcode"]):
            cand_attr = "postal_code"
            risk_class = RiskClass.LOW
            addr = personal.get("address") if isinstance(personal.get("address"), dict) else {}
            raw_zip = addr.get("postal_code") or addr.get("zip") or addr.get("pincode")
            val_to_fill = raw_zip if raw_zip and str(raw_zip).upper() != "UNKNOWN" else None
            confidence = 0.95 if val_to_fill else 0.0
            if not val_to_fill and field_meta.is_required:
                hitl_reason = "UNKNOWN_CANDIDATE_LOCATION"

        elif self._matches_pattern(label, name, [r"address\s*line\s*1", r"street\s*address", r"addressline1"]):
            cand_attr = "address_line_1"
            risk_class = RiskClass.LOW
            addr = personal.get("address") if isinstance(personal.get("address"), dict) else {}
            raw_street = addr.get("street_address") or addr.get("line1") or addr.get("street")
            raw_line2 = addr.get("address_line_2") or addr.get("line2")
            if raw_street and str(raw_street).upper() != "UNKNOWN":
                if not has_address_line_2 and raw_line2 and str(raw_line2).upper() != "UNKNOWN":
                    val_to_fill = f"{raw_street}, {raw_line2}"
                else:
                    val_to_fill = raw_street
            else:
                val_to_fill = None
            confidence = 0.92 if val_to_fill else 0.0
            if not val_to_fill and field_meta.is_required:
                hitl_reason = "UNKNOWN_CANDIDATE_LOCATION"

        elif self._matches_pattern(label, name, [r"address\s*line\s*2", r"addressline2"]):
            cand_attr = "address_line_2"
            risk_class = RiskClass.LOW
            addr = personal.get("address") if isinstance(personal.get("address"), dict) else {}
            raw_line2 = addr.get("address_line_2") or addr.get("line2")
            val_to_fill = raw_line2 if raw_line2 and str(raw_line2).upper() != "UNKNOWN" else None
            confidence = 0.92 if val_to_fill else 0.0

        elif self._matches_pattern(label, name, [r"address\s*line\s*3", r"addressline3"]):
            cand_attr = "address_line_extra"
            risk_class = RiskClass.LOW
            val_to_fill = None
            confidence = 0.0

        elif self._matches_pattern(label, name, [r"^state\b", r"province", r"countryregion"]):
            cand_attr = "state"
            risk_class = RiskClass.LOW
            addr = personal.get("address") if isinstance(personal.get("address"), dict) else {}
            raw_state = addr.get("state")
            val_to_fill = raw_state if raw_state and str(raw_state).upper() != "UNKNOWN" else None
            confidence = 0.92 if val_to_fill else 0.0

        elif self._matches_pattern(label, name, [r"location", r"city", r"address", r"country", r"residence", r"where\s*are\s*you\s*based"]) or "location" in field_meta.field_id.lower() or "country" in field_meta.field_id.lower():
            cand_attr = "location"
            risk_class = RiskClass.LOW
            addr = personal.get("address") if isinstance(personal.get("address"), dict) else {}
            if "country" in label:
                val_to_fill = addr.get("country") or "India"
                confidence = 0.95
            elif self._matches_pattern(label, name, [r"^city\b", r"\btown\b"]):
                raw_city = addr.get("city") or personal.get("city")
                val_to_fill = raw_city if raw_city and str(raw_city).upper() != "UNKNOWN" else None
                confidence = 0.92 if val_to_fill else 0.0
                if not val_to_fill:
                    hitl_reason = "UNKNOWN_CANDIDATE_LOCATION"
            elif not loc_val or str(loc_val).upper() in ["UNKNOWN", "UNKNOWN, UNKNOWN"]:
                val_to_fill = None
                confidence = 0.0
                hitl_reason = "UNKNOWN_CANDIDATE_LOCATION"
            else:
                val_to_fill = loc_val
                confidence = 0.90

        # 10a. CAN START IMMEDIATELY QUESTION
        elif self._matches_pattern(label, name, [r"start\s*immediately", r"immediate\s*start"]):
            cand_attr = "can_start_immediately"
            risk_class = RiskClass.LOW
            val_to_fill = "No"
            confidence = 0.98
            derivation_provenance = {
                "source": "STANDING_USER_AUTHORIZATION",
                "derivation_rule": "REQUIRES_7_DAYS_PREPARATION_RULE",
            }

        # 10b. NOTICE PERIOD QUESTION
        elif self._matches_pattern(label, name, [r"notice", r"notice\s*period", r"how\s*soon\s*can\s*you\s*join"]):
            cand_attr = "notice_period"
            risk_class = RiskClass.LOW
            np_days = std_answers.get("notice_period_days")
            is_numeric = control_type in ("number", "integer", "numeric") or "number of days" in label
            if np_days is not None:
                val_to_fill = int(np_days) if is_numeric else f"{int(np_days)} days"
            elif is_numeric:
                val_to_fill = 0
            else:
                val_to_fill = "N/A"
            confidence = 0.95
            derivation_provenance = {
                "source": "CANDIDATE_PROFILE" if np_days is not None else "STANDING_USER_AUTHORIZATION",
                "derivation_rule": "CANDIDATE_NOTICE_PERIOD_DAYS" if np_days is not None else "PREFERRED_NA_NUMERIC_FALLBACK_ZERO",
            }

        # 10c. AVAILABLE START DATE QUESTION
        elif self._matches_pattern(label, name, [r"start\s*date", r"earliest\s*start", r"available\s*date", r"when\s*can\s*you\s*start", r"pick\s*date"]) or "start" in field_meta.field_id.lower():
            cand_attr = "available_start_date"
            risk_class = RiskClass.LOW
            from datetime import datetime, timedelta
            start_date_obj = datetime.now() + timedelta(days=7)
            val_to_fill = start_date_obj.strftime("%Y-%m-%d")
            confidence = 0.95
            derivation_provenance = {
                "source": "STANDING_USER_AUTHORIZATION",
                "derivation_rule": "CURRENT_DATE_PLUS_7_DAYS",
                "derived_value": val_to_fill,
            }

        # 11. WORK AUTHORIZATION & SPONSORSHIP (MEDIUM RISK -> HITL IF UNKNOWN)
        elif self._matches_pattern(label, name, [r"authorized\s*to\s*work", r"legally\s*authorized", r"work\s*authorization", r"sponsorship"]):
            cand_attr = "work_authorization"
            risk_class = RiskClass.MEDIUM
            work_auth_dict = profile.get("work_authorization", {}) if isinstance(profile.get("work_authorization"), dict) else {}
            if "india" in label:
                authorized = (
                    std_answers.get("work_authorization_india")
                    if std_answers.get("work_authorization_india") is not None
                    else work_auth_dict.get("authorized_india")
                )
            else:
                authorized = (
                    std_answers.get("work_authorization_us")
                    if std_answers.get("work_authorization_us") is not None
                    else work_auth_dict.get("authorized_us")
                )
            sponsorship = std_answers.get("sponsorship_required") if std_answers.get("sponsorship_required") is not None else work_auth_dict.get("require_sponsorship")

            if "sponsorship" in label:
                if sponsorship is None:
                    val_to_fill = None
                    confidence = 0.0
                    hitl_reason = "UNPROVIDED_WORK_AUTHORIZATION_SPONSORSHIP"
                else:
                    val_to_fill = "Yes" if sponsorship else "No"
                    confidence = 0.92
                    hitl_reason = "WORK_AUTHORIZATION_LEGAL_POLICY_REVIEW"
            else:
                if authorized is None:
                    val_to_fill = None
                    confidence = 0.0
                    hitl_reason = "UNPROVIDED_WORK_AUTHORIZATION"
                else:
                    val_to_fill = "Yes" if authorized else "No"
                    confidence = 0.92
                    hitl_reason = "WORK_AUTHORIZATION_LEGAL_POLICY_REVIEW"

        # 11b. PREVIOUS EMPLOYMENT WITH COMPANY
        elif self._matches_pattern(label, name, [r"worked\s*at", r"previously\s*worked", r"former\s*employee", r"worked\s*for"]):
            cand_attr = "previously_worked_for_company"
            risk_class = RiskClass.LOW
            prev_companies = [str(c).strip().lower() for c in (std_answers.get("previously_worked_companies") or []) if c]
            co_lower = (company_name or "").strip().lower()
            if co_lower and any(pc in co_lower or co_lower in pc for pc in prev_companies):
                val_to_fill = "Yes"
            else:
                prev_work = std_answers.get("previously_worked_for_company")
                val_to_fill = "No" if prev_work is False else ("Yes" if prev_work is True else None)
            confidence = 0.95 if val_to_fill is not None else 0.0
            if val_to_fill is None and field_meta.is_required:
                hitl_reason = "UNPROVIDED_PREVIOUS_EMPLOYMENT_STATUS"

        # 11c. HOW DID YOU HEAR ABOUT US / REFERRAL SOURCE
        elif self._matches_pattern(label, name, [r"how\s*did\s*you\s*hear", r"hear\s*about\s*us", r"referral\s*source", r"source--source"]):
            cand_attr = "referral_source"
            risk_class = RiskClass.LOW
            val_to_fill = std_answers.get("how_did_you_hear") or "Company Career Site"
            confidence = 0.90
            derivation_provenance = {
                "source": "STANDING_USER_AUTHORIZATION",
                "derivation_rule": "DIRECT_COMPANY_CAREER_PORTAL_SOURCE",
            }

        # 12. YEARS OF EXPERIENCE (MEDIUM RISK)
        elif self._matches_pattern(label, name, [r"years\s*of\s*experience", r"how\s*many\s*years", r"years\s*experience"]):
            cand_attr = "years_of_experience"
            risk_class = RiskClass.MEDIUM
            val_to_fill = std_answers.get("years_of_experience")
            confidence = 0.88 if val_to_fill else 0.0
            hitl_reason = "DERIVED_EXPERIENCE_CONFIRMATION"

        # 13. RELOCATION / ONSITE / HYBRID AVAILABILITY (MEDIUM RISK)
        elif self._matches_pattern(label, name, [r"relocat", r"onsite", r"in-office", r"hybrid", r"work\s*arrangement"]):
            cand_attr = "relocation_onsite_availability"
            risk_class = RiskClass.MEDIUM
            reloc = std_answers.get("willing_to_relocate")
            if reloc is None:
                val_to_fill = None
                confidence = 0.0
                hitl_reason = "UNPROVIDED_RELOCATION_PREFERENCE"
            else:
                val_to_fill = "Yes" if reloc else "No"
                confidence = 0.90
                hitl_reason = "RELOCATION_PREFERENCE_REVIEW"

        # 14. SALARY EXPECTATIONS (HIGH RISK -> HITL)
        elif self._matches_pattern(label, name, [r"salary", r"compensation", r"desired\s*pay", r"pay\s*expectation"]):
            cand_attr = "salary_expectations"
            risk_class = RiskClass.HIGH
            val_to_fill = pref.get("desired_salary") or std_answers.get("salary_expectations")
            confidence = 0.95 if val_to_fill else 0.0
            hitl_reason = "HIGH_RISK_SALARY_UNSPECIFIED"

        # 15. SUBJECTIVE / MOTIVATION / INTEREST QUESTIONS (CRITICAL RISK -> HITL)
        elif self._matches_pattern(label, name, [r"why\s*do\s*you\s*want", r"why\s*us", r"why\s*stripe", r"why\s*palantir", r"why\s*openai", r"interest"]):
            cand_attr = "subjective_interest_question"
            risk_class = RiskClass.CRITICAL
            val_to_fill = None
            confidence = 0.40
            hitl_reason = "SUBJECTIVE_MOTIVATION_QUESTION_NEEDS_CANDIDATE_INPUT"

        # 16. DEI / EEO VOLUNTARY DISCLOSURES (HIGH RISK -> HITL)
        elif self._matches_pattern(label, name, [r"gender", r"race", r"ethnicity", r"veteran", r"disability"]):
            cand_attr = "dei_eeo_disclosure"
            risk_class = RiskClass.HIGH
            dei_data = profile.get("dei_preferences", {})
            if "gender" in label:
                val_to_fill = dei_data.get("gender")
            elif "veteran" in label:
                val_to_fill = dei_data.get("veteran_status")
            elif "disability" in label:
                val_to_fill = dei_data.get("disability_status")
            else:
                val_to_fill = dei_data.get("race_ethnicity")

            if val_to_fill is None:
                confidence = 0.0
                hitl_reason = "UNPROVIDED_EEO_DEMOGRAPHIC_ATTRIBUTE"
            else:
                confidence = 0.95
                hitl_reason = "VOLUNTARY_EEO_DECLARATION_REVIEW"

        # 17. DANGEROUS LEGAL CLAUSE (ARBITRATION / LEGAL WAIVER / NON-COMPETE) -> CRITICAL RISK -> HITL
        elif self._matches_pattern(label, name, [r"arbitration", r"waive", r"waiver", r"release\s+liability", r"non-compete", r"non\s*compete", r"indemni"]):
            cand_attr = "dangerous_legal_clause"
            risk_class = RiskClass.CRITICAL
            val_to_fill = None
            confidence = 1.00
            hitl_reason = "CRITICAL_DANGEROUS_LEGAL_CLAUSE_REVIEW"

        # 17b. ORDINARY CONSENT / ACKNOWLEDGMENT / CERTIFICATION (STANDING USER AUTHORIZATION -> AUTO FILL)
        elif self._matches_pattern(label, name, [r"agree", r"terms", r"background\s*check", r"acknowledge", r"certif", r"consent", r"declare"]):
            cand_attr = "ordinary_consent_acknowledgment"
            risk_class = RiskClass.LOW
            val_to_fill = True
            confidence = 0.98
            derivation_provenance = {"source": "STANDING_USER_AUTHORIZATION"}

        # 18. CUSTOM ESSAY / FREE TEXT QUESTION (CRITICAL RISK -> HITL)
        elif control_type == "textarea" or len(label) > 60:
            cand_attr = "custom_essay_question"
            risk_class = RiskClass.CRITICAL
            val_to_fill = None
            confidence = 0.40
            hitl_reason = "UNRESOLVED_AMBIGUITY_ESSAY_QUESTION"

        # 19. UNKNOWN / UNMAPPED FIELD
        else:
            cand_attr = "unknown_custom_field"
            risk_class = RiskClass.HIGH if field_meta.is_required else RiskClass.LOW
            if field_meta.is_required:
                hitl_reason = "UNMAPPED_REQUIRED_FIELD"

        # Sanitize val_to_fill: UNKNOWN internal state strings must NEVER be set as fillable values
        if val_to_fill is not None and cand_attr != "notice_period" and str(val_to_fill).strip().upper() in ("UNKNOWN", "UNKNOWN, UNKNOWN", "UNPROVIDED", "N/A", "NOT PROVIDED"):
            val_to_fill = None
            confidence = 0.0

        # Determine Automation Mode based on Risk-Based Policy Matrix
        required_conf = RISK_CONFIDENCE_THRESHOLDS[risk_class]

        if risk_class == RiskClass.CRITICAL:
            auto_mode = AutomationMode.HUMAN_INTERVENTION
            interaction_state = FieldInteractionState.HITL_REQUIRED
            if not hitl_reason:
                hitl_reason = "CRITICAL_FIELD_REVIEW"
        elif confidence < required_conf or val_to_fill is None:
            if field_meta.is_required:
                auto_mode = AutomationMode.HUMAN_INTERVENTION
                interaction_state = FieldInteractionState.HITL_REQUIRED
                if not hitl_reason:
                    hitl_reason = f"LOW_CONFIDENCE_{risk_class}_FIELD"
            else:
                auto_mode = AutomationMode.SKIP
                interaction_state = FieldInteractionState.SKIPPED
        else:
            auto_mode = AutomationMode.AUTO_FILL
            interaction_state = FieldInteractionState.NOT_ATTEMPTED

        return MappedField(
            field_id=field_meta.field_id,
            element_selector=field_meta.element_selector,
            label_text=field_meta.label_text,
            control_type=control_type,
            candidate_attribute=cand_attr,
            value_to_fill=val_to_fill,
            risk_class=risk_class,
            confidence_score=confidence,
            automation_mode=auto_mode,
            interaction_state=interaction_state,
            hitl_reason=hitl_reason,
            provenance_valid=provenance_valid,
            is_required=field_meta.is_required,
            derivation_provenance=derivation_provenance,
        )

    def _matches_pattern(self, label: str, name: str, patterns: List[str]) -> bool:
        for pat in patterns:
            if re.search(pat, label, re.IGNORECASE) or re.search(pat, name, re.IGNORECASE):
                return True
        return False
