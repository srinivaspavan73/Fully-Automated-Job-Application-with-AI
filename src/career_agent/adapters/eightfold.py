"""Tier 1 REST API Adapter for Eightfold AI Career Portals (e.g. Qualcomm, Amex)."""

from datetime import datetime, timezone
from typing import List, Optional
from urllib.parse import urlparse

import httpx
from bs4 import BeautifulSoup

from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


def derive_eightfold_domain(career_url: str, board_token: Optional[str] = None) -> str:
    """Resolve the Eightfold `domain=` parameter (e.g. 'qualcomm.com') from token or URL."""
    if board_token and "." in board_token:
        return board_token.strip().lower()
    parsed = urlparse(career_url or "")
    host = parsed.netloc.lower()
    if host.endswith(".eightfold.ai"):
        tenant = host.split(".")[0]
        return f"{tenant}.com"
    for prefix in ("careers.", "jobs.", "www."):
        if host.startswith(prefix):
            host = host[len(prefix):]
    return host or (board_token or "")


class EightfoldAdapter(BaseATSAdapter):
    """
    Extracts jobs from Eightfold AI `/api/pcsx/search` and `/api/pcsx/position_details` endpoints.
    """

    async def _fetch_description(
        self, client: httpx.AsyncClient, origin: str, position_id: str, domain: str
    ) -> str:
        try:
            r = await client.get(
                f"{origin}/api/pcsx/position_details",
                params={"position_id": position_id, "domain": domain},
                timeout=10.0,
            )
            if r.status_code != 200:
                return ""
            html_desc = str(((r.json().get("data") or {}).get("jobDescription")) or "")
            if not html_desc:
                return ""
            return BeautifulSoup(html_desc, "html.parser").get_text(" ", strip=True)[:10000]
        except Exception:
            return ""

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        parsed = urlparse(career_url)
        if not parsed.scheme or not parsed.netloc:
            return []
        origin = f"{parsed.scheme}://{parsed.netloc}"
        domain = derive_eightfold_domain(career_url, board_token)
        if not domain:
            return []

        search_url = f"{origin}/api/pcsx/search"
        headers = {
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36",
        }
        extracted: List[ExtractedJob] = []
        seen_ids: set[str] = set()
        desc_fetched = 0

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True, headers=headers) as client:
            for loc_filter in ("India", None):
                start = 0
                for _page in range(5):  # Up to 50 positions per pass
                    params = {"domain": domain, "start": start}
                    if loc_filter:
                        params["location"] = loc_filter
                    try:
                        resp = await client.get(search_url, params=params)
                        if resp.status_code != 200:
                            break
                        data = (resp.json() or {}).get("data") or {}
                        positions = data.get("positions") or []
                        if not positions:
                            break

                        for item in positions:
                            pos_id = str(item.get("id") or "").strip()
                            title = str(item.get("name") or "").strip()
                            if not pos_id or not title or pos_id in seen_ids:
                                continue
                            seen_ids.add(pos_id)

                            raw_locs = item.get("locations") or item.get("standardizedLocations") or []
                            if isinstance(raw_locs, list):
                                location = " | ".join(str(x).strip() for x in raw_locs if str(x).strip())
                            else:
                                location = str(raw_locs or "").strip()

                            work_opt = str(item.get("workLocationOption") or "").lower()
                            is_remote = "remote" in work_opt or "remote" in location.lower()

                            pos_path = str(item.get("positionUrl") or f"/careers/job/{pos_id}")
                            job_url = pos_path if pos_path.startswith("http") else f"{origin}{pos_path}"

                            raw_desc = ""
                            if desc_fetched < 25 and not any(
                                sr in title.lower()
                                for sr in ("senior", "sr.", "staff", "principal", "lead", "director", "manager", "vp", "intern")
                            ):
                                raw_desc = await self._fetch_description(client, origin, pos_id, domain)
                                desc_fetched += 1

                            posted_ts = item.get("postedTs")
                            posting_date = None
                            if isinstance(posted_ts, (int, float)) and posted_ts > 0:
                                posting_date = datetime.fromtimestamp(posted_ts, tz=timezone.utc).strftime("%Y-%m-%d")

                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=str(item.get("atsJobId") or item.get("displayJobId") or pos_id),
                                    title=title,
                                    job_url=job_url,
                                    apply_url=job_url,
                                    location=location or None,
                                    is_remote=is_remote,
                                    raw_description=raw_desc or None,
                                    department=item.get("department"),
                                    posting_date=posting_date,
                                )
                            )

                        total_count = int(data.get("count") or 0)
                        start += len(positions)
                        if start >= total_count:
                            break
                    except Exception as exc:
                        logger.warning(f"Eightfold API exception for {career_url}: {exc}")
                        break

                if extracted:
                    break

        return extracted
