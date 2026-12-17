"""Tier 1 REST API Adapter for SmartRecruiters ATS."""

from typing import List, Optional
import httpx
from bs4 import BeautifulSoup

from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class SmartRecruitersAdapter(BaseATSAdapter):
    """
    Extracts jobs from SmartRecruiters public postings API:
    https://api.smartrecruiters.com/v1/companies/{board_token}/postings
    """

    BASE_API = "https://api.smartrecruiters.com/v1/companies/{token}/postings"

    async def _fetch_description(self, client: httpx.AsyncClient, token: str, posting_id: str) -> str:
        try:
            r = await client.get(f"{self.BASE_API.format(token=token)}/{posting_id}", timeout=10.0)
            if r.status_code != 200:
                return ""
            sections = (r.json().get("jobAd") or {}).get("sections") or {}
            parts = []
            for sec in sections.values():
                if isinstance(sec, dict) and sec.get("text"):
                    parts.append(BeautifulSoup(str(sec["text"]), "html.parser").get_text(" ", strip=True))
            return "\n".join(parts)[:10000]
        except Exception:
            return ""

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        if not board_token:
            return []

        api_url = self.BASE_API.format(token=board_token)
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            try:
                resp = await client.get(api_url, params={"limit": 50, "country": "in"})
                items = resp.json().get("content", []) if resp.status_code == 200 else []
                if not items:
                    resp = await client.get(api_url, params={"limit": 50})
                    items = resp.json().get("content", []) if resp.status_code == 200 else []

                for idx, item in enumerate(items):
                    pid = str(item.get("id") or "").strip()
                    title = str(item.get("name") or "").strip()
                    if not pid or not title:
                        continue
                    loc_obj = item.get("location") or {}
                    loc_parts = [loc_obj.get("city"), loc_obj.get("region"), loc_obj.get("country")]
                    location = ", ".join(str(p).strip() for p in loc_parts if p)
                    is_remote = bool(loc_obj.get("remote")) or "remote" in location.lower()
                    job_url = f"https://jobs.smartrecruiters.com/{board_token}/{pid}"

                    raw_desc = ""
                    if idx < 15:
                        raw_desc = await self._fetch_description(client, board_token, pid)

                    dept = (item.get("department") or {}).get("label")
                    extracted.append(
                        ExtractedJob(
                            ats_job_id=pid,
                            title=title,
                            job_url=job_url,
                            apply_url=job_url,
                            location=location or None,
                            is_remote=is_remote,
                            raw_description=raw_desc or None,
                            department=dept,
                            posting_date=item.get("releasedDate"),
                        )
                    )
            except Exception as exc:
                logger.warning(f"SmartRecruiters API error for {board_token}: {exc}")

        return extracted
