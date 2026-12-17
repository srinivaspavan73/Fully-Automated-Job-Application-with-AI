"""Tier 1 Adapter for iCIMS Career Portals (`*.icims.com/jobs/search?in_iframe=1`)."""

import re
from typing import List, Optional
from urllib.parse import urljoin, urlparse

import httpx
from bs4 import BeautifulSoup

from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class ICIMSAdapter(BaseATSAdapter):
    """Extracts open roles and full descriptions from iCIMS iframe search & job detail pages."""

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        parsed = urlparse(career_url or "")
        if not parsed.scheme or not parsed.netloc:
            return []
        origin = f"{parsed.scheme}://{parsed.netloc}"
        headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }
        extracted: List[ExtractedJob] = []
        seen_urls: set[str] = set()
        desc_fetched = 0

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            for page_idx in range(5):
                try:
                    resp = await client.get(f"{origin}/jobs/search", params={"pr": page_idx, "in_iframe": 1})
                    if resp.status_code != 200:
                        break
                    soup = BeautifulSoup(resp.text, "html.parser")
                    anchors = soup.find_all("a", href=True)
                    page_added = 0
                    for a in anchors:
                        href = (a.get("href") or "").strip()
                        if "/jobs/" not in href or "/job" not in href or any(skip in href.lower() for skip in ("/jobs/intro", "/jobs/search", "/login")):
                            continue
                        clean_url = urljoin(origin, href).split("?")[0]
                        if clean_url in seen_urls:
                            continue
                        seen_urls.add(clean_url)

                        raw_title = a.get_text(" ", strip=True)
                        title = re.sub(r"^Job Title\s*", "", raw_title, flags=re.IGNORECASE).strip()
                        if not title or len(title) < 3:
                            continue
                        page_added += 1

                        jid_m = re.search(r"/jobs/(\d+)/", clean_url)
                        ats_id = jid_m.group(1) if jid_m else None
                        detail_url = f"{clean_url}?in_iframe=1"

                        # Infer location from card text first
                        card = a.parent.parent if a.parent and a.parent.parent else a.parent
                        card_txt = card.get_text(" ", strip=True) if card else ""
                        inferred_loc = None
                        loc_m = re.search(
                            r"\b(IN-[A-Za-z]+|India|Hyderabad|Bengaluru|Bangalore|Pune|Chennai|Mumbai|Noida|Gurugram|Gurgaon|Remote)\b",
                            card_txt,
                            re.IGNORECASE,
                        )
                        if loc_m:
                            inferred_loc = loc_m.group(1)

                        raw_desc = ""
                        is_non_senior = not any(
                            sr in title.lower()
                            for sr in ("senior", "sr.", "staff", "principal", "lead", "director", "manager", "vp", "intern")
                        )
                        if desc_fetched < 30 and is_non_senior:
                            try:
                                dr = await client.get(detail_url, timeout=12.0)
                                if dr.status_code == 200:
                                    ds = BeautifulSoup(dr.text, "html.parser")
                                    raw_desc = ds.get_text(" ", strip=True)[:10000]
                                    if not inferred_loc:
                                        dloc_m = re.search(
                                            r"\b(IN-[A-Za-z]+|Hyderabad|Bengaluru|Bangalore|Pune|Chennai|Mumbai|Noida|Gurugram|Gurgaon|India)\b",
                                            raw_desc[:1800],
                                            re.IGNORECASE,
                                        )
                                        if dloc_m:
                                            inferred_loc = f"{dloc_m.group(1)}, India"
                                desc_fetched += 1
                            except Exception:
                                pass

                        if inferred_loc and inferred_loc.upper().startswith("IN-"):
                            inferred_loc = f"{inferred_loc[3:]}, India"

                        extracted.append(
                            ExtractedJob(
                                ats_job_id=ats_id,
                                title=title,
                                job_url=clean_url,
                                apply_url=detail_url,
                                location=inferred_loc,
                                is_remote=bool(inferred_loc and "remote" in inferred_loc.lower()) or "remote" in title.lower(),
                                raw_description=raw_desc or None,
                            )
                        )
                    if page_added == 0:
                        break
                except Exception as exc:
                    logger.warning(f"ICIMSAdapter error on {origin} page={page_idx}: {exc}")
                    break

        return extracted
