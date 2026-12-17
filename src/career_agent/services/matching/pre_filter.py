import re
from typing import Optional, Tuple
from pydantic import BaseModel
from career_agent.db.models import JobPosting
from career_agent.schemas.preferences import JobPreferencesSchema


WORD_NUMBER_MAP = {
    "zero": 0, "one": 1, "two": 2, "three": 3, "four": 4, "five": 5,
    "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "eleven": 11, "twelve": 12, "fifteen": 15,
}
_WORD_NUM_PATTERN = re.compile(
    r"\b(" + "|".join(WORD_NUMBER_MAP.keys()) + r")(?=\s*(?:-|to|–|—|\+|\s*(?:years|yrs|year|yr|months|mos)))",
    re.IGNORECASE,
)

RANGE_EXP_REGEX = re.compile(
    r"\b(\d+)\s*(?:-|to|–|—)\s*(\d+)\s*\+?\s*(?:years|yrs|year|yr)\b",
    re.IGNORECASE,
)
SINGLE_EXP_REGEX = re.compile(
    r"(?:\b(?:minimum|min|at\s+least)\s*(?:experience\s*[:\-]?\s*)?(\d+)\s*\+?\s*(?:years|yrs|year|yr)?\b"
    r"|\b(?:minimum\s+experience|exp(?:erience)?\s+required)\s*[:\-]\s*(\d+)\s*\+?\s*(?:years|yrs|year|yr)?\b"
    r"|\b(\d+)\s*\+\s*(?:years|yrs|year|yr)\b"
    r"|\b(\d+)\s+(?:years|yrs|year|yr)(?:\s+of)?\s+(?:[a-z]+\s+){0,2}(?:experience|exp)\b)",
    re.IGNORECASE,
)
MONTHS_EXP_REGEX = re.compile(
    r"\b(\d+)\s*\+?\s*(?:months|mos)\b[^.\n]{0,30}?\b(?:experience|exp)\b",
    re.IGNORECASE,
)
_PREFERRED_EXP_LINE_REGEX = re.compile(
    r"\b(?:preferred|nice\s+to\s+have|good\s+to\s+have|bonus|desired|plus)\b",
    re.IGNORECASE,
)


def _normalize_exp_text(text: str) -> str:
    return _WORD_NUM_PATTERN.sub(lambda m: str(WORD_NUMBER_MAP[m.group(1).lower()]), text)


def extract_experience_bounds(text: str) -> Tuple[Optional[int], Optional[int]]:
    """
    Extract (min_required_years, max_range_years) mentioned as experience requirements.
    Handles digits, word-form numbers ('three years'), months ('36+ months'), and
    ignores preferred/bonus clauses when required clauses are present.
    Returns (None, None) when no years-of-experience requirement is found.
    """
    if not text:
        return None, None

    norm_full = _normalize_exp_text(text)
    clauses = [c.strip() for c in re.split(r"[\n.;]+", norm_full) if c.strip()]
    non_pref_text = "\n".join(c for c in clauses if not _PREFERRED_EXP_LINE_REGEX.search(c))

    def _scan_chunk(chunk: str) -> Tuple[list[int], list[int]]:
        mins: list[int] = []
        uppers: list[int] = []
        for m in RANGE_EXP_REGEX.finditer(chunk):
            low, high = int(m.group(1)), int(m.group(2))
            if 0 <= low <= high <= 30:
                mins.append(low)
                uppers.append(high)

        # Mask range expressions before matching single-number requirements so "0-2 years of experience"
        # is not double-counted as "2 years of experience".
        masked = RANGE_EXP_REGEX.sub(" ", chunk)
        for m in SINGLE_EXP_REGEX.finditer(masked):
            raw_num = next((g for g in m.groups() if g is not None), None)
            if raw_num is not None:
                val = int(raw_num)
                if 0 <= val <= 30:
                    mins.append(val)

        for m in MONTHS_EXP_REGEX.finditer(masked):
            months = int(m.group(1))
            if 12 <= months <= 360:
                mins.append(months // 12)
        return mins, uppers

    found_mins, found_uppers = _scan_chunk(non_pref_text) if non_pref_text else ([], [])
    if not found_mins:
        found_mins, found_uppers = _scan_chunk(norm_full)

    if not found_mins:
        return None, None
    return max(found_mins), (max(found_uppers) if found_uppers else None)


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
    INDIA_CITY_CODES_REGEX = re.compile(r"\b(?:BLR|HYD|BOM|MAA|PNQ|GGN|CCU|COK|DEL|NCR)\b")
    US_INDIANA_CONTEXT_REGEX = re.compile(
        r"\b(?:indianapolis|fort\s+wayne|south\s+bend|bloomington|lafayette|evansville|"
        r"carmel|fishers|muncie|noblesville|terre\s+haute|gary|hammond|kokomo|usa|united\s+states)\b",
        re.IGNORECASE,
    )

    @staticmethod
    def evaluate(job: JobPosting, prefs: JobPreferencesSchema) -> PreFilterResult:
        title_lower = job.title.lower()
        desc_lower = (job.raw_description or "").lower()
        loc_lower = (job.location or "").lower()
        url_lower = f"{job.job_url or ''} {job.apply_url or ''}".lower()

        # 1. Excluded Roles Check (whole-word/phrase boundary so 'Intern' does not match 'Internal')
        for exc_role in prefs.excluded_roles:
            role_clean = exc_role.strip().lower()
            if role_clean and re.search(rf"\b{re.escape(role_clean)}\b", title_lower):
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
                raw_loc = (job.location or "").strip()
                is_in_country = any(
                    re.search(rf"\b{re.escape(marker)}\b", loc_lower)
                    or re.search(rf"\b{re.escape(marker)}\b", url_lower)
                    for marker in PreFilterEvaluator.INDIA_LOCATION_MARKERS
                )
                if not is_in_country and raw_loc:
                    if PreFilterEvaluator.INDIA_CITY_CODES_REGEX.search(raw_loc):
                        is_in_country = True
                    elif (
                        re.search(r"(?:^|,\s*)IN(?:\s*$|\s*-|\s*\))", raw_loc)
                        and not PreFilterEvaluator.US_INDIANA_CONTEXT_REGEX.search(f"{raw_loc} {desc_lower[:400]}")
                        and not re.search(r"\b\d{5}\b", raw_loc)
                    ):
                        is_in_country = True
                if not is_in_country and (not loc_lower or "remote" in loc_lower or "anywhere" in loc_lower):
                    # Generic Remote or missing location header: accept only if description explicitly grants India / APAC / Work from anywhere remote
                    if (
                        re.search(r"\bremote\b[^.\n]{0,40}\b(?:india|apac|anywhere)\b|\b(?:india|apac|global)\s+remote\b", desc_lower)
                        or re.search(r"\bwork\s+from\s+(?:anywhere|home\s+in\s+india)\b", desc_lower)
                        or (not loc_lower and any(
                            re.search(rf"(?:location|city|office)\s*[:\-][^\n]{{0,50}}\b{re.escape(m)}\b", desc_lower)
                            for m in PreFilterEvaluator.INDIA_LOCATION_MARKERS
                        ))
                    ):
                        is_in_country = True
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

        # 6. Maximum Required Experience & Future-Batch Student-Only Check
        if re.search(
            r"\b(?:class\s+of\s+202[7-9]\s+only|202[7-9]\s+(?:batch|graduates?)\s+only|final\s+year\s+students[^.\n]{0,40}202[7-9]\s+only)\b",
            f"{job.title}\n{job.raw_description or ''}",
            re.IGNORECASE,
        ):
            return PreFilterResult(
                is_eligible=False,
                rejection_reason="Job is restricted to a future student graduation cohort (Class of 2027+ only)"
            )

        if prefs.max_experience_years is not None:
            min_yr, upper_yr = extract_experience_bounds(f"{job.title}\n{job.raw_description or ''}")
            if min_yr is not None and (
                min_yr > prefs.max_experience_years
                or (upper_yr is not None and min_yr >= prefs.max_experience_years and upper_yr >= prefs.max_experience_years + 2)
            ):
                desc_yr = f"{min_yr}-{upper_yr}" if upper_yr and upper_yr > min_yr else f"{min_yr}+"
                return PreFilterResult(
                    is_eligible=False,
                    rejection_reason=f"Job requires {desc_yr} years experience (max allowed: {prefs.max_experience_years} yrs)"
                )

        return PreFilterResult(is_eligible=True, rejection_reason=None)
