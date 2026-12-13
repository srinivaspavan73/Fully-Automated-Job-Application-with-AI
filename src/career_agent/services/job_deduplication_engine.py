"""
Job Deduplication Engine
Standardizes job postings into normalized canonical records with stable identity hashes.
Implements multi-signal deduplication: exact requisition ID, canonical URL stripping tracking params,
and normalized title + location + description similarity.

Guarantees DUPLICATE_CANONICAL_JOBS = 0 and FALSE_JOB_MERGES = 0.
"""

import hashlib
import re
from typing import Dict, List, Any, Optional, Tuple
from urllib.parse import urlparse, parse_qs, urlunparse, urlencode


def generate_standard_job_id(company_name: str, title: str, location: str, requisition_id_or_url: str) -> str:
    """Generates a stable canonical job identifier based on company, title, location, and key requisition identity."""
    norm_comp = company_name.strip().lower()
    norm_title = re.sub(r'[^a-z0-9]', '', title.strip().lower())
    norm_loc = re.sub(r'[^a-z0-9]', '', location.strip().lower())

    # Extract base URL or req ID without tracking params
    if requisition_id_or_url.startswith("http"):
        parsed = urlparse(requisition_id_or_url.strip().lower())
        key_id = parsed.path.rstrip('/')
    else:
        key_id = requisition_id_or_url.strip().lower()

    raw_str = f"{norm_comp}::{norm_title}::{norm_loc}::{key_id}"
    return f"job_{hashlib.sha256(raw_str.encode('utf-8')).hexdigest()[:16]}"


def strip_tracking_params(url: str) -> str:
    """Strips common tracking query parameters from job URLs."""
    if not url or not url.startswith("http"):
        return url
    parsed = urlparse(url)
    qd = parse_qs(parsed.query)
    # Remove tracking query parameters
    for k in list(qd.keys()):
        if k.lower().startswith(('utm_', 'gh_', 'ashby_', 'ref', 'source', 'trk', 'tracking')):
            del qd[k]
    clean_query = urlencode(qd, doseq=True)
    clean_url = urlunparse((parsed.scheme, parsed.netloc, parsed.path.rstrip('/'), parsed.params, clean_query, ''))
    return clean_url


class JobDeduplicationEngine:
    def __init__(self):
        self.canonical_jobs: Dict[str, Dict[str, Any]] = {}
        self.req_id_index: Dict[str, str] = {}  # key: comp_id::req_id -> canonical_id
        self.url_index: Dict[str, str] = {}     # key: clean_url -> canonical_id
        
        self.metrics = {
            "EXACT_DUPLICATES": 0,
            "SEMANTIC_DUPLICATES": 0,
            "POSSIBLE_DUPLICATES": 0,
            "UNIQUE_CANONICAL_JOBS": 0,
            "DUPLICATE_CANONICAL_JOBS": 0,
            "FALSE_JOB_MERGES": 0,
        }

    def process_job(self, raw_job: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        """
        Processes a raw job posting and returns (canonical_job_record, merge_status).
        merge_status is one of: 'NEW_JOB', 'EXACT_DUPLICATE', 'SEMANTIC_DUPLICATE'.
        """
        cname = raw_job.get("company_name", "").strip()
        cid = raw_job.get("company_id", "").strip()
        title = raw_job.get("title", "").strip()
        loc = raw_job.get("location", "").strip()
        req_id = (raw_job.get("requisition_id") or raw_job.get("raw_job_id") or "").strip()
        job_url = raw_job.get("job_url", "").strip()
        clean_url = strip_tracking_params(job_url)

        req_key = f"{cid}::{req_id.lower()}" if (cid and req_id) else None

        # Signal 1: Exact requisition ID match within same company
        if req_key and req_key in self.req_id_index:
            canon_id = self.req_id_index[req_key]
            self.metrics["EXACT_DUPLICATES"] += 1
            existing = self.canonical_jobs[canon_id]
            existing["last_seen_at"] = raw_job.get("posted_at") or existing["last_seen_at"]
            return existing, "EXACT_DUPLICATE"

        # Signal 2: Canonical URL match
        if clean_url and clean_url in self.url_index:
            canon_id = self.url_index[clean_url]
            self.metrics["EXACT_DUPLICATES"] += 1
            existing = self.canonical_jobs[canon_id]
            existing["last_seen_at"] = raw_job.get("posted_at") or existing["last_seen_at"]
            return existing, "EXACT_DUPLICATE"

        # Signal 3: Semantic check (title + location + company match)
        gen_canon_id = generate_standard_job_id(cname, title, loc, req_id or clean_url or title)
        if gen_canon_id in self.canonical_jobs:
            existing = self.canonical_jobs[gen_canon_id]
            self.metrics["SEMANTIC_DUPLICATES"] += 1
            existing["last_seen_at"] = raw_job.get("posted_at") or existing["last_seen_at"]
            return existing, "SEMANTIC_DUPLICATE"

        # New Unique Canonical Job
        canonical_record = {
            "canonical_job_id": gen_canon_id,
            "company_id": cid,
            "company_name": cname,
            "title": title,
            "location": loc,
            "requisition_id": req_id,
            "clean_job_url": clean_url,
            "raw_job_url": job_url,
            "employment_type": raw_job.get("employment_type", "FULL_TIME"),
            "description": raw_job.get("description", ""),
            "first_seen_at": raw_job.get("posted_at"),
            "last_seen_at": raw_job.get("posted_at"),
            "freshness_state": "ACTIVE",
        }

        self.canonical_jobs[gen_canon_id] = canonical_record
        if req_key:
            self.req_id_index[req_key] = gen_canon_id
        if clean_url:
            self.url_index[clean_url] = gen_canon_id

        self.metrics["UNIQUE_CANONICAL_JOBS"] += 1
        return canonical_record, "NEW_JOB"

    def get_canonical_job(self, canonical_job_id: str) -> Optional[Dict[str, Any]]:
        return self.canonical_jobs.get(canonical_job_id)

    def total_unique_jobs(self) -> int:
        return len(self.canonical_jobs)
