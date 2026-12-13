import httpx
from typing import List, Optional
from urllib.parse import urlparse
from career_agent.adapters.base import BaseATSAdapter, ExtractedJob
from career_agent.core.logging import logger

class WorkdayAdapter(BaseATSAdapter):
    """
    Tier 1 REST & CXS API Adapter for Workday ATS.
    Endpoint: https://{host}/wday/cxs/{tenant}/{site}/jobs
    """

    def parse_workday_url(self, career_url: str) -> tuple[str, str, str]:
        """
        Parses host, tenant, and site_id from a Workday URL.
        Examples:
          https://cloudera.wd5.myworkdayjobs.com/en-US/external_career/jobs -> host: cloudera.wd5.myworkdayjobs.com, tenant: cloudera, site: external_career
          https://invesco.wd1.myworkdayjobs.com/en-GB/ivz/job/Hyderabad-Telangana/CA-Representative_R-14975/apply -> host: invesco.wd1.myworkdayjobs.com, tenant: invesco, site: ivz
        """
        parsed = urlparse(career_url)
        host = parsed.netloc
        tenant = host.split(".")[0]
        
        parts = [p for p in parsed.path.split("/") if p]
        site_id = "external"
        for p in parts:
            if p not in ("en-US", "en-GB", "job", "jobs", "apply", "useMyLastApplication") and not p.startswith("R-"):
                site_id = p
                break
                
        return host, tenant, site_id

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None, search_text: str = ""
    ) -> List[ExtractedJob]:
        host, tenant, site_id = self.parse_workday_url(career_url)
        api_url = f"https://{host}/wday/cxs/{tenant}/{site_id}/jobs"
        
        payload = {
            "appliedFacets": {},
            "limit": 20,
            "offset": 0,
            "searchText": search_text
        }
        
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }
        
        extracted: List[ExtractedJob] = []

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            try:
                response = await client.post(api_url, json=payload, headers=headers)
                if response.status_code == 200:
                    data = response.json()
                    job_postings = data.get("jobPostings", [])
                    
                    for item in job_postings:
                        title = item.get("title", "").strip()
                        job_path = item.get("externalPath", "")
                        job_url = f"https://{host}/en-US/{site_id}{job_path}" if job_path.startswith("/") else f"https://{host}/{job_path}"
                        apply_url = f"{job_url}/apply"
                        
                        bullets = item.get("bulletFields", [])
                        job_id = bullets[0] if bullets else (job_path.split("_")[-1] if "_" in job_path else None)
                        
                        location = item.get("locationsText", "")
                        is_remote = "remote" in location.lower() or "anywhere" in title.lower()
                        posting_date = item.get("postedOn", "")

                        if title and job_url:
                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=str(job_id) if job_id else None,
                                    title=title,
                                    job_url=job_url,
                                    apply_url=apply_url,
                                    location=location,
                                    is_remote=is_remote,
                                    posting_date=posting_date
                                )
                            )
                else:
                    logger.warning(f"Workday CXS API status {response.status_code} for {career_url} (API URL: {api_url})")
            except Exception as e:
                logger.warning(f"Workday CXS API exception for {career_url}: {e}")

        return extracted
