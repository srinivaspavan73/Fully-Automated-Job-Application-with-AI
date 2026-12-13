import httpx
from typing import List, Optional
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class AshbyAdapter(BaseATSAdapter):
    """
    Tier 1 REST API Adapter for Ashby ATS.
    Endpoint: https://api.ashbyhq.com/posting-api/job-board/{board_token}
    """

    BASE_API_URL = "https://api.ashbyhq.com/posting-api/job-board/{token}"

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        if not board_token:
            logger.warning(f"AshbyAdapter requires board_token for {career_url}")
            return []

        api_url = self.BASE_API_URL.format(token=board_token)
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            try:
                response = await client.get(api_url)
                if response.status_code != 200:
                    logger.warning(f"Ashby API returned status {response.status_code} for token '{board_token}'")
                    return []

                data = response.json()
                postings = data.get("jobs", []) if isinstance(data, dict) else []

                for item in postings:
                    job_id = str(item.get("id"))
                    title = item.get("title", "").strip()
                    job_url = item.get("jobUrl") or f"https://jobs.ashbyhq.com/{board_token}/{job_id}"
                    apply_url = item.get("applyUrl") or f"{job_url}/application"

                    location = item.get("locationName")
                    is_remote = bool(item.get("isRemote") or (location and "remote" in location.lower()))
                    dept = item.get("departmentName")

                    if title and job_url:
                        extracted.append(
                            ExtractedJob(
                                ats_job_id=job_id,
                                title=title,
                                job_url=job_url,
                                apply_url=apply_url,
                                location=location,
                                is_remote=is_remote,
                                raw_description=item.get("descriptionHtml"),
                                department=dept,
                                employment_type=item.get("employmentType")
                            )
                        )
            except Exception as e:
                logger.error(f"Error fetching Ashby API for token '{board_token}': {str(e)}")

        return extracted
