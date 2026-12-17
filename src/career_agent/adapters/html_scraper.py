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

    NON_JOB_PATH_KEYWORDS = (
        "/life-at-", "/benefits", "/culture", "/work-culture", "/why-",
        "/diversity", "/inclusion", "/alumni", "/saved-jobs", "/locations",
        "/pro-tips", "/support/", "/employment-statements", "/explore-careers/",
        "/working-here", "/work-environment", "/about", "/privacy", "/terms",
        "/our-commitment", "/accommodations", "/protect-yourself", "/fraud",
        "/jobs/search", "/open-positions", "/job-search", "/career-search",
        "/our-business-functions", "/meet-", "/thrive-", "/community-of-",
        "/campus-careers", "/career-readiness", "/india-employment-candidates",
        "/early-careers", "/experienced-hires",
        "/job-listings", "/jobs/intro", "/login",
    )
    NON_JOB_TITLES = {
        "view all", "next", "previous", "search", "filter", "click here",
        "benefits", "culture", "alumni", "saved jobs", "using ai",
        "hiring journey", "pro tips", "career areas", "work and impact",
        "learn more", "read more", "join us", "locations", "united states",
        "open positions", "see open positions", "view open positions",
        "see open roles", "open roles", "view open roles", "current openings",
        "job listings", "welcome page", "log back in", "log back in!",
        "search jobs", "for current employees", "careers", "jobs", "apply now",
        "career search", "our business functions", "know more", "load more",
        "campus careers", "india employment candidates",
    }
    NON_JOB_TITLE_SUBSTRINGS = (
        "view all", "next", "previous", "search jobs", "filter",
        "explore life at", "learn more about", "protect yourself",
        "accommodations for", "current employees", "open positions",
        "see open roles", "view open roles", "returning candidate",
        "careers in ",
    )

    @classmethod
    def is_non_job_link(cls, title: str, url: str) -> bool:
        """Returns True if a link looks like marketing/navigation/search chrome rather than a real job posting."""
        title_lower = (title or "").strip().lower()
        url_lower = (url or "").strip().lower()
        if not title_lower or len(title_lower) < 4:
            return True
        if title_lower in cls.NON_JOB_TITLES:
            return True
        if any(sub in title_lower for sub in cls.NON_JOB_TITLE_SUBSTRINGS):
            return True
        if any(path_kw in url_lower for path_kw in cls.NON_JOB_PATH_KEYWORDS):
            return True
        return False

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
                    if self.JOB_LINK_REGEX.search(href) or "gh_jid" in href or "lever-origin" in href or "jobdetails" in href:
                        full_job_url = urljoin(career_url, href)

                        if full_job_url in seen_urls:
                            continue
                        seen_urls.add(full_job_url)

                        if self.is_non_job_link(title, full_job_url):
                            continue

                        inferred_loc = self._extract_card_location(link)
                        extracted.append(
                            ExtractedJob(
                                title=title,
                                job_url=full_job_url,
                                apply_url=full_job_url,
                                location=inferred_loc,
                                is_remote="remote" in title.lower() or (bool(inferred_loc) and "remote" in inferred_loc.lower())
                            )
                        )
            except Exception as e:
                logger.error(f"HTMLScraper error on {career_url}: {str(e)}")

        return extracted

    @staticmethod
    def _extract_card_location(link_tag) -> Optional[str]:
        """Inspect nearby sibling/parent container text or location attributes for a concise location hint."""
        parent = link_tag.parent
        for _ in range(3):
            if parent is None:
                break
            loc_el = parent.find(attrs={"class": re.compile(r"loc|city|place|region|country", re.IGNORECASE)})
            if loc_el and loc_el is not link_tag:
                txt = loc_el.get_text(" ", strip=True)
                if 2 <= len(txt) <= 80:
                    return txt
            container_text = parent.get_text(" | ", strip=True)
            if container_text and len(container_text) <= 280:
                m = re.search(
                    r"\b(India|Hyderabad|Bengaluru|Bangalore|Chennai|Pune|Mumbai|Gurugram|Gurgaon|Noida|New Delhi|Kolkata|Kochi|Remote)\b",
                    container_text,
                    re.IGNORECASE,
                )
                if m:
                    return m.group(1)
            parent = parent.parent
        return None
