"""LinkedIn Connections importer, 3,092-company catalog resolver, referral outreach tracker, and 2-day apply fallback."""

from __future__ import annotations

import csv
import json
import os
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import urlparse

import httpx
from sqlalchemy.orm import Session

from career_agent.core.logging import logger
from career_agent.db.models import Company
from career_agent.services.xlsx_io import read_xlsx_sheets, sanitize_excel_value, write_xlsx_atomic

DEFAULT_CONNECTIONS_XLSX = Path(r"C:\Users\pavan\Downloads\Pavan_job\output\linkedin_connections_enriched.xlsx")
DEFAULT_HYD_CSV = Path("storage/hyderabad_it_companies.csv")
DEFAULT_LIVE_CSV = Path("LIVE_DISCOVERY_COMPANIES.csv")
DEFAULT_CAMPAIGNS_PATH = Path("storage/credentials/referral_campaigns.json")
DEFAULT_REFERRAL_XLSX = Path("referral_tracker.xlsx")

TENURE_GARBAGE_REGEX = re.compile(r"^\d+\s*(?:yrs?|years?|mos?|months?)\b", re.IGNORECASE)
CORP_SUFFIX_REGEX = re.compile(
    r"\b(?:pvt\.?\s*ltd\.?|private\s+limited|limited|ltd\.?|inc\.?|llc|llp|corp\.?|corporation|india)\b",
    re.IGNORECASE,
)
CLOSED_JOB_PHRASES = (
    "no longer accepting applications",
    "this job is no longer available",
    "job has been closed",
    "position has been filled",
    "job has expired",
    "posting not found",
    "requisition has closed",
)

# Verified official career portal URLs (prevents noisy CSV heuristics on known brands)
VERIFIED_CAREER_URLS: dict[str, tuple[str, str]] = {
    "accenture": ("https://accenture.wd103.myworkdayjobs.com/AccentureCareers", "https://www.accenture.com"),
    "adpulse digital": ("https://www.adpulsedigital.in", "https://www.adpulsedigital.in"),
    "american express": ("https://www.americanexpress.com/en-us/careers/", "https://www.americanexpress.com"),
    "barclays": ("https://search.jobs.barclays/search-jobs/India", "https://www.barclays.co.uk"),
    "birlasoft": ("https://www.birlasoft.com/careers", "https://www.birlasoft.com"),
    "bytexl": ("https://bytexl.ai/contact-us", "https://bytexl.ai"),
    "claysys technologies": ("https://www.claysys.com/careers/", "https://www.claysys.com"),
    "datavalley": ("https://jobs.datavalley.ai/", "https://datavalley.ai"),
    "embedur systems": ("https://www.embedur.ai/careers/", "https://www.embedur.ai"),
    "epam systems": ("https://welcome.epam.in/", "https://www.epam.com"),
    "ethara ai": ("https://www.ethara.ai/careers", "https://www.ethara.ai"),
    "everpure": ("https://boards.greenhouse.io/everpure", "https://www.everpuredata.com"),
    "ey": ("https://www.ey.com/en_in/careers", "https://www.ey.com"),
    "garudalytics": ("https://garudalytics.com/careers", "https://garudalytics.com"),
    "genpact": ("https://genpact.wd108.myworkdayjobs.com/External_Careers", "https://www.genpact.com"),
    "hcltech": ("https://careers.hcltech.com/", "https://www.hcltech.com"),
    "infosys": ("https://career.infosys.com/", "https://www.infosys.com"),
    "koenig solutions": ("https://www.koenig-solutions.com/careers", "https://www.koenig-solutions.com"),
    "lloyds technology centre": ("https://lbg.wd3.myworkdayjobs.com/Lloyds_Technology_Centre", "https://www.lloydstechnologycentre.com"),
    "miracle software systems": ("https://www.miraclesoft.com/careers", "https://www.miraclesoft.com"),
    "mivi": ("https://www.mivi.in/pages/careers", "https://www.mivi.in"),
    "nexthub technologies": ("https://www.nexthubtech.com", "https://www.nexthubtech.com"),
    "nokia": ("https://www.nokia.com/about-us/careers/", "https://www.nokia.com"),
    "pilog group": ("https://www.piloggroup.com/", "https://www.piloggroup.com"),
    "pwc": ("https://www.pwc.in/careers.html", "https://www.pwc.in"),
    "qualcomm": ("https://careers.qualcomm.com/careers", "https://www.qualcomm.com"),
    "qualityai": ("https://www.qualityai.com", "https://www.qualityai.com"),
    "rm": ("https://www.rm.com/about-us/careers", "https://www.rm.com"),
    "s p global": ("https://spgi.wd5.myworkdayjobs.com/SPGI_Careers", "https://www.spglobal.com"),
    "santander banking": ("https://santander.wd3.myworkdayjobs.com/SantanderCareers", "https://www.santander.com"),
    "santander private banking": ("https://santander.wd3.myworkdayjobs.com/SantanderCareers", "https://www.santander.com"),
    "synov it services": ("https://synov.in", "https://synov.in"),
    "tech mahindra": ("https://careers.techmahindra.com/", "https://www.techmahindra.com"),
    "track3d": ("https://track3d.ai/careers/", "https://track3d.ai"),
    "tredence": ("https://jobs.smartrecruiters.com/TredenceAnalytic", "https://www.tredence.com"),
    "truist": ("https://truist.wd1.myworkdayjobs.com/Careers", "https://www.truist.com"),
    "veeva systems": ("https://careers.veeva.com/", "https://www.veeva.com"),
    "wd": ("https://jobs.smartrecruiters.com/WesternDigital", "https://www.westerndigital.com"),
    "zeominds it solutions": ("https://zeominds.com/", "https://zeominds.com"),
}


@dataclass
class EligibleConnection:
    full_name: str
    company_raw: str
    company_key: str
    role: str
    category: str
    total_exp_years: float
    location: str
    email: str
    phone: str
    profile_url: str
    linkedin_outreach_status: str = ""
    linkedin_replied: bool = False


@dataclass
class CompanyConnectionGroup:
    company_key: str
    display_name: str
    career_url: str = ""
    website_url: str = ""
    catalog_source: str = ""
    connections: list[EligibleConnection] = field(default_factory=list)

    @property
    def email_contacts(self) -> list[EligibleConnection]:
        return [c for c in self.connections if c.email and "@" in c.email]


def normalize_company_name(raw_name: str) -> str:
    """Normalize LinkedIn / CSV company names (strip city tags, corporate suffixes, and punctuation)."""
    if not raw_name:
        return ""
    cleaned = raw_name.split(",", 1)[0].strip()
    cleaned = CORP_SUFFIX_REGEX.sub("", cleaned)
    cleaned = re.sub(r"[^a-z0-9\s]+", " ", cleaned.lower())
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_experience_years(raw: str | None) -> Optional[float]:
    if not raw:
        return None
    m = re.search(r"(\d+(?:\.\d+)?)", str(raw))
    return float(m.group(1)) if m else None


def is_valid_referrer_company(raw_name: str, excluded_companies: tuple[str, ...] = ("cognizant",)) -> bool:
    low = (raw_name or "").strip().lower()
    if not low or low in ("n/a", "na", "none", "-", "self-employed", "freelance"):
        return False
    if TENURE_GARBAGE_REGEX.match(low):
        return False
    if any(exc in low for exc in excluded_companies):
        return False
    return bool(normalize_company_name(raw_name))


def load_eligible_connections_by_company(
    xlsx_path: Path = DEFAULT_CONNECTIONS_XLSX,
    min_exp_years: float = 2.0,
    excluded_companies: tuple[str, ...] = ("cognizant",),
) -> dict[str, CompanyConnectionGroup]:
    """Read LinkedIn connections read-only, filter >= min_exp_years (skip Cognizant), and group by company."""
    sheets = read_xlsx_sheets(xlsx_path)
    conn_rows = sheets.get("Connections") or next(iter(sheets.values()), [])

    groups: dict[str, CompanyConnectionGroup] = {}
    for row in conn_rows:
        raw_comp = (row.get("Current Company") or "").strip()
        if not is_valid_referrer_company(raw_comp, excluded_companies=excluded_companies):
            continue

        exp = parse_experience_years(row.get("Total Experience (Years)"))
        if exp is None or exp < min_exp_years:
            continue

        comp_key = normalize_company_name(raw_comp)
        if not comp_key:
            continue

        outreach_status = (row.get("Outreach Status") or "").strip()
        li_replied = any(tok in outreach_status.lower() for tok in ("replied", "referred", "yes"))

        conn = EligibleConnection(
            full_name=(row.get("Full Name") or "").strip(),
            company_raw=raw_comp,
            company_key=comp_key,
            role=(row.get("Current Designation") or row.get("Headline") or "").strip(),
            category=(row.get("Role Category") or "").strip(),
            total_exp_years=exp,
            location=(row.get("Location") or "").strip(),
            email=(row.get("Email") or "").strip().lower(),
            phone=(row.get("Phone") or "").strip(),
            profile_url=(row.get("Profile URL") or "").strip(),
            linkedin_outreach_status=outreach_status,
            linkedin_replied=li_replied,
        )

        if comp_key not in groups:
            groups[comp_key] = CompanyConnectionGroup(
                company_key=comp_key,
                display_name=raw_comp.split(",", 1)[0].strip(),
            )
        groups[comp_key].connections.append(conn)

    return groups


class CompanyCatalogResolver:
    """Resolves LinkedIn company names against career_agent.db, LIVE_DISCOVERY_COMPANIES.csv, and 3,092-row storage CSV."""

    def __init__(
        self,
        db: Optional[Session] = None,
        hyd_csv_path: Path = DEFAULT_HYD_CSV,
        live_csv_path: Path = DEFAULT_LIVE_CSV,
    ):
        self.catalog: dict[str, dict[str, str]] = {}
        self._load_sources(db, hyd_csv_path, live_csv_path)

    def _register(self, name: str, career_url: str, website_url: str, source: str) -> None:
        key = normalize_company_name(name)
        if not key or not (career_url or website_url):
            return
        existing = self.catalog.get(key)
        # Prefer DB or LIVE_DISCOVERY career URLs over generic website URLs
        if existing and existing.get("career_url") and not career_url:
            return
        self.catalog[key] = {
            "name": name.strip(),
            "career_url": career_url.strip(),
            "website_url": website_url.strip(),
            "source": source,
        }

    def _load_sources(self, db: Optional[Session], hyd_csv_path: Path, live_csv_path: Path) -> None:
        if hyd_csv_path.exists():
            with open(hyd_csv_path, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    name = (row.get("Company Name") or "").strip()
                    web = (row.get("Website") or "").strip()
                    if not web:
                        dom = (row.get("Domain") or "").strip()
                        if dom and "." in dom:
                            web = dom
                    if web and not web.startswith(("http://", "https://")):
                        web = f"https://{web}"
                    career_url = web if ("career" in web.lower() or "jobs" in web.lower()) else ""
                    self._register(name, career_url, web, "hyderabad_it_companies.csv")

        if live_csv_path.exists():
            with open(live_csv_path, encoding="utf-8-sig") as f:
                for row in csv.DictReader(f):
                    name = (row.get("Company Name") or "").strip()
                    c_url = (row.get("Final Discovery URL") or row.get("Careers URL") or "").strip()
                    dom = (row.get("Domain") or "").strip()
                    web = f"https://{dom}" if dom and "." in dom else ""
                    self._register(name, c_url, web, "LIVE_DISCOVERY_COMPANIES.csv")

        if db is not None:
            for c in db.query(Company).all():
                self._register(c.name, c.career_page_url or "", c.website_url or "", "career_agent.db")

        for k, (career_u, web_u) in VERIFIED_CAREER_URLS.items():
            self.catalog[k] = {
                "name": k,
                "career_url": career_u,
                "website_url": web_u,
                "source": "verified_official_career",
            }

    def resolve(self, group: CompanyConnectionGroup) -> CompanyConnectionGroup:
        entry = self.catalog.get(group.company_key)
        if not entry:
            # Conservative token containment fallback (e.g. "pwc" vs "pwc india", "ey" excluded from short-token ambiguity)
            if len(group.company_key) >= 4:
                for k, v in self.catalog.items():
                    if k.startswith(group.company_key + " ") or group.company_key.startswith(k + " "):
                        entry = v
                        break
        if entry:
            group.career_url = entry.get("career_url") or entry.get("website_url") or ""
            group.website_url = entry.get("website_url") or ""
            group.catalog_source = entry.get("source") or ""
        return group

    def ensure_company_in_db(self, db: Session, group: CompanyConnectionGroup) -> Optional[Company]:
        target_url = group.career_url or group.website_url
        if not target_url:
            return None
        parsed = urlparse(target_url)
        host = (parsed.hostname or "").lower().removeprefix("www.")
        if not host:
            return None

        # Match existing Company by normalized display name first so shared ATS hosts
        # (boards.greenhouse.io, jobs.lever.co, jobs.smartrecruiters.com) don't collide.
        by_name = (
            db.query(Company)
            .filter(Company.name == group.display_name)
            .first()
        )
        if by_name:
            if target_url and by_name.career_page_url != target_url:
                by_name.career_page_url = target_url
                db.commit()
            return by_name

        # Prefer website hostname for shared ATS boards to keep Company.domain unique per company
        shared_ats_hosts = ("boards.greenhouse.io", "jobs.lever.co", "jobs.ashbyhq.com", "jobs.smartrecruiters.com", "apply.workable.com")
        domain = host
        if host in shared_ats_hosts:
            if group.website_url:
                web_host = (urlparse(group.website_url).hostname or "").lower().removeprefix("www.")
                if web_host:
                    domain = web_host
            if domain in shared_ats_hosts:
                slug = next((p for p in parsed.path.split("/") if p.strip()), normalize_company_name(group.display_name).replace(" ", "-"))
                domain = f"{slug}.{host}"

        existing = db.query(Company).filter(Company.domain == domain).first()
        if existing:
            if normalize_company_name(existing.name) != group.company_key:
                # Two distinct entities share a host: suffix domain with company key slug
                domain = f"{group.company_key.replace(' ', '-')}.{domain}"
                existing = db.query(Company).filter(Company.domain == domain).first()
            if existing:
                if target_url and existing.career_page_url != target_url:
                    existing.career_page_url = target_url
                    db.commit()
                return existing

        comp = Company(
            name=group.display_name,
            domain=domain,
            website_url=group.website_url or f"{parsed.scheme}://{parsed.netloc}",
            career_page_url=target_url,
        )
        db.add(comp)
        db.commit()
        db.refresh(comp)
        return comp


def load_campaigns(path: Path = DEFAULT_CAMPAIGNS_PATH) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_campaigns(campaigns: dict[str, dict[str, Any]], path: Path = DEFAULT_CAMPAIGNS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(campaigns, indent=2), encoding="utf-8")


async def verify_job_still_open(job_url: str, http_client: httpx.AsyncClient) -> tuple[bool, str]:
    """Check whether a job posting URL is still live and accepting applications before Day-2 direct apply."""
    if not job_url:
        return False, "Missing URL"
    try:
        resp = await http_client.get(job_url, follow_redirects=True)
    except Exception as exc:
        return False, f"Network error: {exc}"

    if resp.status_code in (404, 410):
        return False, f"HTTP {resp.status_code} (Closed/Not Found)"
    if resp.status_code >= 500:
        return False, f"HTTP {resp.status_code}"

    low = (resp.text or "").lower()
    for phrase in CLOSED_JOB_PHRASES:
        if phrase in low:
            return False, f"Closed message found: '{phrase}'"
    return True, "Open"


def is_past_wait_window(sent_at_iso: str | None, wait_hours: int = 48, now_utc: Optional[datetime] = None) -> bool:
    if not sent_at_iso:
        return False
    try:
        raw = sent_at_iso.strip()
        if raw.endswith("Z"):
            raw = raw[:-1] + "+00:00"
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        ref = now_utc or datetime.now(timezone.utc)
        return (ref - dt) >= timedelta(hours=wait_hours)
    except ValueError:
        return False


def _read_existing_linkedin_agent_columns(xlsx_path: Path) -> dict[str, dict[str, str]]:
    """Preserve LinkedIn-agent-owned columns from an existing referral_tracker.xlsx before rewriting."""
    preserved: dict[str, dict[str, str]] = {}
    if not xlsx_path.exists():
        return preserved
    try:
        sheets = read_xlsx_sheets(xlsx_path)
    except Exception:
        return preserved

    for row in sheets.get("Referrals_By_Company", []):
        key = f"{normalize_company_name(row.get('Company', ''))}::{(row.get('Job URL') or '').strip()}"
        preserved[key] = {
            "LinkedIn DM Sent To": row.get("LinkedIn DM Sent To", ""),
            "LinkedIn DM Sent At": row.get("LinkedIn DM Sent At", ""),
            "LinkedIn Reply?": row.get("LinkedIn Reply?", ""),
        }
    return preserved


def export_referral_tracker_xlsx(
    output_path: Path,
    groups: dict[str, CompanyConnectionGroup],
    campaigns: dict[str, dict[str, Any]],
    scan_statuses: Optional[dict[str, tuple[str, str]]] = None,
) -> Path:
    """
    Write company-merged Referrals_By_Company and flat Eligible_Contacts_Flat sheets atomically,
    preserving any LinkedIn Reply / DM columns written by the separate LinkedIn agent.
    """
    existing_li = _read_existing_linkedin_agent_columns(output_path)

    campaigns_by_comp: dict[str, list[dict[str, Any]]] = {}
    for camp in campaigns.values():
        campaigns_by_comp.setdefault(camp.get("company_key", ""), []).append(camp)

    company_rows: list[list[Any]] = []
    flat_rows: list[list[Any]] = []

    for comp_key, grp in sorted(groups.items(), key=lambda kv: kv[1].display_name.lower()):
        contacts_summary = "\n".join(
            f"{c.full_name} | {c.role or '-'} | {c.total_exp_years:.1f}y | {c.email or 'NO_EMAIL'} | "
            f"{c.phone or 'NO_PHONE'} | {c.profile_url}"
            for c in grp.connections
        )
        default_title, default_status = (
            scan_statuses.get(comp_key)
            if scan_statuses and comp_key in scan_statuses
            else (
                ("(No Career URL)", "Unresolved (Needs URL)")
                if not (grp.career_url or grp.website_url)
                else ("(Pending portal scan)", "Pending Company Portal Scan")
            )
        )
        comp_campaigns = campaigns_by_comp.get(comp_key) or [
            {
                "company_key": comp_key,
                "job_title": default_title,
                "job_url": "",
                "emailed_to": [],
                "email_sent_at": "",
                "eligible_after": "",
                "gmail_reply": "",
                "job_still_open": "",
                "direct_apply_status": default_status,
            }
        ]

        for camp in comp_campaigns:
            job_url = camp.get("job_url", "")
            row_key = f"{comp_key}::{job_url}"
            li_prev = existing_li.get(row_key, {})
            li_reply_from_conn = any(c.linkedin_replied for c in grp.connections)
            li_reply = li_prev.get("LinkedIn Reply?", "") or ("Yes" if li_reply_from_conn else "No")

            emailed_list = camp.get("emailed_to") or []
            company_rows.append([
                grp.display_name,
                grp.catalog_source or "Unresolved (Needs URL)",
                grp.career_url or grp.website_url or "",
                camp.get("job_title", ""),
                job_url,
                len(grp.connections),
                ", ".join(emailed_list),
                len(emailed_list),
                camp.get("email_sent_at", ""),
                camp.get("eligible_after", ""),
                camp.get("gmail_reply", "No"),
                li_reply,
                camp.get("job_still_open", ""),
                camp.get("direct_apply_status", ""),
                li_prev.get("LinkedIn DM Sent To", ""),
                li_prev.get("LinkedIn DM Sent At", ""),
                contacts_summary,
            ])

        first_camp = comp_campaigns[0]
        for c in grp.connections:
            emailed_flag = "Emailed" if c.email and c.email in (first_camp.get("emailed_to") or []) else (
                "Email Available" if c.email else "LinkedIn / Mobile Only"
            )
            flat_rows.append([
                grp.display_name,
                c.full_name,
                c.role,
                c.total_exp_years,
                c.location,
                c.email,
                c.phone,
                c.profile_url,
                emailed_flag,
                first_camp.get("job_title", ""),
                first_camp.get("job_url", ""),
                c.linkedin_outreach_status or "",
                "Yes" if c.linkedin_replied else "No",
            ])

    sheets = [
        {
            "name": "Referrals_By_Company",
            "headers": [
                "Company",
                "Catalog Source",
                "Career / Website URL",
                "Matched Job Title",
                "Job URL",
                "Eligible 2+ Yr Contacts",
                "Referral Email Sent To",
                "Email Count",
                "Email Sent At",
                "Auto-Apply Eligible After",
                "Gmail Reply?",
                "LinkedIn Reply?",
                "Job Still Open?",
                "Direct Apply Status",
                "LinkedIn DM Sent To",
                "LinkedIn DM Sent At",
                "Contacts Details for LinkedIn Agent",
            ],
            "widths": [24, 24, 38, 30, 40, 14, 38, 12, 22, 22, 14, 15, 16, 26, 30, 20, 65],
            "rows": company_rows,
        },
        {
            "name": "Eligible_Contacts_Flat",
            "headers": [
                "Company",
                "Full Name",
                "Role",
                "Total Exp (Yrs)",
                "Location",
                "Email",
                "Phone",
                "LinkedIn Profile URL",
                "Email Outreach Status",
                "Matched Job Title",
                "Matched Job URL",
                "LinkedIn DM Sent?",
                "LinkedIn Reply?",
            ],
            "widths": [24, 24, 28, 14, 22, 30, 18, 42, 22, 30, 40, 20, 15],
            "rows": flat_rows,
        },
    ]
    return write_xlsx_atomic(output_path, sheets)


def enrich_connections_excel_with_career_urls(
    xlsx_path: Path,
    resolver: CompanyCatalogResolver,
) -> tuple[int, int]:
    """
    Add/update 'Company Career URL' column directly in the enriched LinkedIn workbook in-place
    using openpyxl, preserving all existing sheets, formatting, styles, and data types.
    Returns (total_rows_updated, unique_companies_with_urls).
    """
    from openpyxl import load_workbook
    from openpyxl.styles import Alignment, Font, PatternFill
    from openpyxl.utils import get_column_letter

    wb = load_workbook(xlsx_path)
    ws = wb["Connections"] if "Connections" in wb.sheetnames else wb.active

    headers: list[str] = []
    for col_idx in range(1, ws.max_column + 1):
        val = ws.cell(row=1, column=col_idx).value
        headers.append(str(val).strip() if val is not None else "")

    if "Company Career URL" in headers:
        career_col_idx = headers.index("Company Career URL") + 1
    else:
        career_col_idx = ws.max_column + 1
        hdr_cell = ws.cell(row=1, column=career_col_idx, value="Company Career URL")
        ref_cell = ws.cell(row=1, column=max(1, career_col_idx - 1))
        if ref_cell.has_style:
            hdr_cell.font = Font(
                name=ref_cell.font.name,
                size=ref_cell.font.size,
                bold=ref_cell.font.bold,
                color=ref_cell.font.color,
            )
            hdr_cell.fill = PatternFill(
                fill_type=ref_cell.fill.fill_type,
                start_color=ref_cell.fill.start_color,
                end_color=ref_cell.fill.end_color,
            )
            hdr_cell.alignment = Alignment(
                horizontal=ref_cell.alignment.horizontal,
                vertical=ref_cell.alignment.vertical,
            )
        ws.column_dimensions[get_column_letter(career_col_idx)].width = 42

    comp_col_idx = headers.index("Current Company") + 1 if "Current Company" in headers else None
    if not comp_col_idx:
        wb.close()
        return 0, 0

    updated_count = 0
    matched_companies: set[str] = set()
    for row_idx in range(2, ws.max_row + 1):
        raw_comp = str(ws.cell(row=row_idx, column=comp_col_idx).value or "").strip()
        if raw_comp and is_valid_referrer_company(raw_comp, excluded_companies=()):
            tmp_grp = CompanyConnectionGroup(
                company_key=normalize_company_name(raw_comp),
                display_name=raw_comp,
            )
            resolver.resolve(tmp_grp)
            if tmp_grp.career_url or tmp_grp.website_url:
                target_url = tmp_grp.career_url or tmp_grp.website_url
                ws.cell(row=row_idx, column=career_col_idx, value=sanitize_excel_value(target_url))
                updated_count += 1
                matched_companies.add(tmp_grp.company_key)

    last_col = get_column_letter(max(ws.max_column, career_col_idx))
    ws.auto_filter.ref = f"A1:{last_col}{ws.max_row}"
    if "_xlnm._FilterDatabase" in wb.defined_names:
        del wb.defined_names["_xlnm._FilterDatabase"]

    tmp_path = xlsx_path.with_name(f".{xlsx_path.stem}.tmp.xlsx")
    wb.save(tmp_path)
    wb.close()
    os.replace(tmp_path, xlsx_path)
    return updated_count, len(matched_companies)
