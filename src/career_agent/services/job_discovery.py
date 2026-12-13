import hashlib
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.models import Company, PortalCapability, JobPosting
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.adapters.greenhouse import GreenhouseAdapter
from career_agent.adapters.lever import LeverAdapter
from career_agent.adapters.ashby import AshbyAdapter
from career_agent.adapters.workday import WorkdayAdapter
from career_agent.adapters.json_ld import JSONLDScraper
from career_agent.adapters.html_scraper import HTMLScraper
from career_agent.core.logging import logger


class ScanSummaryResult(BaseModel):
    company_id: str
    company_name: str
    ats_platform: str
    tier_used: str = "NONE"
    total_extracted: int = 0
    new_jobs_count: int = 0
    updated_jobs_count: int = 0
    errors: List[str] = Field(default_factory=list)


def generate_canonical_job_hash(
    ats_job_id: Optional[str],
    company_domain: str,
    title: str,
    location: Optional[str]
) -> str:
    """
    Computes a deterministic canonical hash for job identity deduplication.
    """
    clean_domain = company_domain.strip().lower()
    clean_title = re_clean(title)
    clean_loc = re_clean(location or "")

    if ats_job_id:
        raw_key = f"{clean_domain}::{ats_job_id.strip().lower()}"
    else:
        raw_key = f"{clean_domain}::{clean_title}::{clean_loc}"

    return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()


def re_clean(text: str) -> str:
    import re
    return re.sub(r'[\W_]+', ' ', text).strip().lower()


def extract_board_token(url: str, domain: str) -> str:
    from urllib.parse import urlparse
    parsed = urlparse(url or "")
    path_parts = [p for p in parsed.path.split("/") if p.strip()]
    if path_parts:
        token = path_parts[0]
        if token.lower() not in ("careers", "jobs", "about", "work-with-us", "openings"):
            return token
    host = domain or parsed.netloc
    host_parts = host.replace("www.", "").split(".")
    if host_parts:
        return host_parts[0]
    return ""


class JobDiscoveryService:
    """
    System A: Job Discovery Engine.
    Executes the 5-Tier extraction hierarchy across company career portals, normalizes job data,
    deduplicates postings, and persists records to the database.
    """

    ADAPTER_MAP: Dict[str, BaseATSAdapter] = {
        "GREENHOUSE": GreenhouseAdapter(),
        "LEVER": LeverAdapter(),
        "ASHBY": AshbyAdapter(),
        "WORKDAY": WorkdayAdapter(),
    }


    @classmethod
    async def scan_company_portal(cls, db: Session, company_id: str) -> ScanSummaryResult:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            return ScanSummaryResult(company_id=company_id, company_name="Unknown", ats_platform="NONE", errors=["Company not found"])

        capability = db.query(PortalCapability).filter(PortalCapability.company_id == company.id).first()
        ats_platform = capability.ats_platform if capability else "CUSTOM"

        summary = ScanSummaryResult(
            company_id=company.id,
            company_name=company.name,
            ats_platform=ats_platform
        )

        extracted_jobs: List[ExtractedJob] = []
        tier_used = "NONE"

        # 1. Try Tier 1 Direct ATS REST Adapters if matched
        adapter = cls.ADAPTER_MAP.get(ats_platform)
        if adapter and capability and capability.ats_platform != "CUSTOM":
            board_token = extract_board_token(company.career_page_url, company.domain)
            extracted_jobs = await adapter.extract_jobs(company.career_page_url, board_token=board_token)
            if extracted_jobs:
                tier_used = "TIER_1_REST_API"

        # 2. Try Tier 2 JSON-LD Embedded Scraper if Tier 1 returned no jobs
        if not extracted_jobs:
            json_ld_scraper = JSONLDScraper()
            extracted_jobs = await json_ld_scraper.extract_jobs(company.career_page_url)
            if extracted_jobs:
                tier_used = "TIER_2_JSON_LD"

        # 3. Try Tier 3 Fast HTML Scraper if Tier 2 returned no jobs
        if not extracted_jobs:
            html_scraper = HTMLScraper()
            extracted_jobs = await html_scraper.extract_jobs(company.career_page_url)
            if extracted_jobs:
                tier_used = "TIER_3_HTML"

        summary.total_extracted = len(extracted_jobs)
        summary.tier_used = tier_used

        # Process and persist extracted jobs
        now = datetime.now(timezone.utc)
        for job in extracted_jobs:
            canon_hash = generate_canonical_job_hash(
                ats_job_id=job.ats_job_id,
                company_domain=company.domain,
                title=job.title,
                location=job.location
            )

            existing_posting = db.query(JobPosting).filter(JobPosting.canonical_hash == canon_hash).first()

            if existing_posting:
                existing_posting.last_seen_at = now
                existing_posting.status = "OPEN"
                existing_posting.apply_url = job.apply_url
                if job.raw_description:
                    existing_posting.raw_description = job.raw_description
                summary.updated_jobs_count += 1
            else:
                new_posting = JobPosting(
                    company_id=company.id,
                    ats_job_id=job.ats_job_id,
                    title=job.title,
                    normalized_title=re_clean(job.title),
                    job_url=job.job_url,
                    apply_url=job.apply_url,
                    location=job.location,
                    is_remote=job.is_remote,
                    raw_description=job.raw_description,
                    canonical_hash=canon_hash,
                    status="OPEN",
                    first_seen_at=now,
                    last_seen_at=now
                )
                db.add(new_posting)
                summary.new_jobs_count += 1

        # Update Portal Capability Health
        if capability:
            capability.last_scan_at = now
            if extracted_jobs:
                capability.reliability_score = min(1.0, capability.reliability_score + 0.1)
            else:
                capability.reliability_score = max(0.2, capability.reliability_score - 0.1)

        db.commit()
        return summary

    @classmethod
    async def scan_all_portals(cls, db: Session) -> List[ScanSummaryResult]:
        companies = db.query(Company).all()
        results = []
        for co in companies:
            res = await cls.scan_company_portal(db, co.id)
            results.append(res)
        return results
