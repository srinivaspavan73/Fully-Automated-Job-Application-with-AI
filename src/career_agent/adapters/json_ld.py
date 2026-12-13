import json
import re
from typing import List, Optional
import httpx
from bs4 import BeautifulSoup
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class JSONLDScraper(BaseATSAdapter):
    """
    Tier 2 Embedded Data Scraper for Schema.org/JobPosting JSON-LD.
    Extracts structured job posting microdata embedded inside HTML script tags.
    """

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
                                job_url = item.get("url") or career_url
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
                                            posting_date=item.get("datePosted")
                                        )
                                    )
                    except json.JSONDecodeError:
                        continue
            except Exception as e:
                logger.error(f"JSONLDScraper error on {career_url}: {str(e)}")

        return extracted
