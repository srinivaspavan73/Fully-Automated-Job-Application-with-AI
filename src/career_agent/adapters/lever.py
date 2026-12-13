import httpx
from typing import List, Optional
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class LeverAdapter(BaseATSAdapter):
    """
    Tier 1 REST API Adapter for Lever ATS.
    Endpoint: https://api.lever.co/v0/postings/{board_token}
    """

    BASE_API_URL = "https://api.lever.co/v0/postings/{token}"

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        if not board_token:
            logger.warning(f"LeverAdapter requires board_token for {career_url}")
            return []

        api_url = self.BASE_API_URL.format(token=board_token)
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            try:
                response = await client.get(api_url)
                if response.status_code != 200:
                    logger.warning(f"Lever API returned status {response.status_code} for token '{board_token}'")
                    return []

                postings = response.json()
                if not isinstance(postings, list):
                    return []

                for item in postings:
                    job_id = str(item.get("id"))
                    title = item.get("text", "").strip()
                    job_url = item.get("hostedUrl", career_url)
                    apply_url = item.get("applyUrl", f"{job_url}/apply")

                    cats = item.get("categories", {})
                    location = cats.get("location") if isinstance(cats, dict) else None
                    team = cats.get("team") if isinstance(cats, dict) else None
                    commitment = cats.get("commitment") if isinstance(cats, dict) else None
                    is_remote = bool(location and "remote" in location.lower())

                    desc = item.get("descriptionPlain") or item.get("description", "")

                    if title and job_url:
                        extracted.append(
                            ExtractedJob(
                                ats_job_id=job_id,
                                title=title,
                                job_url=job_url,
                                apply_url=apply_url,
                                location=location,
                                is_remote=is_remote,
                                raw_description=desc,
                                department=team,
                                employment_type=commitment,
                                posting_date=str(item.get("createdAt"))
                            )
                        )
            except Exception as e:
                logger.error(f"Error fetching Lever API for token '{board_token}': {str(e)}")

        return extracted
