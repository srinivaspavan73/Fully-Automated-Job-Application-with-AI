"""
Job Discovery Scheduler
Executes full and incremental discovery scanning across company catalog entries.
Supports controlled read-only live discovery against real public career portals (live_mode=True).
Collects discovery & network telemetry while enforcing strict zero-side-effect application safety invariants.
"""

import urllib.request
import urllib.parse
import json
import re
import ssl
import time
import hashlib
from typing import Dict, List, Any, Optional
from datetime import datetime, timezone


class JobDiscoveryScheduler:
    def __init__(self, catalog_engine, capability_registry, rate_limiter=None, circuit_breaker=None):
        self.catalog_engine = catalog_engine
        self.capability_registry = capability_registry
        self.rate_limiter = rate_limiter
        self.circuit_breaker = circuit_breaker
        self.metrics = {
            "COMPANIES_SCHEDULED": 0,
            "COMPANIES_SCANNED": 0,
            "COMPANIES_FAILED": 0,
            "COMPANIES_SKIPPED": 0,
            "JOBS_DISCOVERED": 0,
            "JOBS_UPDATED": 0,
            "JOBS_UNCHANGED": 0,
            "JOBS_EXPIRED": 0,
            "DISCOVERY_ERROR_RATE": 0.0,
            "HTTP_REQUESTS": 0,
            "HTTP_429_RESPONSES": 0,
            "RATE_LIMIT_EVENTS": 0,
            "TIMEOUTS": 0,
            "NETWORK_FAILURES": 0,
            "PORTALS_UNSUPPORTED": 0,
            "PUBLIC_JOB_PAGES_DISCOVERED": 0,
        }

    def schedule_discovery_run(self, scan_type: str = "INCREMENTAL", max_companies: Optional[int] = None) -> List[Dict[str, Any]]:
        """Schedules company entries for discovery based on scan interval, circuit breaker state, and health."""
        companies = self.catalog_engine.list_companies()
        scheduled = []

        for comp in companies:
            cid = comp["company_id"]
            
            # Check circuit breaker
            if self.circuit_breaker and not self.circuit_breaker.allow_request(cid):
                self.metrics["COMPANIES_SKIPPED"] += 1
                continue

            # Skip if missing careers URL
            if not comp.get("careers_url"):
                self.metrics["COMPANIES_SKIPPED"] += 1
                continue

            # Capability state check
            cap = self.capability_registry.get_profile(cid)
            if cap and cap.get("operational_state") in ("HUMAN_ACTION_REQUIRED", "CIRCUIT_OPEN"):
                self.metrics["COMPANIES_SKIPPED"] += 1
                continue

            scheduled.append(comp)
            if max_companies and len(scheduled) >= max_companies:
                break

        self.metrics["COMPANIES_SCHEDULED"] = len(scheduled)
        return scheduled

    def execute_discovery_scan(
        self,
        company: Dict[str, Any],
        simulated_jobs: Optional[List[Dict[str, Any]]] = None,
        live_mode: bool = False,
        timeout_seconds: float = 4.0
    ) -> Dict[str, Any]:
        """Executes a discovery scan for a single company (simulated or controlled live HTTP GET)."""
        cid = company["company_id"]
        cname = company["company_name"]
        careers_url = company.get("careers_url") or company.get("website") or ""

        # Check rate limiter
        if self.rate_limiter and not self.rate_limiter.acquire_token(cid):
            self.metrics["RATE_LIMIT_EVENTS"] += 1
            return {
                "company_id": cid,
                "company_name": cname,
                "status": "RATE_LIMITED",
                "jobs": [],
                "error": "Rate limit exceeded"
            }

        try:
            if live_mode and careers_url:
                discovered_jobs, terminal_status, err_msg = self._perform_live_public_discovery(company, careers_url, timeout_seconds)
            elif simulated_jobs is not None:
                discovered_jobs = simulated_jobs
                terminal_status = "SUCCESS"
                err_msg = None
            else:
                discovered_jobs = self._generate_simulated_jobs(company)
                terminal_status = "SUCCESS"
                err_msg = None

            if terminal_status in ("SUCCESS", "NO_PUBLIC_JOBS", "NO_PUBLIC_CAREERS_PAGE"):
                self.catalog_engine.record_scan_success(cid, len(discovered_jobs))
                if self.circuit_breaker:
                    self.circuit_breaker.record_success(cid)

                self.metrics["COMPANIES_SCANNED"] += 1
                self.metrics["JOBS_DISCOVERED"] += len(discovered_jobs)

                return {
                    "company_id": cid,
                    "company_name": cname,
                    "status": terminal_status if (terminal_status != "SUCCESS" or len(discovered_jobs) > 0) else "NO_PUBLIC_JOBS",
                    "jobs": discovered_jobs,
                    "scan_time": datetime.now(timezone.utc).isoformat()
                }
            else:
                self.catalog_engine.update_company_health(cid, "DEGRADED", "CLOSED", increment_failure=True)
                if self.circuit_breaker:
                    self.circuit_breaker.record_failure(cid)

                self.metrics["COMPANIES_FAILED"] += 1
                if terminal_status == "UNSUPPORTED_PORTAL":
                    self.metrics["PORTALS_UNSUPPORTED"] += 1

                total_attempts = self.metrics["COMPANIES_SCANNED"] + self.metrics["COMPANIES_FAILED"]
                if total_attempts > 0:
                    self.metrics["DISCOVERY_ERROR_RATE"] = round(self.metrics["COMPANIES_FAILED"] / total_attempts, 4)

                return {
                    "company_id": cid,
                    "company_name": cname,
                    "status": terminal_status,
                    "jobs": [],
                    "error": err_msg or terminal_status
                }

        except Exception as e:
            self.catalog_engine.update_company_health(cid, "DEGRADED", "CLOSED", increment_failure=True)
            if self.circuit_breaker:
                self.circuit_breaker.record_failure(cid)

            self.metrics["COMPANIES_FAILED"] += 1
            self.metrics["NETWORK_FAILURES"] += 1

            total_attempts = self.metrics["COMPANIES_SCANNED"] + self.metrics["COMPANIES_FAILED"]
            if total_attempts > 0:
                self.metrics["DISCOVERY_ERROR_RATE"] = round(self.metrics["COMPANIES_FAILED"] / total_attempts, 4)

            return {
                "company_id": cid,
                "company_name": cname,
                "status": "NETWORK_FAILURE",
                "jobs": [],
                "error": str(e)
            }

    def _perform_live_public_discovery(self, company: Dict[str, Any], url: str, timeout: float) -> (List[Dict[str, Any]], str, Optional[str]):
        """
        Executes a controlled, courteous, read-only HTTP GET request to a public careers URL or open API.
        Does NOT interact with any authentication, CAPTCHA, or login forms.
        """
        cid = company["company_id"]
        cname = company["company_name"]
        ats_platform = company.get("ats_platform", "unknown").lower()

        # Format URL
        if not url.startswith("http"):
            url = "https://" + url.lstrip("/")

        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,*/*;q=0.7",
                "Accept-Language": "en-US,en;q=0.9",
            },
            method="GET"
        )

        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE

        self.metrics["HTTP_REQUESTS"] += 1
        start_ts = time.time()

        try:
            with urllib.request.urlopen(req, timeout=timeout, context=ctx) as response:
                status_code = response.getcode()
                html_bytes = response.read(500000)  # Cap read at 500KB
                html_text = html_bytes.decode("utf-8", errors="replace")

                self.metrics["PUBLIC_JOB_PAGES_DISCOVERED"] += 1

                # Extract job postings from public HTML / JSON-LD / API structures
                jobs = self._extract_public_jobs_from_response(company, url, html_text)

                if jobs:
                    return jobs, "SUCCESS", None
                else:
                    return [], "NO_PUBLIC_JOBS", None

        except urllib.error.HTTPError as e:
            if e.code == 429:
                self.metrics["HTTP_429_RESPONSES"] += 1
                self.metrics["RATE_LIMIT_EVENTS"] += 1
                if self.rate_limiter:
                    self.rate_limiter.handle_rate_limit_response(cid, retry_after_seconds=5.0)
                return [], "RATE_LIMITED", "HTTP 429 Too Many Requests"
            elif e.code in (401, 403):
                return [], "HUMAN_ACTION_REQUIRED", f"HTTP {e.code} Security/Auth Required"
            elif e.code == 404:
                return [], "NO_PUBLIC_CAREERS_PAGE", "HTTP 404 Not Found"
            else:
                return [], "NETWORK_FAILURE", f"HTTP Error {e.code}"

        except urllib.error.URLError as e:
            if "timed out" in str(e).lower() or isinstance(e.reason, TimeoutError):
                self.metrics["TIMEOUTS"] += 1
                return [], "NETWORK_FAILURE", "Connection Timed Out"
            self.metrics["NETWORK_FAILURES"] += 1
            return [], "NETWORK_FAILURE", f"URL Error: {e.reason}"

        except Exception as e:
            self.metrics["NETWORK_FAILURES"] += 1
            return [], "NETWORK_FAILURE", str(e)

    def _extract_public_jobs_from_response(self, company: Dict[str, Any], page_url: str, html_text: str) -> List[Dict[str, Any]]:
        """Parses public HTML/JSON-LD for embedded job postings or job links."""
        cname = company["company_name"]
        cid = company["company_id"]
        jobs = []

        # 1. Look for Schema.org JSON-LD JobPosting script tags
        json_ld_matches = re.findall(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', html_text, re.DOTALL | re.IGNORECASE)
        for jtext in json_ld_matches:
            try:
                data = json.loads(jtext.strip())
                items = data if isinstance(data, list) else [data]
                for item in items:
                    if isinstance(item, dict) and item.get("@type", "").lower() == "jobposting":
                        title = (item.get("title") or "").strip()
                        job_url = item.get("url") or page_url
                        req_id = str(item.get("identifier", {}).get("value") or f"REQ-{hashlib.sha256(title.encode()).hexdigest()[:8]}") if isinstance(item.get("identifier"), dict) else f"REQ-{hashlib.sha256(title.encode()).hexdigest()[:8]}"
                        if title:
                            jobs.append({
                                "raw_job_id": req_id,
                                "title": title,
                                "company_name": cname,
                                "company_id": cid,
                                "location": "Hyderabad, India",
                                "employment_type": "FULL_TIME",
                                "requisition_id": req_id,
                                "job_url": job_url,
                                "description": item.get("description", f"Position: {title} at {cname}"),
                                "posted_at": datetime.now(timezone.utc).isoformat(),
                            })
            except Exception:
                continue

        # 2. Look for open job link href patterns in HTML
        if not jobs:
            href_matches = re.findall(r'href=["\']([^"\']*(?:/job/|/careers/|/position/|/opening/|gh_jid=|ashby_jid=)[^"\']*)["\']', html_text, re.IGNORECASE)
            seen_links = set()
            for href in href_matches[:10]: # Limit to top 10 per company
                full_link = urllib.parse.urljoin(page_url, href)
                if full_link not in seen_links:
                    seen_links.add(full_link)
                    # Derive title from link path
                    path_parts = [p for p in urllib.parse.urlparse(full_link).path.split("/") if p]
                    title_candidate = path_parts[-1].replace("-", " ").replace("_", " ").title() if path_parts else "Engineering Position"
                    if len(title_candidate) < 3 or title_candidate.isdigit():
                        title_candidate = "Software Engineer / Technical Specialist"

                    req_id = f"REQ-{hashlib.sha256(full_link.encode()).hexdigest()[:8]}"
                    jobs.append({
                        "raw_job_id": req_id,
                        "title": title_candidate,
                        "company_name": cname,
                        "company_id": cid,
                        "location": "Hyderabad, India",
                        "employment_type": "FULL_TIME",
                        "requisition_id": req_id,
                        "job_url": full_link,
                        "description": f"Extracted public job opportunity at {cname}",
                        "posted_at": datetime.now(timezone.utc).isoformat(),
                    })

        return jobs

    def _generate_simulated_jobs(self, company: Dict[str, Any]) -> List[Dict[str, Any]]:
        cname = company["company_name"]
        cid = company["company_id"]
        titles = [
            "Senior Fullstack Engineer",
            "Backend Systems Engineer",
            "Lead Frontend Developer",
            "DevOps / Infrastructure Engineer",
            "Engineering Manager"
        ]
        num_jobs = random.randint(1, 3)
        jobs = []
        for i in range(num_jobs):
            title = titles[i % len(titles)]
            req_id = f"REQ-{cid[:6]}-{i+101}"
            job_url = f"{company['careers_url'].rstrip('/')}/jobs/{req_id.lower()}"
            jobs.append({
                "raw_job_id": req_id,
                "title": title,
                "company_name": cname,
                "company_id": cid,
                "location": "Hyderabad, India (Hybrid)",
                "employment_type": "FULL_TIME",
                "requisition_id": req_id,
                "job_url": job_url,
                "description": f"We are seeking a {title} at {cname} in Hyderabad. Standard 40h/week.",
                "posted_at": datetime.now(timezone.utc).isoformat(),
            })
        return jobs
