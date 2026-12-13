import re
from urllib.parse import urljoin
from typing import List, Optional
import httpx
from bs4 import BeautifulSoup
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class HTMLScraper(BaseATSAdapter):
    """
    Tier 3 HTML Scraper Fallback.
    Parses custom HTML career pages for job postings and application links.
    """

    JOB_LINK_REGEX = re.compile(
        r'/(?:jobs?|careers?|positions?|openings?|apply)/[a-zA-Z0-9\-_]+',
        re.IGNORECASE
    )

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
                links = soup.find_all("a", href=True)

                seen_urls = set()

                for link in links:
                    href = link["href"].strip()
                    title = link.get_text(strip=True)

                    if not title or len(title) < 4:
                        continue

                    # Filter candidate job links
                    if self.JOB_LINK_REGEX.search(href) or "gh_jid" in href or "lever-origin" in href:
                        full_job_url = urljoin(career_url, href)

                        if full_job_url in seen_urls:
                            continue
                        seen_urls.add(full_job_url)

                        # Exclude navigation/filter links
                        if any(x in title.lower() for x in ["view all", "next", "previous", "search", "filter"]):
                            continue

                        extracted.append(
                            ExtractedJob(
                                title=title,
                                job_url=full_job_url,
                                apply_url=full_job_url,
                                location=None,
                                is_remote="remote" in title.lower()
                            )
                        )
            except Exception as e:
                logger.error(f"HTMLScraper error on {career_url}: {str(e)}")

        return extracted
