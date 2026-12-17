import json
import re
from typing import Any, List, Optional
from urllib.parse import urljoin, urlparse
import httpx
from bs4 import BeautifulSoup
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class JSONLDScraper(BaseATSAdapter):
    """
    Tier 2 Embedded Data Scraper for Schema.org/JobPosting JSON-LD and Next.js __NEXT_DATA__ job payloads.
    Extracts structured job posting microdata embedded inside HTML script tags.
    """

    @staticmethod
    def _extract_from_soup(soup: BeautifulSoup, page_url: str) -> List[ExtractedJob]:
        extracted: List[ExtractedJob] = []
        script_tags = soup.find_all("script", type="application/ld+json")

        for tag in script_tags:
            if not tag.string:
                continue
            try:
                data = json.loads(tag.string)
                items = data if isinstance(data, list) else [data]

                for item in items:
                    if not isinstance(item, dict):
                        continue
                    if item.get("@type", "").lower() == "jobposting":
                        title = item.get("title", "").strip()
                        job_url = item.get("url") or page_url
                        apply_url = item.get("directApplyUrl") or job_url

                        loc_data = item.get("jobLocation", {})
                        loc_name = None
                        if isinstance(loc_data, dict):
                            addr = loc_data.get("address", {})
                            if isinstance(addr, dict):
                                loc_name = f"{addr.get('addressLocality', '')}, {addr.get('addressCountry', '')}".strip(", ")

                        desc = item.get("description", "")
                        is_remote = bool(item.get("applicantLocationRequirements") or (loc_name and "remote" in loc_name.lower()))

                        if title and job_url:
                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=str(item.get("identifier", {}).get("value")) if isinstance(item.get("identifier"), dict) else None,
                                    title=title,
                                    job_url=job_url,
                                    apply_url=apply_url,
                                    location=loc_name,
                                    is_remote=is_remote,
                                    raw_description=desc,
                                    posting_date=item.get("datePosted"),
                                )
                            )
            except json.JSONDecodeError:
                continue

        if extracted:
            return extracted

        next_tag = soup.find("script", id="__NEXT_DATA__")
        if next_tag and next_tag.string:
            try:
                nd = json.loads(next_tag.string)
                extracted.extend(JSONLDScraper._extract_next_data_jobs(nd, page_url))
            except Exception:
                pass
        return extracted

    @staticmethod
    def _extract_next_data_jobs(nd: Any, page_url: str) -> List[ExtractedJob]:
        parsed_page = urlparse(page_url or "")
        origin = f"{parsed_page.scheme}://{parsed_page.netloc}" if parsed_page.scheme and parsed_page.netloc else ""
        base_careers = page_url.split("/job-listings")[0].rstrip("/")
        found_dicts: list[dict] = []

        def _walk(obj: Any) -> None:
            if isinstance(obj, dict):
                if "jobPortalId" in obj and ("jobtitle" in obj or "title" in obj):
                    found_dicts.append(obj)
                else:
                    for v in obj.values():
                        _walk(v)
            elif isinstance(obj, list):
                for v in obj:
                    _walk(v)

        _walk(nd)
        jobs: List[ExtractedJob] = []
        seen_ids: set[str] = set()
        for j in found_dicts:
            jid = str(j.get("id") or "").strip()
            title = str(j.get("jobtitle") or j.get("title") or "").strip()
            if not jid or not title or jid in seen_ids:
                continue
            seen_ids.add(jid)

            loc = str(j.get("formattedLocation") or "").strip()
            if not loc and isinstance(j.get("joblocation"), dict):
                loc = str(j["joblocation"].get("formattedvalue") or j["joblocation"].get("value") or "").strip()

            desc_html_parts = [j.get(k) or "" for k in ("overview", "responsibilities", "qualifications", "field37010", "field37068")]
            raw_desc = BeautifulSoup("\n".join(str(p) for p in desc_html_parts if p), "html.parser").get_text(" ", strip=True)

            pid = j.get("jobPortalId") or 17
            pids = "||".join([str(pid)] + [str(x) for x in (j.get("additionalPortalIds") or [])])
            if origin and "/careers" in page_url.lower():
                job_url = f"{base_careers}/job-detail/?jid={jid}&pid={pids}"
            else:
                job_url = page_url

            apply_url = job_url
            for lnk in (j.get("links") or []):
                if isinstance(lnk, dict) and lnk.get("url"):
                    apply_url = str(lnk["url"])
                    break

            jobs.append(
                ExtractedJob(
                    ats_job_id=jid,
                    title=title,
                    job_url=job_url,
                    apply_url=apply_url,
                    location=loc or None,
                    is_remote="remote" in loc.lower() or "remote" in title.lower(),
                    raw_description=raw_desc[:10000] if raw_desc else None,
                )
            )
        return jobs

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers={
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
        }) as client:
            try:
                response = await client.get(career_url)
                if response.status_code != 200:
                    return []

                soup = BeautifulSoup(response.text, "html.parser")
                extracted = self._extract_from_soup(soup, career_url)

                # If landing /careers page embeds no jobs directly, follow a single /job-listings or "see open roles" hop
                if not extracted:
                    for a in soup.find_all("a", href=True):
                        href = (a.get("href") or "").strip()
                        lbl = a.get_text(" ", strip=True).lower()
                        if any(k in href.lower() or k in lbl for k in ("job-listings", "see open roles", "open-positions", "open roles")):
                            hop_url = urljoin(career_url, href)
                            if hop_url.rstrip("/") != career_url.rstrip("/"):
                                hr = await client.get(hop_url)
                                if hr.status_code == 200:
                                    hsoup = BeautifulSoup(hr.text, "html.parser")
                                    extracted = self._extract_from_soup(hsoup, hop_url)
                                    if extracted:
                                        break
            except Exception as e:
                logger.error(f"JSONLDScraper error on {career_url}: {str(e)}")

        return extracted
