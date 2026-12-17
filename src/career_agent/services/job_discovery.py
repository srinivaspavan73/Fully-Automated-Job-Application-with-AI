import hashlib
import re
from datetime import datetime, timezone
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.models import Company, PortalCapability, JobPosting
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.adapters.greenhouse import GreenhouseAdapter
from career_agent.adapters.lever import LeverAdapter
from career_agent.adapters.ashby import AshbyAdapter
from career_agent.adapters.smartrecruiters import SmartRecruitersAdapter
from career_agent.adapters.workday import WorkdayAdapter
from career_agent.adapters.eightfold import EightfoldAdapter
from career_agent.adapters.phenom import PhenomAdapter
from career_agent.adapters.icims import ICIMSAdapter
from career_agent.adapters.jobs_servlet import JobsSearchServletAdapter
from career_agent.adapters.json_ld import JSONLDScraper
from career_agent.adapters.html_scraper import HTMLScraper
from career_agent.core.logging import logger
from career_agent.services.ats_detector import ATSDetector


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
    host = (parsed.netloc or domain or "").lower()
    if "eightfold.ai" in host:
        return f"{host.split('.')[0]}.com"
    if host.endswith(".smartrecruiters.com"):
        sub = host.split(".")[0]
        if sub not in ("jobs", "www", "api", "careers"):
            return sub

    path_parts = [p for p in parsed.path.split("/") if p.strip()]
    if path_parts:
        token = path_parts[0]
        if token.lower() not in ("careers", "jobs", "about", "work-with-us", "openings"):
            return token
    if host.startswith(("careers.", "jobs.")) and domain:
        return domain.replace("www.", "").lower()
    host_base = domain or parsed.netloc
    host_parts = host_base.replace("www.", "").split(".")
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
        "SMARTRECRUITERS": SmartRecruitersAdapter(),
        "WORKDAY": WorkdayAdapter(),
        "EIGHTFOLD": EightfoldAdapter(),
        "PHENOM": PhenomAdapter(),
        "ICIMS": ICIMSAdapter(),
        "JOBS_SERVLET": JobsSearchServletAdapter(),
    }


    @classmethod
    async def scan_company_portal(cls, db: Session, company_id: str) -> ScanSummaryResult:
        company = db.query(Company).filter(Company.id == company_id).first()
        if not company:
            return ScanSummaryResult(company_id=company_id, company_name="Unknown", ats_platform="NONE", errors=["Company not found"])

        capability = db.query(PortalCapability).filter(PortalCapability.company_id == company.id).first()
        url_detected = ATSDetector.detect_from_url(company.career_page_url)
        if not capability:
            capability = PortalCapability(
                company_id=company.id,
                ats_platform=url_detected.ats_platform,
                extraction_tier=url_detected.extraction_tier,
                reliability_score=0.85 if url_detected.ats_platform != "CUSTOM" else 0.50,
            )
            db.add(capability)
            db.flush()
        elif url_detected.ats_platform != "CUSTOM" and capability.ats_platform != url_detected.ats_platform:
            capability.ats_platform = url_detected.ats_platform
            capability.extraction_tier = url_detected.extraction_tier

        ats_platform = capability.ats_platform

        summary = ScanSummaryResult(
            company_id=company.id,
            company_name=company.name,
            ats_platform=ats_platform
        )

        extracted_jobs: List[ExtractedJob] = []
        tier_used = "NONE"

        try:
            # 0. Upgrade CUSTOM portals via HTML signature check (catches Eightfold/embedded ATS on custom domains)
            if ats_platform == "CUSTOM" and company.career_page_url:
                try:
                    html_det = await ATSDetector.detect_from_html(company.career_page_url)
                    if html_det.ats_platform in cls.ADAPTER_MAP:
                        ats_platform = html_det.ats_platform
                        capability.ats_platform = html_det.ats_platform
                        capability.extraction_tier = html_det.extraction_tier
                        summary.ats_platform = ats_platform
                except Exception:
                    pass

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

            # Check if HTML results are marginal (<=2 weak nav-like links without strong job-detail URLs)
            has_marginal_html = (
                tier_used == "TIER_3_HTML"
                and len(extracted_jobs) <= 2
                and not any(
                    tok in (j.job_url or "").lower()
                    for j in extracted_jobs
                    for tok in ("/job/", "gh_jid=", "jobdetails", "myworkdayjobs")
                )
            )

            # 4. Try Tier 4 Playwright Browser Discovery (handles root domains, /careers hops, iframes & SPAs)
            if not extracted_jobs or has_marginal_html:
                browser_jobs, discovered_tier = await cls._discover_via_browser(
                    company.career_page_url, capability
                )
                if browser_jobs and len(browser_jobs) >= len(extracted_jobs):
                    extracted_jobs = browser_jobs
                    tier_used = discovered_tier
        except Exception as e:
            logger.warning(f"Discovery scan error for '{company.name}': {e}")
            summary.errors.append(str(e))

        summary.total_extracted = len(extracted_jobs)
        summary.tier_used = tier_used

        # Process and persist extracted jobs
        now = datetime.now(timezone.utc)
        seen_hashes_in_batch: set[str] = set()
        for job in extracted_jobs:
            canon_hash = generate_canonical_job_hash(
                ats_job_id=job.ats_job_id,
                company_domain=company.domain,
                title=job.title,
                location=job.location
            )
            if canon_hash in seen_hashes_in_batch:
                continue
            seen_hashes_in_batch.add(canon_hash)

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

        # Close stale OPEN postings when a complete Tier 1 REST API scan succeeds without pagination truncation
        if tier_used == "TIER_1_REST_API" and extracted_jobs and len(extracted_jobs) < 100 and ats_platform != "WORKDAY":
            open_existing = db.query(JobPosting).filter(
                JobPosting.company_id == company.id,
                JobPosting.status == "OPEN",
            ).all()
            for old_job in open_existing:
                if old_job.canonical_hash not in seen_hashes_in_batch:
                    old_job.status = "CLOSED"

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
    async def _discover_via_browser(
        cls, career_url: str, capability: Optional[PortalCapability] = None
    ) -> tuple[List[ExtractedJob], str]:
        """
        Tier 4 Playwright Browser Discovery fallback for root domains, marketing /careers pages,
        iframes, and JS-rendered job boards. Follows up to 2 career-portal hops automatically.
        """
        from urllib.parse import urlparse, parse_qs
        from career_agent.browser.manager import BrowserManager
        from career_agent.services.ats_detector import ATSDetector

        visited_urls = set()
        queue: List[str] = [career_url]
        parsed_root = urlparse(career_url)
        if parsed_root.path in ("", "/") and parsed_root.scheme and parsed_root.netloc:
            queue.append(f"{parsed_root.scheme}://{parsed_root.netloc}/careers")

        try:
            async with BrowserManager(headless=True) as bm:
                page = await bm.new_page()

                for hop_idx in range(3):
                    if not queue:
                        break
                    current_url = queue.pop(0)
                    if current_url in visited_urls:
                        continue
                    visited_urls.add(current_url)

                    try:
                        await page.goto(current_url, wait_until="domcontentloaded", timeout=30000)
                        try:
                            await page.wait_for_load_state("networkidle", timeout=6000)
                        except Exception:
                            pass
                        await page.wait_for_timeout(2000)
                    except Exception as nav_err:
                        logger.debug(f"Browser hop {hop_idx} failed on {current_url}: {nav_err}")
                        continue

                    # Collect rendered links across main frame and embedded iframes
                    all_links: List[Dict[str, str]] = []
                    candidate_ats_urls: List[str] = []
                    for frame in page.frames:
                        if frame.url and frame.url != "about:blank":
                            candidate_ats_urls.append(frame.url)
                        try:
                            frame_links = await frame.eval_on_selector_all(
                                "a[href], iframe[src]",
                                "els => els.map(e => ({text: (e.innerText || e.title || '').trim(), href: e.href || e.src || '', cardText: ((e.closest('li,tr,article,div') && e.closest('li,tr,article,div').innerText) || '').slice(0, 220)}))",
                            )
                            all_links.extend(frame_links)
                        except Exception:
                            continue

                    for item in all_links:
                        if item.get("href"):
                            candidate_ats_urls.append(item["href"])

                    # 1. Check if any rendered link/iframe points to a Tier 1 ATS REST API
                    for cand_url in candidate_ats_urls:
                        det = ATSDetector.detect_from_url(cand_url)
                        if det.ats_platform in cls.ADAPTER_MAP:
                            if capability:
                                capability.ats_platform = det.ats_platform
                                capability.extraction_tier = det.extraction_tier
                            board_token = det.board_token or extract_board_token(cand_url, parsed_root.netloc)
                            ats_jobs = await cls.ADAPTER_MAP[det.ats_platform].extract_jobs(
                                cand_url, board_token=board_token
                            )
                            if ats_jobs:
                                return ats_jobs, f"TIER_4_BROWSER_TO_{det.ats_platform}"

                    # Also check rendered HTML for custom-domain Eightfold portals (/api/pcsx/)
                    try:
                        rendered_html = (await page.content()).lower()
                        if "eightfold" in rendered_html or "/api/pcsx/" in rendered_html:
                            ef_domain = extract_board_token(current_url, parsed_root.netloc)
                            ef_jobs = await cls.ADAPTER_MAP["EIGHTFOLD"].extract_jobs(current_url, board_token=ef_domain)
                            if ef_jobs:
                                if capability:
                                    capability.ats_platform = "EIGHTFOLD"
                                    capability.extraction_tier = "TIER_1_REST_API"
                                return ef_jobs, "TIER_4_BROWSER_TO_EIGHTFOLD"
                    except Exception:
                        pass

                    # 2. Extract concrete job detail links from the rendered DOM
                    extracted: List[ExtractedJob] = []
                    seen_jobs = set()
                    next_hops: List[tuple[int, str]] = []
                    for item in all_links:
                        href = item.get("href", "").strip()
                        if not href or href.startswith("javascript:") or href.startswith("mailto:"):
                            continue
                        href_lower = href.lower()
                        title = item.get("text", "").strip()

                        is_job_detail = any(
                            tok in href_lower
                            for tok in (
                                "jobdetails", "job-detail", "/job/", "gh_jid=", "jid=", "lever-origin",
                                "jobs.lever.co/", "jobs.ashbyhq.com/", "icims.com/jobs/",
                            )
                        ) and "/jobs/search" not in href_lower

                        if is_job_detail:
                            parsed = urlparse(href)
                            qs = parse_qs(parsed.query)
                            job_title = title or (qs.get("title", [""])[0]).strip()
                            if HTMLScraper.is_non_job_link(job_title, href):
                                continue
                            if href in seen_jobs:
                                continue
                            seen_jobs.add(href)
                            card_text = item.get("cardText") or ""
                            inferred_loc = None
                            if card_text:
                                loc_m = re.search(
                                    r"\b(India|Hyderabad|Bengaluru|Bangalore|Chennai|Pune|Mumbai|Gurugram|Gurgaon|Noida|New Delhi|Kolkata|Kochi|Remote)\b",
                                    card_text,
                                    re.IGNORECASE,
                                )
                                if loc_m:
                                    inferred_loc = loc_m.group(1)
                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=qs.get("id", [None])[0],
                                    title=job_title,
                                    job_url=href,
                                    apply_url=href,
                                    location=inferred_loc,
                                    is_remote="remote" in job_title.lower() or (bool(inferred_loc) and "remote" in inferred_loc.lower()),
                                )
                            )
                        elif href not in visited_urls:
                            # Score promising career / open-positions hop URLs
                            t_low = title.lower()
                            score = 0
                            if any(k in href_lower or k in t_low for k in ("open-positions", "open positions", "job-listings", "see open roles", "open roles", "search jobs", "job-search", "jobs/search", "view positions", "find jobs")):
                                score = 3
                            elif any(k in href_lower for k in ("icims.com", "smartrecruiters.com", "workable.com", "careers.", "jobs.")):
                                score = 2
                            elif "/careers" in href_lower or "careers" == t_low:
                                score = 1
                            if score > 0:
                                next_hops.append((score, href))

                    if extracted:
                        return extracted, "TIER_4_BROWSER"

                    # Queue highest-priority career/job-board hop next
                    next_hops.sort(key=lambda x: x[0], reverse=True)
                    for _, hop_url in next_hops[:2]:
                        if hop_url not in visited_urls and hop_url not in queue:
                            queue.append(hop_url)
        except Exception as e:
            logger.warning(f"Tier 4 browser discovery failed on {career_url}: {e}")
            return [], "NONE"

        return [], "NONE"

    @classmethod
    async def scan_all_portals(cls, db: Session) -> List[ScanSummaryResult]:
        companies = db.query(Company).all()
        results = []
        for co in companies:
            res = await cls.scan_company_portal(db, co.id)
            results.append(res)
        return results
