"""Read-only Telegram & FrontlinesMedia job ingestion, 24h freshness filter, Apply Now unwrapping, and cross-checking."""

from __future__ import annotations

import hashlib
import html as html_lib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable, Optional
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

import httpx
from bs4 import BeautifulSoup
from sqlalchemy.orm import Session

from career_agent.core.logging import logger
from career_agent.db.models import CandidateProfile, Company, JobPosting
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.services.matching.matching_engine import MatchingEngine
from career_agent.services.matching.pre_filter import PreFilterEvaluator, extract_experience_bounds

URL_REGEX = re.compile(r"https?://[^\s<>()\"'\]]+")
EMAIL_REGEX = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
ATS_HOST_MARKERS = (
    "greenhouse.io",
    "lever.co",
    "ashbyhq.com",
    "myworkdayjobs.com",
    "smartrecruiters.com",
    "workable.com",
    "jobvite.com",
    "icims.com",
    "talismatic.com",
    "turbohire.co",
    "peoplestrong.com",
)
AGGREGATOR_HOSTS = (
    "frontlinesmedia.in",
    "foundthejob.com",
    "careertoolkit.in",
    "bcvworld.com",
    "placementdrive.in",
    "offcampusjobsindia.com",
    "skillbloom.ashokworld.in",
)
IGNORED_HOSTS = (
    "t.me",
    "telegram.me",
    "telegram.dog",
    "whatsapp.com",
    "chat.whatsapp.com",
    "youtube.com",
    "youtu.be",
    "openinyoutu.be",
    "instagram.com",
    "facebook.com",
    "x.com",
    "twitter.com",
    "discord.gg",
    "discord.com",
    "zoom.us",
    "foundit.in",
    "geeksforgeeks.org",
    "linkedin.com",
    "frontlinesedutech.com",
)
APPLY_ANCHOR_REGEX = re.compile(
    r"\b(?:apply(?:\s+(?:now|here|online|link|today|on\s+official\s+(?:company\s+)?website|"
    r"for\s+this\s+(?:job|role|position)))?|official\s+(?:company\s+)?(?:website|site|link)|"
    r"career\s*(?:page|portal|link)|registration\s*link|job\s*link|click\s+here(?:\s+to\s+apply)?|"
    r"go\s+to\s+job|open\s+link|visit\s+link|external\s+link)\b",
    re.IGNORECASE,
)
CAREER_URL_PATH_REGEX = re.compile(r"/(?:careers?|jobs?|job|apply|openings?|positions?)(?:/|$|\?)", re.IGNORECASE)
INTERNSHIP_REGEX = re.compile(
    r"\b(?:intern|interns|internship|internships|apprentice|apprenticeship|co-?op)\b",
    re.IGNORECASE,
)
SENIOR_TITLE_REGEX = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|manager|director|architect|head|vp|iii|iv)\b",
    re.IGNORECASE,
)
NON_TECH_ROLE_REGEX = re.compile(
    r"\b(?:ar\s*caller|voice\s*process|walk-?\s*in|telecaller|bpo|customer\s*support|"
    r"recruiter|payroll|medical\s*billing|sales\s*executive|hr\s*operations|human\s*resources|"
    r"administrative|front\s*desk|driver|delivery)\b",
    re.IGNORECASE,
)


@dataclass
class TelegramIngestCandidate:
    channel: str
    message_id: int
    raw_url: str
    resolved_url: str
    title: str
    company_name: str
    location: str
    description: str
    is_ats: bool
    page_verified: bool = False
    published_at: Optional[datetime] = None
    exp_summary: str = "unspecified"
    verification_status: str = "UNVERIFIED_PAGE"  # VERIFIED | REJECTED | UNVERIFIED_PAGE
    rejection_reason: Optional[str] = None


@dataclass
class TelegramIngestSummary:
    groups_scanned: int = 0
    messages_scanned: int = 0
    skipped_older_than_window: int = 0
    urls_found: int = 0
    referral_emails_found: int = 0
    referral_outreach_results: list[dict[str, Any]] = field(default_factory=list)
    skipped_pre_open: int = 0
    rejected_after_open: int = 0
    unverified_pages: int = 0
    jobs_ingested: int = 0
    india_matches: list[dict[str, Any]] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)


def default_india_entry_preferences() -> JobPreferencesSchema:
    return JobPreferencesSchema(
        target_roles=[
            "Software Engineer",
            "Backend Engineer",
            "AI Developer",
            "AI Engineer",
            "ML Engineer",
            "Data Scientist",
            "Python Developer",
            "Full Stack Developer",
            "DevOps Engineer",
        ],
        excluded_roles=[
            "Intern",
            "Internship",
            "Apprentice",
            "Apprenticeship",
            "Senior",
            "Sr.",
            "Sr",
            "Staff",
            "Principal",
            "Lead",
            "Leader",
            "Manager",
            "Director",
            "Head",
            "Vice President",
            "VP",
            "SVP",
            "AVP",
            "Frontend Specialist",
            "Sales",
            "Recruiter",
            "Data Entry",
            "AR Caller",
            "Voice Process",
            "BPO",
            "Underwriting",
            "Claims",
            "Banker",
            "Internal Audit",
            "Salesforce",
            "FileMaker",
        ],
        excluded_keywords=[
            "PHP",
            "COBOL",
            "WordPress",
            "SystemVerilog",
            "Verilog",
            "UVM",
            "Gas Turbine",
            "Steam Turbine",
            "FileMaker",
            "Machinery Surveillance",
            "HVAC",
        ],
        required_country="India",
        max_experience_years=2,
        remote_preference="any",
        review_threshold=0.60,
    )


def extract_message_urls(text: str | None, entities: Iterable[Any] | None = None) -> list[str]:
    """Extract unique HTTP(S) URLs from message text and Telegram entities."""
    urls: list[str] = []
    seen: set[str] = set()

    def _add(raw: str | None) -> None:
        if not raw:
            return
        cleaned = raw.strip().rstrip(".,;:!?)")
        if cleaned.startswith(("http://", "https://")) and cleaned not in seen:
            seen.add(cleaned)
            urls.append(cleaned)

    if entities and text is not None:
        utf16_bytes = text.encode("utf-16-le")
        for ent in entities:
            ent_url = getattr(ent, "url", None)
            if ent_url:
                _add(ent_url)
            elif hasattr(ent, "offset") and hasattr(ent, "length"):
                start_b = max(0, int(ent.offset) * 2)
                end_b = min(len(utf16_bytes), (int(ent.offset) + int(ent.length)) * 2)
                snippet = utf16_bytes[start_b:end_b].decode("utf-16-le", errors="ignore").strip()
                if snippet.startswith(("http://", "https://")):
                    _add(snippet)

    if text:
        for match in URL_REGEX.findall(text):
            _add(match)

    return urls


def extract_message_emails(
    text: str | None,
    exclude_emails: Iterable[str] | None = None,
) -> list[str]:
    """Extract unique contact/referrer email addresses from Telegram text, excluding noreply/candidate emails."""
    if not text:
        return []
    excluded = {e.strip().lower() for e in (exclude_emails or []) if e}
    found: list[str] = []
    for match in EMAIL_REGEX.findall(text):
        addr = match.strip().rstrip(".,;:!?)").lower()
        local, _, domain = addr.partition("@")
        if (
            addr in excluded
            or local in ("noreply", "no-reply", "donotreply", "do-not-reply")
            or domain in ("example.com", "example.org", "test.com")
        ):
            continue
        if addr not in found:
            found.append(addr)
    return found


TRACKING_QUERY_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "rsid",
    "referralcode",
    "ref",
    "gh_src",
    "source",
    "src",
    "trk",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
    "spl",
}


def canonicalize_job_url(url: str) -> str:
    """Strip fragments and marketing/tracking query params so identical job URLs deduplicate across channels."""
    parsed = urlparse((url or "").strip())
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=True)
        if k.lower() not in TRACKING_QUERY_PARAMS and not k.lower().startswith("utm_")
    ]
    clean_path = parsed.path.rstrip("/") or "/"
    return urlunparse((
        parsed.scheme.lower(),
        parsed.netloc.lower(),
        clean_path,
        "",
        urlencode(kept_params, doseq=True),
        "",
    ))


def is_ignored_url(url: str) -> bool:
    """Return True for chat/social/webinar/promo links that are not direct job postings."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if any(host == dom or host.endswith(f".{dom}") for dom in IGNORED_HOSTS):
        return True
    if parsed.path.rstrip("/").lower().endswith("/premium"):
        return True
    return False


def is_ats_url(url: str) -> bool:
    """Return True when URL points to a known ATS platform."""
    lowered = url.lower()
    return any(marker in lowered for marker in ATS_HOST_MARKERS) or "gh_jid=" in lowered


def is_aggregator_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return any(host == dom or host.endswith(f".{dom}") for dom in AGGREGATOR_HOSTS)


def _parse_iso_datetime(raw: str | None) -> Optional[datetime]:
    if not raw:
        return None
    val = raw.strip()
    if val.endswith("Z"):
        val = val[:-1] + "+00:00"
    try:
        dt = datetime.fromisoformat(val)
        return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def extract_published_datetime(html: str) -> Optional[datetime]:
    """Extract publish timestamp from article/job meta tags or JSON-LD."""
    if not html:
        return None
    soup = BeautifulSoup(html, "html.parser")
    for attr_name in ("article:published_time", "og:published_time", "publish_date", "datePublished"):
        tag = soup.find("meta", attrs={"property": attr_name}) or soup.find("meta", attrs={"name": attr_name})
        if tag and tag.get("content"):
            dt = _parse_iso_datetime(str(tag["content"]))
            if dt:
                return dt

    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue
        items = payload if isinstance(payload, list) else payload.get("@graph", [payload]) if isinstance(payload, dict) else []
        for item in items:
            if isinstance(item, dict):
                for key in ("datePosted", "datePublished"):
                    dt = _parse_iso_datetime(item.get(key))
                    if dt:
                        return dt

    for time_tag in soup.find_all("time"):
        if time_tag.get("datetime"):
            dt = _parse_iso_datetime(str(time_tag["datetime"]))
            if dt:
                return dt
    return None


def is_within_max_age(
    published_at: Optional[datetime],
    max_age_hours: Optional[int],
    now_utc: Optional[datetime] = None,
) -> bool:
    """Return True if timestamp is missing (cannot prove stale) or within max_age_hours."""
    if published_at is None or max_age_hours is None:
        return True
    ref = now_utc or datetime.now(timezone.utc)
    pub = published_at if published_at.tzinfo else published_at.replace(tzinfo=timezone.utc)
    return (ref - pub) <= timedelta(hours=max_age_hours)


def exceeds_max_experience(text: str, max_exp: int = 2) -> tuple[bool, Optional[str]]:
    """Return (True, reason) when text requires > max_exp (i.e. 3+ yrs)."""
    min_yr, upper_yr = extract_experience_bounds(text)
    if min_yr is not None and (
        min_yr > max_exp
        or (upper_yr is not None and min_yr >= max_exp and upper_yr >= max_exp + 2)
    ):
        label = f"{min_yr}-{upper_yr}" if upper_yr and upper_yr > min_yr else f"{min_yr}+"
        return True, f"Requires {label} years experience (max {max_exp} yrs)"
    return False, None


def should_skip_post_before_opening(message_text: str, max_exp: int = 2) -> Optional[str]:
    """Pre-screen post text BEFORE opening HTTP links."""
    if not message_text:
        return None
    too_exp, reason = exceeds_max_experience(message_text, max_exp=max_exp)
    if too_exp:
        return f"Pre-screen skipped before opening: {reason}"

    first_lines = "\n".join(message_text.splitlines()[:6])
    if INTERNSHIP_REGEX.search(first_lines) and not re.search(
        r"\b(?:full[\s-]*time|sde|software\s*engineer|developer)\b", first_lines, re.IGNORECASE
    ):
        return "Pre-screen skipped before opening: Internship / Apprenticeship post"

    if NON_TECH_ROLE_REGEX.search(first_lines):
        return "Pre-screen skipped before opening: Non-tech / Walk-in / BPO role"

    return None


def _strip_html_text(raw_html: str) -> str:
    if not raw_html:
        return ""
    soup = BeautifulSoup(raw_html, "html.parser")
    for tag in soup(["script", "style", "noscript", "nav", "header", "footer", "svg"]):
        tag.decompose()
    text = soup.get_text(separator="\n")
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]
    return html_lib.unescape("\n".join(lines))


def _extract_json_ld_job(html: str) -> tuple[str, str, str, str]:
    if not html:
        return "", "", "", ""
    soup = BeautifulSoup(html, "html.parser")
    for script in soup.find_all("script", attrs={"type": "application/ld+json"}):
        raw = script.string or script.get_text()
        if not raw:
            continue
        try:
            payload = json.loads(raw)
        except Exception:
            continue

        items = payload if isinstance(payload, list) else payload.get("@graph", [payload]) if isinstance(payload, dict) else []
        for item in items:
            if not isinstance(item, dict):
                continue
            if "jobposting" not in str(item.get("@type", "")).lower():
                continue
            title = html_lib.unescape(str(item.get("title", "")).strip())
            org = item.get("hiringOrganization")
            company = html_lib.unescape(str(org.get("name", "")).strip()) if isinstance(org, dict) else ""
            loc_str = ""
            job_loc = item.get("jobLocation")
            if isinstance(job_loc, list) and job_loc:
                job_loc = job_loc[0]
            if isinstance(job_loc, dict):
                addr = job_loc.get("address")
                if isinstance(addr, dict):
                    parts = [addr.get("addressLocality"), addr.get("addressRegion"), addr.get("addressCountry")]
                    loc_str = ", ".join(str(p).strip() for p in parts if p)
            desc = _strip_html_text(str(item.get("description", "")))
            if title or desc:
                return title, company, loc_str, desc
    return "", "", "", ""


async def _fetch_ats_json_details(target_url: str, http_client: httpx.AsyncClient) -> tuple[str, str, str, str]:
    parsed = urlparse(target_url)
    host = (parsed.hostname or "").lower()
    parts = [p for p in parsed.path.strip("/").split("/") if p]

    try:
        if "myworkdayjobs.com" in host and "/job/" in parsed.path:
            tenant = host.split(".")[0]
            path_no_locale = re.sub(r"^/[a-z]{2}-[A-Z]{2}/", "/", parsed.path)
            cxs_url = f"{parsed.scheme}://{host}/wday/cxs/{tenant}{path_no_locale}"
            r = await http_client.get(cxs_url, headers={"Accept": "application/json"})
            if r.status_code == 200:
                info = r.json().get("jobPostingInfo", {})
                title = html_lib.unescape(str(info.get("title", "")).strip())
                loc = html_lib.unescape(str(info.get("location", "")).strip())
                desc = _strip_html_text(str(info.get("jobDescription", "")))
                return title, tenant.replace("-", " ").title(), loc, desc

        if "greenhouse.io" in host and len(parts) >= 3 and parts[1] == "jobs":
            company_slug, job_id = parts[0], parts[2]
            r = await http_client.get(f"https://boards-api.greenhouse.io/v1/boards/{company_slug}/jobs/{job_id}")
            if r.status_code == 200:
                data = r.json()
                title = html_lib.unescape(str(data.get("title", "")).strip())
                loc = html_lib.unescape(str((data.get("location") or {}).get("name", "")).strip())
                desc = _strip_html_text(str(data.get("content", "")))
                return title, company_slug.replace("-", " ").title(), loc, desc

        if "lever.co" in host and len(parts) >= 2:
            company_slug, job_id = parts[0], parts[1]
            r = await http_client.get(f"https://api.lever.co/v0/postings/{company_slug}/{job_id}")
            if r.status_code == 200:
                data = r.json()
                title = html_lib.unescape(str(data.get("text", "")).strip())
                loc = html_lib.unescape(str((data.get("categories") or {}).get("location", "")).strip())
                desc = "\n".join(
                    filter(
                        None,
                        [
                            _strip_html_text(str(data.get("descriptionPlain") or data.get("description") or "")),
                            *[
                                f"{lst.get('text', '')}: {_strip_html_text(str(lst.get('content', '')))}"
                                for lst in (data.get("lists") or [])
                            ],
                        ],
                    )
                )
                return title, company_slug.replace("-", " ").title(), loc, desc

        if "smartrecruiters.com" in host and len(parts) >= 2:
            company_slug = parts[0]
            posting_id = parts[1].split("-", 1)[0]
            r = await http_client.get(f"https://api.smartrecruiters.com/v1/companies/{company_slug}/postings/{posting_id}")
            if r.status_code == 200:
                data = r.json()
                title = html_lib.unescape(str(data.get("name", "")).strip())
                loc_obj = data.get("location") or {}
                loc = ", ".join(filter(None, [loc_obj.get("city"), loc_obj.get("country")]))
                sections = (data.get("jobAd") or {}).get("sections") or {}
                desc = "\n".join(
                    _strip_html_text(str(sec.get("text", "")))
                    for sec in sections.values()
                    if isinstance(sec, dict) and sec.get("text")
                )
                return title, company_slug.replace("-", " ").title(), loc, desc
    except Exception as exc:
        logger.debug(f"ATS JSON fetch skipped for {target_url}: {exc}")

    return "", "", "", ""


def infer_job_metadata(message_text: str, resolved_url: str, page_html: str = "") -> tuple[str, str, str]:
    """Infer (title, company_name, location) from HTML metadata or fallback text."""
    lines = [ln.strip(" -*•\t") for ln in (message_text or "").splitlines() if ln.strip()]
    title = ""
    company = ""
    location = ""

    if page_html:
        ld_title, ld_company, ld_loc, _ = _extract_json_ld_job(page_html)
        title = ld_title or title
        company = ld_company or company
        location = ld_loc or location

        if not title:
            soup = BeautifulSoup(page_html, "html.parser")
            og_title = soup.find("meta", attrs={"property": "og:title"})
            if og_title and og_title.get("content"):
                title = html_lib.unescape(str(og_title["content"]).strip())
            elif soup.title and soup.title.string:
                title = html_lib.unescape(soup.title.string.strip())

    for ln in lines[:8]:
        low = ln.lower()
        if not company and low.startswith(("company:", "organization:", "hiring:")):
            company = ln.split(":", 1)[1].strip()
        elif not title and low.startswith(("role:", "position:", "job:", "title:")):
            title = ln.split(":", 1)[1].strip()
        elif not location and low.startswith(("location:", "city:")):
            location = ln.split(":", 1)[1].strip()

    if not location:
        india_hits = [
            city
            for city in ("India", "Bengaluru", "Bangalore", "Hyderabad", "Pune", "Chennai", "Mumbai", "Gurugram", "Gurgaon", "Noida", "Delhi", "Remote")
            if re.search(rf"\b{re.escape(city)}\b", message_text or "", re.IGNORECASE)
        ]
        if india_hits:
            location = ", ".join(dict.fromkeys(india_hits[:2]))

    if not company:
        host = (urlparse(resolved_url).hostname or "").lower()
        parts = urlparse(resolved_url).path.strip("/").split("/")
        if any(m in host for m in ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com")) and parts and parts[0]:
            company = parts[0].replace("-", " ").title()
        elif host:
            core = host.removeprefix("www.").removeprefix("jobs.").removeprefix("careers.").split(".")[0]
            company = core.replace("-", " ").title()

    if not title:
        title = lines[0][:120] if lines else f"Job at {company or 'Unknown'}"
    if not company:
        company = "Unknown Company"

    return title[:500], company[:250], location[:250]


def verify_opened_job_page(
    candidate: TelegramIngestCandidate,
    max_exp: int = 2,
    max_age_hours: Optional[int] = 24,
    now_utc: Optional[datetime] = None,
    enforce_age_on_career_page: bool = False,
) -> TelegramIngestCandidate:
    """
    Strictly cross-check role, experience (0-2 yrs), and India location on the opened job page.
    Only enforces max_age_hours on aggregator/blog posts (when enforce_age_on_career_page=True),
    NOT on company career pages or ATS portals whose requisitions remain open for days/weeks.
    """
    if enforce_age_on_career_page and is_aggregator_host(candidate.resolved_url):
        if not is_within_max_age(candidate.published_at, max_age_hours, now_utc=now_utc):
            candidate.verification_status = "REJECTED"
            candidate.rejection_reason = f"Posting older than {max_age_hours}h ({candidate.published_at.isoformat()})"
            return candidate

    if INTERNSHIP_REGEX.search(candidate.title) or INTERNSHIP_REGEX.search(candidate.resolved_url):
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = f"Opened page is an Internship/Apprenticeship ('{candidate.title}')"
        return candidate

    if SENIOR_TITLE_REGEX.search(candidate.title):
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = f"Opened page title indicates senior/lead level ('{candidate.title}')"
        return candidate

    if NON_TECH_ROLE_REGEX.search(candidate.title):
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = f"Opened page is non-tech / walk-in role ('{candidate.title}')"
        return candidate

    if not candidate.page_verified:
        candidate.verification_status = "UNVERIFIED_PAGE"
        candidate.rejection_reason = "Could not extract full job description from opened URL for experience cross-check"
        return candidate

    if INTERNSHIP_REGEX.search(candidate.description[:600]):
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = "Opened job description specifies an Internship/Apprenticeship"
        return candidate

    page_text = f"{candidate.title}\n{candidate.description}"
    too_exp, reason = exceeds_max_experience(page_text, max_exp=max_exp)
    min_yr, upper_yr = extract_experience_bounds(page_text)
    if min_yr is not None:
        candidate.exp_summary = f"{min_yr}-{upper_yr} yrs" if upper_yr and upper_yr > min_yr else f"{min_yr}+ yrs"
    else:
        candidate.exp_summary = "0-2 yrs / unspecified"

    if too_exp:
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = f"Opened page cross-check failed: {reason}"
        return candidate

    tmp_job = JobPosting(
        title=candidate.title,
        job_url=candidate.resolved_url,
        apply_url=candidate.resolved_url,
        location=candidate.location or None,
        is_remote="remote" in (candidate.location or "").lower(),
        raw_description=candidate.description,
        canonical_hash="tmp",
    )
    pre_res = PreFilterEvaluator.evaluate(tmp_job, default_india_entry_preferences())
    if not pre_res.is_eligible:
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = pre_res.rejection_reason
        return candidate

    candidate.verification_status = "VERIFIED"
    candidate.rejection_reason = None
    return candidate


def extract_outbound_apply_links(base_url: str, html: str) -> list[str]:
    """
    Extract external ATS URLs AND explicit 'Apply Now / Apply Here / Apply Online' buttons
    from aggregator pages (e.g. frontlinesmedia.in, foundthejob.com).
    """
    if not html:
        return []
    base_host = (urlparse(base_url).hostname or "").lower().removeprefix("www.")
    soup = BeautifulSoup(html, "html.parser")
    found: list[str] = []

    for a in soup.find_all("a", href=True):
        href = str(a["href"]).strip()
        if not href.startswith(("http://", "https://")) or is_ignored_url(href):
            continue
        link_host = (urlparse(href).hostname or "").lower().removeprefix("www.")
        if link_host == base_host:
            continue

        anchor_text = a.get_text(" ", strip=True)
        looks_like_career_url = link_host.startswith(("careers.", "jobs.", "talent.")) or bool(
            CAREER_URL_PATH_REGEX.search(urlparse(href).path or "")
        )
        if is_ats_url(href) or APPLY_ANCHOR_REGEX.search(anchor_text) or (is_aggregator_host(base_url) and looks_like_career_url):
            if href not in found:
                found.append(href)
    return found


async def fetch_recent_frontlines_urls(
    http_client: httpx.AsyncClient,
    base_url: str = "https://frontlinesmedia.in/",
    max_posts: int = 12,
) -> list[str]:
    """Fetch recent job article URLs from frontlinesmedia.in homepage."""
    try:
        resp = await http_client.get(base_url, follow_redirects=True)
        if resp.status_code >= 400:
            return []
    except Exception as exc:
        logger.warning(f"Failed fetching {base_url}: {exc}")
        return []

    soup = BeautifulSoup(resp.text, "html.parser")
    skip_prefixes = ("/category/", "/tag/", "/author/", "/page/", "/wp-", "/career-guides")
    found: list[str] = []
    for a in soup.find_all("a", href=True):
        abs_url = urljoin(base_url, str(a["href"]).strip()).split("#", 1)[0]
        parsed = urlparse(abs_url)
        if "frontlinesmedia.in" not in (parsed.hostname or "").lower():
            continue
        path = parsed.path or "/"
        if path == "/" or any(path.lower().startswith(p) for p in skip_prefixes):
            continue
        if "-" in path.rstrip("/").rsplit("/", 1)[-1] and abs_url not in found:
            found.append(abs_url)
            if len(found) >= max_posts:
                break
    return found


async def resolve_candidate_links(
    raw_url: str,
    message_text: str,
    channel_name: str,
    message_id: int,
    http_client: httpx.AsyncClient,
    max_exp: int = 2,
    max_age_hours: Optional[int] = 24,
    now_utc: Optional[datetime] = None,
) -> list[TelegramIngestCandidate]:
    """Open URL, check freshness, unwrap FLM/aggregator Apply Now links, extract opened page JD, and verify."""
    try:
        resp = await http_client.get(raw_url, follow_redirects=True)
    except Exception as exc:
        logger.warning(f"Failed resolving URL {raw_url}: {exc}")
        return []

    final_url = str(resp.url)
    if is_ignored_url(final_url) or resp.status_code >= 400 or final_url.rstrip("/").endswith("/error"):
        return []

    html = resp.text if "text/html" in resp.headers.get("content-type", "").lower() else ""
    wrapper_published_at = extract_published_datetime(html)

    # Apply the 24h freshness filter ONLY to aggregator/blog wrapper posts (e.g. frontlinesmedia.in, foundthejob.com),
    # never to direct company career sites or ATS portals.
    if is_aggregator_host(final_url) and wrapper_published_at and not is_within_max_age(wrapper_published_at, max_age_hours, now_utc=now_utc):
        title_hint, comp_hint, loc_hint = infer_job_metadata(message_text, final_url, html)
        return [
            TelegramIngestCandidate(
                channel=channel_name,
                message_id=message_id,
                raw_url=raw_url,
                resolved_url=final_url,
                title=title_hint,
                company_name=comp_hint,
                location=loc_hint,
                description="",
                is_ats=is_ats_url(final_url),
                page_verified=False,
                published_at=wrapper_published_at,
                verification_status="REJECTED",
                rejection_reason=f"Aggregator post older than {max_age_hours}h ({wrapper_published_at.isoformat()})",
            )
        ]

    targets = [final_url]
    if not is_ats_url(final_url) and html:
        embedded = extract_outbound_apply_links(final_url, html)
        if embedded:
            targets = embedded[:6]

    results: list[TelegramIngestCandidate] = []
    for target in targets:
        target_html = html if target == final_url else ""
        resolved_target = target
        if target != final_url:
            try:
                t_resp = await http_client.get(target, follow_redirects=True)
                resolved_target = str(t_resp.url)
                if is_ignored_url(resolved_target) or t_resp.status_code >= 400:
                    continue
                if "text/html" in t_resp.headers.get("content-type", "").lower():
                    target_html = t_resp.text
            except Exception:
                target_html = ""

        api_title, api_company, api_loc, api_desc = await _fetch_ats_json_details(resolved_target, http_client)
        ld_title, ld_company, ld_loc, ld_desc = _extract_json_ld_job(target_html)

        title, company, location = infer_job_metadata("", resolved_target, target_html)
        title = api_title or ld_title or title
        company = api_company or ld_company or company
        location = api_loc or ld_loc or location or infer_job_metadata(message_text, resolved_target, "")[2]

        if title.strip().lower() in ("error", "404", "page not found", "not found"):
            continue

        stripped_body = _strip_html_text(target_html)
        page_desc = api_desc or ld_desc or (stripped_body if len(stripped_body) >= 150 else "")
        page_verified = len(page_desc.strip()) >= 120
        pub_dt = extract_published_datetime(target_html) or wrapper_published_at

        cand = TelegramIngestCandidate(
            channel=channel_name,
            message_id=message_id,
            raw_url=raw_url,
            resolved_url=resolved_target,
            title=title[:500],
            company_name=company[:250],
            location=location[:250],
            description=page_desc[:12000],
            is_ats=is_ats_url(resolved_target),
            page_verified=page_verified,
            published_at=pub_dt,
        )
        verify_opened_job_page(cand, max_exp=max_exp, max_age_hours=max_age_hours, now_utc=now_utc, enforce_age_on_career_page=False)
        results.append(cand)
    return results


async def _maybe_click_js_apply_button(context: Any, page: Any, current_url: str, rendered_html: str) -> tuple[Any, str, str]:
    """
    On JS aggregator pages (e.g. SkillBloom) with no outbound <a href> apply link,
    click the visible 'Apply on Official Company Website' / 'Apply Now' button to reach the real career URL.
    """
    if is_ats_url(current_url):
        return page, current_url, rendered_html
    if extract_outbound_apply_links(current_url, rendered_html):
        return page, current_url, rendered_html

    base_host = (urlparse(current_url).hostname or "").lower().removeprefix("www.")
    try:
        buttons = page.locator("button, [role='button'], a.primary-btn, a[class*='apply']")
        count = min(await buttons.count(), 12)
        for i in range(count):
            btn = buttons.nth(i)
            try:
                if not await btn.is_visible():
                    continue
                btn_text = (await btn.inner_text() or "").strip()
            except Exception:
                continue
            if not APPLY_ANCHOR_REGEX.search(btn_text):
                continue

            target_page = page
            try:
                async with context.expect_page(timeout=4000) as popup_info:
                    await btn.click(timeout=3000)
                target_page = await popup_info.value
                await target_page.wait_for_load_state("domcontentloaded", timeout=15000)
            except Exception:
                # May have navigated in the same tab rather than opening a popup
                try:
                    await page.wait_for_load_state("networkidle", timeout=4000)
                except Exception:
                    await page.wait_for_timeout(1500)
                target_page = page

            new_url = target_page.url
            new_host = (urlparse(new_url).hostname or "").lower().removeprefix("www.")
            if new_url.startswith(("http://", "https://")) and new_host != base_host and not is_ignored_url(new_url):
                return target_page, new_url, await target_page.content()
            break
    except Exception as exc:
        logger.debug(f"JS apply button inspection skipped on {current_url}: {exc}")

    return page, current_url, rendered_html


async def fetch_rendered_page_with_playwright(url: str, browser_manager: Any) -> tuple[str, str, str]:
    """
    Render a JS-only page in headless Playwright via BrowserManager.
    Unwraps JS apply buttons on aggregators (like SkillBloom) when needed.
    Stops immediately without bypassing if a CAPTCHA / Cloudflare human challenge is shown.
    """
    context = await browser_manager.new_context()
    page = await context.new_page()
    try:
        await page.goto(url, wait_until="domcontentloaded", timeout=20000)
        try:
            await page.wait_for_load_state("networkidle", timeout=5000)
        except Exception:
            await page.wait_for_timeout(1500)

        final_url = page.url
        rendered_html = await page.content()
        target_page, final_url, rendered_html = await _maybe_click_js_apply_button(
            context, page, final_url, rendered_html
        )
        visible_text = await target_page.evaluate("() => (document.body ? document.body.innerText : '')")
        lower_check = f"{rendered_html[:4000]} {visible_text[:2000]}".lower()
        if any(
            gate in lower_check
            for gate in ("verify you are human", "confirm you're a human", "just a moment...", "cf-turnstile", "hcaptcha")
        ):
            logger.info(f"Playwright fallback halted at anti-bot gate on {final_url}")
            return final_url, "", ""
        return final_url, rendered_html, html_lib.unescape(visible_text or "").strip()
    except Exception as exc:
        logger.warning(f"Playwright fallback failed for {url}: {exc}")
        return url, "", ""
    finally:
        await context.close()


async def resolve_unverified_with_browser(
    candidate: TelegramIngestCandidate,
    message_text: str,
    http_client: httpx.AsyncClient,
    render_fn: Callable[[str], Awaitable[tuple[str, str, str]]],
    max_exp: int = 2,
    max_age_hours: Optional[int] = 24,
    now_utc: Optional[datetime] = None,
) -> list[TelegramIngestCandidate]:
    """
    Second-pass fallback for UNVERIFIED_PAGE links using rendered DOM text & HTML.
    """
    final_url, rendered_html, visible_text = await render_fn(candidate.resolved_url)
    if not rendered_html and not visible_text:
        return [candidate]

    pub_dt = extract_published_datetime(rendered_html) or candidate.published_at
    if is_aggregator_host(final_url) and pub_dt and not is_within_max_age(pub_dt, max_age_hours, now_utc=now_utc):
        candidate.published_at = pub_dt
        candidate.verification_status = "REJECTED"
        candidate.rejection_reason = f"Aggregator post older than {max_age_hours}h ({pub_dt.isoformat()})"
        return [candidate]

    # If JS rendering exposed outbound Apply Now / ATS links on an aggregator, inspect them
    if not is_ats_url(final_url) and rendered_html:
        embedded = extract_outbound_apply_links(final_url, rendered_html)
        if embedded:
            unwrapped: list[TelegramIngestCandidate] = []
            for target in embedded[:4]:
                t_html = ""
                resolved_target = target
                try:
                    resp = await http_client.get(target, follow_redirects=True)
                    resolved_target = str(resp.url)
                    if resp.status_code < 400 and "text/html" in resp.headers.get("content-type", "").lower():
                        t_html = resp.text
                except Exception:
                    pass
                api_title, api_comp, api_loc, api_desc = await _fetch_ats_json_details(resolved_target, http_client)
                ld_title, ld_comp, ld_loc, ld_desc = _extract_json_ld_job(t_html)
                t_title, t_comp, t_loc = infer_job_metadata(message_text, resolved_target, t_html)
                t_desc = api_desc or ld_desc or _strip_html_text(t_html)
                if len(t_desc.strip()) < 120:
                    _, sub_html, sub_text = await render_fn(resolved_target)
                    if sub_text:
                        s_title, s_comp, s_loc = infer_job_metadata(message_text, resolved_target, sub_html)
                        t_title = api_title or ld_title or s_title or t_title
                        t_comp = api_comp or ld_comp or s_comp or t_comp
                        t_loc = api_loc or ld_loc or s_loc or t_loc
                        t_desc = sub_text
                c = TelegramIngestCandidate(
                    channel=candidate.channel,
                    message_id=candidate.message_id,
                    raw_url=candidate.raw_url,
                    resolved_url=resolved_target,
                    title=(api_title or ld_title or t_title)[:500],
                    company_name=(api_comp or ld_comp or t_comp)[:250],
                    location=(api_loc or ld_loc or t_loc)[:250],
                    description=t_desc[:12000],
                    is_ats=is_ats_url(resolved_target),
                    page_verified=len(t_desc.strip()) >= 120,
                    published_at=extract_published_datetime(t_html) or pub_dt,
                )
                verify_opened_job_page(c, max_exp=max_exp, max_age_hours=max_age_hours, now_utc=now_utc, enforce_age_on_career_page=False)
                unwrapped.append(c)
            if unwrapped:
                return unwrapped

    ld_title, ld_comp, ld_loc, ld_desc = _extract_json_ld_job(rendered_html)
    meta_title, meta_comp, meta_loc = infer_job_metadata(message_text, final_url, rendered_html)
    desc = ld_desc or visible_text or _strip_html_text(rendered_html)
    updated = TelegramIngestCandidate(
        channel=candidate.channel,
        message_id=candidate.message_id,
        raw_url=candidate.raw_url,
        resolved_url=final_url,
        title=(ld_title or meta_title)[:500],
        company_name=(ld_comp or meta_comp)[:250],
        location=(ld_loc or meta_loc)[:250],
        description=desc[:12000],
        is_ats=is_ats_url(final_url),
        page_verified=len(desc.strip()) >= 120,
        published_at=pub_dt,
    )
    verify_opened_job_page(updated, max_exp=max_exp, max_age_hours=max_age_hours, now_utc=now_utc, enforce_age_on_career_page=False)
    return [updated]


def load_telegram_state(state_path: Path) -> dict[str, int]:
    if not state_path.exists():
        return {}
    try:
        data = json.loads(state_path.read_text(encoding="utf-8"))
        return {str(k): int(v) for k, v in data.items()}
    except Exception:
        return {}


def save_telegram_state(state_path: Path, state: dict[str, int]) -> None:
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2), encoding="utf-8")


def persist_and_evaluate_candidate(
    db: Session,
    candidate_item: TelegramIngestCandidate,
    candidate_profile_id: str,
    preferences: Optional[JobPreferencesSchema] = None,
) -> Optional[dict[str, Any]]:
    """Insert or look up verified JobPosting + Company and score against CandidateProfile."""
    if candidate_item.verification_status != "VERIFIED":
        return None

    parsed = urlparse(candidate_item.resolved_url)
    domain = (parsed.hostname or "unknown.local").lower().removeprefix("www.")
    if any(m in domain for m in ("greenhouse.io", "lever.co", "ashbyhq.com", "smartrecruiters.com", "myworkdayjobs.com")):
        slug = re.sub(r"[^a-z0-9]+", "", candidate_item.company_name.lower())
        company_domain = f"{slug}.example.local" if slug else domain
    else:
        company_domain = domain

    company = db.query(Company).filter(Company.domain == company_domain).first()
    if not company:
        company = Company(
            name=candidate_item.company_name,
            domain=company_domain,
            website_url=f"{parsed.scheme}://{parsed.netloc}",
            career_page_url=candidate_item.resolved_url,
        )
        db.add(company)
        db.flush()

    canonical_url = canonicalize_job_url(candidate_item.resolved_url)
    canonical_hash = hashlib.sha256(canonical_url.encode("utf-8")).hexdigest()
    job = db.query(JobPosting).filter(JobPosting.canonical_hash == canonical_hash).first()
    if not job:
        job = JobPosting(
            company_id=company.id,
            title=candidate_item.title,
            normalized_title=re.sub(r"\s+", " ", candidate_item.title.lower()).strip(),
            job_url=canonical_url,
            apply_url=canonical_url,
            location=candidate_item.location or None,
            is_remote="remote" in (candidate_item.location or "").lower(),
            raw_description=candidate_item.description,
            canonical_hash=canonical_hash,
            status="OPEN",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
    elif candidate_item.description and (not job.raw_description or len(job.raw_description) < len(candidate_item.description)):
        job.raw_description = candidate_item.description
        job.title = candidate_item.title
        job.location = candidate_item.location or job.location
        db.commit()

    prefs = preferences or default_india_entry_preferences()
    eval_res = MatchingEngine.evaluate_and_persist(db, job.id, candidate_profile_id, prefs)
    if eval_res.hard_filter_pass and eval_res.match_score >= prefs.review_threshold:
        return {
            "job_id": job.id,
            "company": company.name,
            "title": job.title,
            "location": job.location or "",
            "apply_url": job.apply_url,
            "score": eval_res.match_score,
            "exp_summary": candidate_item.exp_summary,
            "is_ats": candidate_item.is_ats,
            "channel": candidate_item.channel,
        }
    return None


def get_active_candidate_id(db: Session) -> str:
    cand = db.query(CandidateProfile).filter(CandidateProfile.is_active == True).first()  # noqa: E712
    if not cand:
        cand = db.query(CandidateProfile).first()
    if not cand:
        raise RuntimeError("No CandidateProfile found in database.")
    return cand.id
