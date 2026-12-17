"""Tier 1 Adapter for AEM /services/jobssearchservlet Portals (e.g., Bank of America)."""

from typing import List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class JobsSearchServletAdapter(BaseATSAdapter):
    """
    Extracts jobs from `/services/jobssearchservlet`, resolving `Multiple Locations`
    via `country` / `city` metadata and fetching static HTML job details.
    """

    SEARCH_TERMS = ("India", "Software Engineer", "Data Engineer", "AI")

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        parsed = urlparse(career_url or "")
        if not parsed.scheme or not parsed.netloc:
            return []
        origin = f"{parsed.scheme}://{parsed.netloc}"
        servlet_url = f"{origin}/services/jobssearchservlet"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "application/json",
        }
        extracted: List[ExtractedJob] = []
        seen_ids: set[str] = set()
        desc_fetched = 0

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            for term in self.SEARCH_TERMS:
                try:
                    resp = await client.get(
                        servlet_url,
                        params={"start": 0, "rows": 100, "search": "jobsByKeyword", "term": term},
                    )
                    if resp.status_code != 200 or not resp.text.strip().startswith("{"):
                        continue
                    items = resp.json().get("jobsList") or []
                    for item in items:
                        jcr_url = str(item.get("jcrURL") or "").strip()
                        req_id = str(item.get("jobRequisitionId") or "").strip()
                        title = str(item.get("postingTitle") or "").strip()
                        dedup_key = req_id or jcr_url or title
                        if not title or not dedup_key or dedup_key in seen_ids:
                            continue

                        raw_loc = str(item.get("location") or "").strip()
                        country = str(item.get("country") or "").strip()
                        city = str(item.get("city") or "").strip()
                        if country and country.lower() not in raw_loc.lower():
                            if city and city.lower() not in raw_loc.lower():
                                loc = f"{city}, {country}"
                            else:
                                loc = f"{raw_loc}, {country}" if raw_loc else country
                        else:
                            loc = raw_loc

                        # Keep India roles first when searching US-heavy global feeds
                        if "india" not in loc.lower():
                            continue
                        seen_ids.add(dedup_key)

                        job_url = urljoin(origin, jcr_url) if jcr_url else career_url
                        exp_hint = str(item.get("yearsOfExperience") or "").strip()
                        raw_desc = f"Experience: {exp_hint}." if exp_hint and exp_hint.upper() != "N/A" else ""

                        is_non_senior = not any(
                            sr in title.lower()
                            for sr in ("senior", "sr.", "staff", "principal", "lead", "leader", "director", "manager", "vice president", "vp", "intern")
                        )
                        if desc_fetched < 25 and is_non_senior and jcr_url:
                            try:
                                dr = await client.get(job_url, timeout=12.0)
                                if dr.status_code == 200 and "Access Denied" not in dr.text:
                                    ds = BeautifulSoup(dr.text, "html.parser")
                                    for tag in ds(["script", "style"]):
                                        tag.decompose()
                                    body_txt = ds.get_text(" ", strip=True)
                                    idx = body_txt.lower().find("job description")
                                    snippet = body_txt[idx : idx + 8500] if idx != -1 else body_txt[:8500]
                                    raw_desc = f"{raw_desc} {snippet}".strip()[:10000]
                                    desc_fetched += 1
                            except Exception:
                                pass

                        extracted.append(
                            ExtractedJob(
                                ats_job_id=req_id or None,
                                title=title,
                                job_url=job_url,
                                apply_url=job_url,
                                location=loc or None,
                                is_remote="remote" in loc.lower() or "remote" in title.lower(),
                                raw_description=raw_desc or None,
                                posting_date=item.get("postedDate"),
                            )
                        )
                except Exception as exc:
                    logger.warning(f"JobsSearchServletAdapter error on {servlet_url} (term={term}): {exc}")

        return extracted
