"""
Job Search Generalization Service.
Normalizes, searches, deduplicates, and filters job opportunities across multiple sources and portals.
Provides standard job identity without hardcoding specific titles or portals.
"""

import re
import hashlib
from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)


class JobSearchService:
    """
    Generic Job Search & Normalization Engine.
    Discovers, filters, deduplicates, and normalizes job records across arbitrary sources.
    """

    def generate_standard_job_id(self, company_name: str, title: str, location: str, job_url: str) -> str:
        """Generates a deterministic standard job identity string."""
        raw_key = f"{company_name.lower().strip()}:{title.lower().strip()}:{location.lower().strip()}:{job_url.strip()}"
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()[:16]

    def search_jobs(
        self,
        raw_jobs: List[Dict[str, Any]],
        company_name: str,
        search_query: str = "",
        location: str = "",
        employment_type: str = "",
        filters: Optional[Dict[str, Any]] = None
    ) -> List[Dict[str, Any]]:
        """
        Filters, normalizes, and deduplicates raw job listings from scrapers or APIs.
        """
        filters = filters or {}
        min_title_relevance = filters.get("min_title_relevance", 0.3)

        normalized_jobs: List[Dict[str, Any]] = []
        seen_job_ids = set()

        q_terms = [t.lower() for t in search_query.split() if len(t) > 2]
        loc_lower = location.lower().strip()

        for raw in raw_jobs:
            raw_title = raw.get("title", "").strip()
            raw_url = raw.get("job_url") or raw.get("apply_url") or raw.get("source_url", "")
            raw_loc = raw.get("location", "Remote").strip()

            if not raw_title or not raw_url:
                continue

            # 1. Irrelevant Result Rejection
            if q_terms:
                title_lower = raw_title.lower()
                matches = sum(1 for term in q_terms if term in title_lower)
                relevance_score = matches / max(len(q_terms), 1)
                if relevance_score < min_title_relevance:
                    continue

            # 2. Location Filtering
            if loc_lower and loc_lower != "remote":
                if loc_lower not in raw_loc.lower() and "remote" not in raw_loc.lower():
                    continue

            # 3. Standard Job Identity & Deduplication
            job_id = self.generate_standard_job_id(company_name, raw_title, raw_loc, raw_url)
            if job_id in seen_job_ids:
                continue
            seen_job_ids.add(job_id)

            standard_record = {
                "company_id": f"comp_{company_name.lower().replace(' ', '_')}",
                "company_name": company_name,
                "title": raw_title,
                "location": raw_loc,
                "job_url": raw_url,
                "source_url": raw.get("source_url", raw_url),
                "source_type": raw.get("source_type", "CAREER_PORTAL"),
                "ats_platform": raw.get("ats_platform", "CUSTOM"),
                "external_job_id": raw.get("external_job_id") or job_id,
                "description": raw.get("description", raw.get("raw_description", "")),
                "discovered_at": datetime.now(timezone.utc).isoformat()
            }

            normalized_jobs.append(standard_record)

        return normalized_jobs
