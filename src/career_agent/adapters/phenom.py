"""Tier 1 Scraper/API Adapter for PhenomPeople Career Portals (e.g., Quest Global)."""

import json
import re
from typing import List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger

PHENOM_DDO_REGEX = re.compile(r"phApp\.ddo\s*=\s*(\{.*?\});", re.DOTALL)


def _extract_phenom_prefix(career_url: str) -> tuple[str, str]:
    parsed = urlparse(career_url or "")
    origin = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
    parts = [p for p in parsed.path.split("/") if p]
    # Keep locale/site prefix such as /global/en or /us/en (strip terminal search/job segments)
    kept: list[str] = []
    for p in parts:
        if p.lower() in ("search-results", "job", "jobs", "careers"):
            break
        kept.append(p)
        if len(kept) >= 2:
            break
    prefix = ("/" + "/".join(kept)) if kept else ""
    return origin, prefix


class PhenomAdapter(BaseATSAdapter):
    """Extracts jobs from PhenomPeople career sites (`phApp.ddo.eagerLoadRefineSearch`)."""

    DEFAULT_KEYWORDS = ("Software Engineer", "Software Developer", "AI", "Python", "Data")

    async def _fetch_job_description(self, client: httpx.AsyncClient, origin: str, prefix: str, job_id: str) -> str:
        try:
            r = await client.get(f"{origin}{prefix}/job/{job_id}", timeout=12.0)
            if r.status_code != 200:
                return ""
            m = PHENOM_DDO_REGEX.search(r.text)
            if not m:
                return ""
            ddo = json.loads(m.group(1))
            raw_html = str((((ddo.get("jobDetail") or {}).get("data") or {}).get("job") or {}).get("description") or "")
            if not raw_html:
                return ""
            return BeautifulSoup(raw_html, "html.parser").get_text(" ", strip=True)[:10000]
        except Exception:
            return ""

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None, keywords: Optional[tuple[str, ...]] = None
    ) -> List[ExtractedJob]:
        origin, prefix = _extract_phenom_prefix(career_url)
        if not origin:
            return []

        search_url = f"{origin}{prefix}/search-results"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
            "Accept": "text/html,application/json",
        }
        extracted: List[ExtractedJob] = []
        seen_ids: set[str] = set()
        desc_fetched = 0

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            for kw in (keywords or self.DEFAULT_KEYWORDS):
                for offset in (0, 10, 20, 30, 40):
                    try:
                        resp = await client.get(search_url, params={"keywords": kw, "from": offset})
                        if resp.status_code != 200:
                            break
                        m = PHENOM_DDO_REGEX.search(resp.text)
                        if not m:
                            break
                        ddo = json.loads(m.group(1))
                        jobs = ((ddo.get("eagerLoadRefineSearch") or {}).get("data") or {}).get("jobs") or []
                        if not jobs:
                            break

                        for item in jobs:
                            jid = str(item.get("jobId") or item.get("reqId") or "").strip()
                            title = str(item.get("title") or "").strip()
                            if not jid or not title or jid in seen_ids:
                                continue
                            seen_ids.add(jid)

                            loc = str(item.get("location") or item.get("cityStateCountry") or "").strip()
                            country = str(item.get("country") or "").strip()
                            city = str(item.get("city") or "").strip()
                            if not loc and (city or country):
                                loc = ", ".join(p for p in (city, country) if p)
                            elif country and country.lower() not in loc.lower():
                                loc = f"{loc}, {country}".strip(", ")

                            job_url = f"{origin}{prefix}/job/{jid}"
                            apply_url = str(item.get("applyUrl") or job_url).strip()
                            teaser = BeautifulSoup(str(item.get("descriptionTeaser") or ""), "html.parser").get_text(" ", strip=True)

                            raw_desc = teaser
                            is_india = "india" in loc.lower() or "india" in country.lower()
                            is_non_senior = not any(
                                sr in title.lower()
                                for sr in ("senior", "sr.", "staff", "principal", "lead", "director", "manager", "vp", "intern")
                            )
                            if desc_fetched < 35 and is_india and is_non_senior:
                                full_desc = await self._fetch_job_description(client, origin, prefix, jid)
                                if full_desc:
                                    raw_desc = full_desc
                                desc_fetched += 1

                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=jid,
                                    title=title,
                                    job_url=job_url,
                                    apply_url=apply_url,
                                    location=loc or None,
                                    is_remote="remote" in loc.lower() or "remote" in title.lower(),
                                    raw_description=raw_desc or None,
                                    department=item.get("category"),
                                    posting_date=item.get("postedDate"),
                                )
                            )
                    except Exception as exc:
                        logger.warning(f"PhenomAdapter error on {search_url} (kw={kw}): {exc}")
                        break

        return extracted
