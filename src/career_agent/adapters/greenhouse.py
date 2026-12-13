import httpx
from typing import List, Optional
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger


class GreenhouseAdapter(BaseATSAdapter):
    """
    Tier 1 REST API Adapter for Greenhouse ATS.
    Endpoint: https://boards-api.greenhouse.io/v1/boards/{board_token}/jobs?content=true
    """

    BASE_API_URL = "https://boards-api.greenhouse.io/v1/boards/{token}/jobs?content=true"

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None
    ) -> List[ExtractedJob]:
        if not board_token:
            logger.warning(f"GreenhouseAdapter requires board_token for {career_url}")
            return []

        api_url = self.BASE_API_URL.format(token=board_token)
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=15.0, follow_redirects=True) as client:
            try:
                response = await client.get(api_url)
                if response.status_code != 200:
                    logger.warning(f"Greenhouse API returned status {response.status_code} for token '{board_token}'")
                    return []

                data = response.json()
                jobs = data.get("jobs", [])

                for item in jobs:
                    job_id = str(item.get("id"))
                    title = item.get("title", "").strip()
                    job_url = item.get("absolute_url", career_url)
                    apply_url = f"{job_url}#app" if "#" not in job_url else job_url

                    loc_dict = item.get("location", {})
                    loc_name = loc_dict.get("name") if isinstance(loc_dict, dict) else str(loc_dict)
                    is_remote = bool(loc_name and "remote" in loc_name.lower())

                    # Department
                    dept_name = None
                    depts = item.get("departments", [])
                    if depts and isinstance(depts, list):
                        dept_name = depts[0].get("name")

                    content_html = item.get("content", "")

                    if title and job_url:
                        extracted.append(
                            ExtractedJob(
                                ats_job_id=job_id,
                                title=title,
                                job_url=job_url,
                                apply_url=apply_url,
                                location=loc_name,
                                is_remote=is_remote,
                                raw_description=content_html,
                                department=dept_name,
                                posting_date=item.get("updated_at")
                            )
                        )
            except Exception as e:
                logger.error(f"Error fetching Greenhouse API for token '{board_token}': {str(e)}")

        return extracted
