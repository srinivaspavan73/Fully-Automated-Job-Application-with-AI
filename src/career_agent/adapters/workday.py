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

    async def _fetch_job_details(
        self, client: httpx.AsyncClient, host: str, tenant: str, site_id: str, job_path: str, headers: dict
    ) -> tuple[str, list[str], str]:
        try:
            detail_path = job_path if job_path.startswith("/") else f"/{job_path}"
            detail_url = f"https://{host}/wday/cxs/{tenant}/{site_id}{detail_path}"
            r = await client.get(detail_url, headers=headers, timeout=10.0)
            if r.status_code != 200:
                return "", [], ""
            info = (r.json().get("jobPostingInfo") or {})
            html_desc = str(info.get("jobDescription") or "")
            desc_text = ""
            if html_desc:
                from bs4 import BeautifulSoup
                desc_text = BeautifulSoup(html_desc, "html.parser").get_text(" ", strip=True)[:10000]
            add_locs = [
                str(loc).strip()
                for loc in (info.get("additionalLocations") or [])
                if str(loc).strip()
            ]
            primary_loc = str(info.get("location") or "").strip()
            if primary_loc and primary_loc not in add_locs:
                add_locs.insert(0, primary_loc)
            country_obj = info.get("country") or {}
            country_name = str(country_obj.get("descriptor") or "").strip() if isinstance(country_obj, dict) else ""
            return desc_text, add_locs, country_name
        except Exception:
            return "", [], ""

    async def extract_jobs(
        self, career_url: str, board_token: Optional[str] = None, search_text: str = ""
    ) -> List[ExtractedJob]:
        host, tenant, site_id = self.parse_workday_url(career_url)
        api_url = f"https://{host}/wday/cxs/{tenant}/{site_id}/jobs"

        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
        }

        extracted: List[ExtractedJob] = []
        seen_paths: set[str] = set()
        # Query "India" first (paginated), then targeted tech searches if total India jobs > 100,
        # falling back to "" only if no India results exist.
        search_queries = [search_text] if search_text else ["India"]
        desc_fetched = 0

        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            idx = 0
            while idx < len(search_queries):
                query = search_queries[idx]
                idx += 1
                offset = 0
                page_limit = 20
                max_pages_for_query = 5  # Up to 100 postings per query

                for _page in range(max_pages_for_query):
                    payload = {
                        "appliedFacets": {},
                        "limit": page_limit,
                        "offset": offset,
                        "searchText": query,
                    }
                    try:
                        response = await client.post(api_url, json=payload, headers=headers)
                        if response.status_code != 200:
                            logger.warning(f"Workday CXS API status {response.status_code} for {career_url} (API URL: {api_url})")
                            break

                        data = response.json()
                        total = int(data.get("total") or 0)
                        job_postings = data.get("jobPostings", [])
                        if not job_postings:
                            break

                        # On large global tenants (>100 India matches), also search India tech roles specifically
                        if not search_text and query == "India" and offset == 0 and total > 100:
                            for extra_q in ("India Software", "India AI", "India Data", "India Python"):
                                if extra_q not in search_queries:
                                    search_queries.append(extra_q)

                        for item in job_postings:
                            title = item.get("title", "").strip()
                            job_path = item.get("externalPath", "")
                            if not title or not job_path or job_path in seen_paths:
                                continue
                            seen_paths.add(job_path)

                            job_url = f"https://{host}/en-US/{site_id}{job_path}" if job_path.startswith("/") else f"https://{host}/{job_path}"
                            apply_url = f"{job_url}/apply"

                            bullets = item.get("bulletFields", [])
                            job_id = bullets[0] if bullets else (job_path.split("_")[-1] if "_" in job_path else None)

                            location = (item.get("locationsText") or "").strip()
                            posting_date = item.get("postedOn", "")

                            import re
                            is_ambiguous_multi_loc = bool(re.match(r"^\d+\s+locations?$", location, re.IGNORECASE)) or not location
                            is_non_senior = not any(
                                sr in title.lower()
                                for sr in ("senior", "sr.", "staff", "principal", "lead", "director", "manager", "vice president", "intern")
                            )

                            raw_desc = ""
                            if (desc_fetched < 50 and is_non_senior) or is_ambiguous_multi_loc:
                                raw_desc, detail_locs, country_name = await self._fetch_job_details(
                                    client, host, tenant, site_id, job_path, headers
                                )
                                desc_fetched += 1
                                if is_ambiguous_multi_loc:
                                    parts = list(detail_locs)
                                    if country_name and country_name not in " | ".join(parts):
                                        parts.append(country_name)
                                    if parts:
                                        location = " | ".join(parts[:8])

                            is_remote = "remote" in location.lower() or "anywhere" in title.lower()

                            extracted.append(
                                ExtractedJob(
                                    ats_job_id=str(job_id) if job_id else None,
                                    title=title,
                                    job_url=job_url,
                                    apply_url=apply_url,
                                    location=location,
                                    is_remote=is_remote,
                                    raw_description=raw_desc or None,
                                    posting_date=posting_date,
                                )
                            )

                        offset += len(job_postings)
                        if offset >= total or len(job_postings) < page_limit:
                            break
                    except Exception as e:
                        logger.warning(f"Workday CXS API exception for {career_url}: {e}")
                        break

                if not search_text and query == "India" and not extracted and "" not in search_queries:
                    search_queries.append("")

        return extracted
