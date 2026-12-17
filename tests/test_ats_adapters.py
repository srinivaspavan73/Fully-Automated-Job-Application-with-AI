import pytest
import httpx
from career_agent.adapters.greenhouse import GreenhouseAdapter
from career_agent.adapters.lever import LeverAdapter
from career_agent.adapters.ashby import AshbyAdapter
from career_agent.adapters.smartrecruiters import SmartRecruitersAdapter
from career_agent.adapters.json_ld import JSONLDScraper
from career_agent.adapters.html_scraper import HTMLScraper

@pytest.mark.asyncio
async def test_greenhouse_adapter_mock(httpx_mock):
    httpx_mock.add_response(
        url="https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true",
        json={
            "jobs": [
                {
                    "id": 12345,
                    "title": "Senior Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/stripe/jobs/12345",
                    "location": {"name": "Remote, US"},
                    "content": "<p>Build global payment APIs</p>",
                    "departments": [{"name": "Engineering"}]
                }
            ]
        }
    )

    adapter = GreenhouseAdapter()
    jobs = await adapter.extract_jobs("https://boards.greenhouse.io/stripe", board_token="stripe")

    assert len(jobs) == 1
    assert jobs[0].ats_job_id == "12345"
    assert jobs[0].title == "Senior Backend Engineer"
    assert jobs[0].is_remote is True
    assert jobs[0].department == "Engineering"


@pytest.mark.asyncio
async def test_lever_adapter_mock(httpx_mock):
    httpx_mock.add_response(
        url="https://api.lever.co/v0/postings/netflix",
        json=[
            {
                "id": "lever-99",
                "text": "Full Stack Developer",
                "hostedUrl": "https://jobs.lever.co/netflix/lever-99",
                "applyUrl": "https://jobs.lever.co/netflix/lever-99/apply",
                "categories": {"location": "San Jose, CA", "team": "Product"},
                "descriptionPlain": "Develop streaming interfaces"
            }
        ]
    )

    adapter = LeverAdapter()
    jobs = await adapter.extract_jobs("https://jobs.lever.co/netflix", board_token="netflix")

    assert len(jobs) == 1
    assert jobs[0].ats_job_id == "lever-99"
    assert jobs[0].title == "Full Stack Developer"
    assert jobs[0].department == "Product"


@pytest.mark.asyncio
async def test_ashby_adapter_mock(httpx_mock):
    httpx_mock.add_response(
        url="https://api.ashbyhq.com/posting-api/job-board/figma",
        json={
            "jobs": [
                {
                    "id": "ashby-001",
                    "title": "Infrastructure Engineer",
                    "jobUrl": "https://jobs.ashbyhq.com/figma/ashby-001",
                    "locationName": "San Francisco, CA",
                    "isRemote": False,
                    "descriptionHtml": "<p>Manage cloud servers</p>"
                }
            ]
        }
    )

    adapter = AshbyAdapter()
    jobs = await adapter.extract_jobs("https://jobs.ashbyhq.com/figma", board_token="figma")

    assert len(jobs) == 1
    assert jobs[0].ats_job_id == "ashby-001"
    assert jobs[0].title == "Infrastructure Engineer"


@pytest.mark.asyncio
async def test_smartrecruiters_adapter_mock(httpx_mock):
    httpx_mock.add_response(
        url="https://api.smartrecruiters.com/v1/companies/WesternDigital/postings?limit=50&country=in",
        json={
            "content": [
                {
                    "id": "sr-100",
                    "name": "Software Engineer - Python",
                    "location": {"city": "Bengaluru", "country": "IN", "remote": False},
                    "department": {"label": "Engineering"},
                    "releasedDate": "2026-12-10T00:00:00Z",
                }
            ]
        },
    )
    httpx_mock.add_response(
        url="https://api.smartrecruiters.com/v1/companies/WesternDigital/postings/sr-100",
        json={"jobAd": {"sections": {"jobDescription": {"text": "<p>0-2 years Python experience</p>"}}}},
    )

    adapter = SmartRecruitersAdapter()
    jobs = await adapter.extract_jobs("https://jobs.smartrecruiters.com/WesternDigital", board_token="WesternDigital")
    assert len(jobs) == 1
    assert jobs[0].ats_job_id == "sr-100"
    assert "Bengaluru" in (jobs[0].location or "")
    assert "0-2 years" in (jobs[0].raw_description or "")


@pytest.mark.asyncio
async def test_json_ld_scraper_mock(httpx_mock):
    mock_html = """
    <html>
      <head>
        <script type="application/ld+json">
        {
          "@type": "JobPosting",
          "title": "Python Specialist",
          "url": "https://acme.com/jobs/python-spec",
          "description": "Write clean Python code",
          "jobLocation": {
            "address": {
              "addressLocality": "Hyderabad",
              "addressCountry": "India"
            }
          }
        }
        </script>
      </head>
    </html>
    """
    httpx_mock.add_response(url="https://acme.com/careers", text=mock_html)

    scraper = JSONLDScraper()
    jobs = await scraper.extract_jobs("https://acme.com/careers")

    assert len(jobs) == 1
    assert jobs[0].title == "Python Specialist"
    assert jobs[0].job_url == "https://acme.com/jobs/python-spec"
    assert jobs[0].location == "Hyderabad, India"


@pytest.mark.asyncio
async def test_html_scraper_mock(httpx_mock):
    mock_html = """
    <html>
      <body>
        <a href="/jobs/devops-lead">DevOps Lead Engineer</a>
        <a href="/careers/frontend-dev">Frontend Developer (Remote)</a>
        <a href="/careers/why-virtusa">Join us</a>
        <a href="/careers/open-positions/">See open positions</a>
        <a href="https://careers.example.icims.com/jobs/search?ss=1">VIEW OPEN POSITIONS</a>
      </body>
    </html>
    """
    httpx_mock.add_response(url="https://companyx.com/careers", text=mock_html)

    scraper = HTMLScraper()
    jobs = await scraper.extract_jobs("https://companyx.com/careers")

    assert len(jobs) == 2
    titles = [j.title for j in jobs]
    assert "DevOps Lead Engineer" in titles
    assert "Frontend Developer (Remote)" in titles


@pytest.mark.asyncio
async def test_workday_adapter_mock(httpx_mock):
    from career_agent.adapters.workday import WorkdayAdapter

    httpx_mock.add_response(
        url="https://cloudera.wd5.myworkdayjobs.com/wday/cxs/cloudera/external_career/jobs",
        json={
            "jobPostings": [
                {
                    "title": "Senior Data Engineer",
                    "externalPath": "/job/Hungary--Budapest/Senior-Data-Engineer_260684",
                    "locationsText": "Hungary > Budapest",
                    "bulletFields": ["260684"],
                    "postedOn": "Posted 2 Days Ago"
                }
            ]
        }
    )

    adapter = WorkdayAdapter()
    jobs = await adapter.extract_jobs("https://cloudera.wd5.myworkdayjobs.com/en-US/external_career/jobs", search_text="Data")

    assert len(jobs) == 1
    assert jobs[0].ats_job_id == "260684"
    assert jobs[0].title == "Senior Data Engineer"
    assert jobs[0].location == "Hungary > Budapest"
    assert jobs[0].apply_url == "https://cloudera.wd5.myworkdayjobs.com/en-US/external_career/job/Hungary--Budapest/Senior-Data-Engineer_260684/apply"


@pytest.mark.asyncio
async def test_workday_resolves_ambiguous_multi_location_and_eightfold_and_html_loc(httpx_mock):
    from career_agent.adapters.workday import WorkdayAdapter
    from career_agent.adapters.eightfold import EightfoldAdapter

    # Workday "2 Locations" triggers detail fetch resolving additionalLocations -> Hyderabad
    httpx_mock.add_response(
        url="https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/jobs",
        json={
            "total": 1,
            "jobPostings": [
                {
                    "title": "Software Engineer I",
                    "externalPath": "/job/Remote/SWE_100",
                    "locationsText": "2 Locations",
                    "bulletFields": ["100"],
                }
            ],
        },
    )
    httpx_mock.add_response(
        url="https://acme.wd5.myworkdayjobs.com/wday/cxs/acme/Careers/job/Remote/SWE_100",
        json={
            "jobPostingInfo": {
                "jobDescription": "<p>0-2 years Python backend role</p>",
                "location": "London",
                "additionalLocations": ["Hyderabad"],
                "country": {"descriptor": "India"},
            }
        },
    )

    wd = WorkdayAdapter()
    wd_jobs = await wd.extract_jobs("https://acme.wd5.myworkdayjobs.com/en-US/Careers/jobs", search_text="India")
    assert len(wd_jobs) == 1
    assert "Hyderabad" in (wd_jobs[0].location or "")
    assert "India" in (wd_jobs[0].location or "")

    # Eightfold /api/pcsx/search & detail fetch
    httpx_mock.add_response(
        url="https://careers.qualcomm.com/api/pcsx/search?domain=qualcomm.com&start=0&location=India",
        json={
            "data": {
                "count": 1,
                "positions": [
                    {
                        "id": 99001,
                        "atsJobId": "3098001",
                        "name": "Software Engineer",
                        "locations": ["Hyderabad, Telangana, India"],
                        "workLocationOption": "onsite",
                        "department": "Engineering",
                        "positionUrl": "/careers/job/99001",
                    }
                ],
            }
        },
    )
    httpx_mock.add_response(
        url="https://careers.qualcomm.com/api/pcsx/position_details?position_id=99001&domain=qualcomm.com",
        json={"data": {"jobDescription": "<p>Build 5G & AI firmware using Python and C++.</p>"}},
    )
    ef = EightfoldAdapter()
    ef_jobs = await ef.extract_jobs("https://careers.qualcomm.com/careers", board_token="qualcomm.com")
    assert len(ef_jobs) == 1
    assert ef_jobs[0].ats_job_id == "3098001"
    assert "Hyderabad" in (ef_jobs[0].location or "")
    assert "Python" in (ef_jobs[0].raw_description or "")

    # HTMLScraper card location inference
    html = """
    <div class="job-card">
      <a href="/jobs/ai-dev-42">Associate AI Developer</a>
      <span class="job-location">Bengaluru, India</span>
    </div>
    """
    httpx_mock.add_response(url="https://acme-html.com/careers", text=html)
    html_jobs = await HTMLScraper().extract_jobs("https://acme-html.com/careers")
    assert len(html_jobs) == 1
    assert html_jobs[0].location == "Bengaluru, India"


@pytest.mark.asyncio
async def test_phenom_icims_nextjs_and_detector_fixes(httpx_mock):
    from career_agent.adapters.phenom import PhenomAdapter
    from career_agent.adapters.icims import ICIMSAdapter
    from career_agent.services.ats_detector import ATSDetector

    # 1. PhenomPeople phApp.ddo extraction + detail fetch
    phenom_search_html = """
    <html><script>phApp.ddo = {"eagerLoadRefineSearch":{"data":{"jobs":[
      {"jobId":"P-125472","title":"Software Engineer","location":"Bengaluru, Karnataka, India","country":"India"}
    ]}}};</script></html>
    """
    phenom_empty_html = '<html><script>phApp.ddo = {"eagerLoadRefineSearch":{"data":{"jobs":[]}}};</script></html>'
    phenom_detail_html = """
    <html><script>phApp.ddo = {"jobDetail":{"data":{"job":{"description":"<p>Python, RAG, LLM, Agentic AI engineer.</p>"}}}};</script></html>
    """
    httpx_mock.add_response(
        url="https://careers.quest-global.com/global/en/search-results?keywords=Software+Engineer&from=0",
        text=phenom_search_html,
    )
    httpx_mock.add_response(
        url="https://careers.quest-global.com/global/en/job/P-125472",
        text=phenom_detail_html,
    )
    httpx_mock.add_response(
        url="https://careers.quest-global.com/global/en/search-results?keywords=Software+Engineer&from=10",
        text=phenom_empty_html,
    )
    ph_jobs = await PhenomAdapter().extract_jobs(
        "https://careers.quest-global.com/global/en", keywords=("Software Engineer",)
    )
    assert len(ph_jobs) == 1
    assert ph_jobs[0].ats_job_id == "P-125472"
    assert "Bengaluru" in (ph_jobs[0].location or "")
    assert "RAG" in (ph_jobs[0].raw_description or "")

    # 2. iCIMS iframe search + detail fetch (skips /jobs/intro nav link)
    icims_search_html = """
    <html><body>
      <a href="/jobs/intro?in_iframe=1">Welcome page</a>
      <a href="/jobs/4197/associate-developer-agentic-ai/job?in_iframe=1">Job Title Associate Developer, Agentic AI</a>
    </body></html>
    """
    icims_detail_html = "<html><body><div>Job Locations IN-Hyderabad Requirements: 1-2 years Python FastAPI LLM</div></body></html>"
    httpx_mock.add_response(url="https://incareers-jaggaer.icims.com/jobs/search?pr=0&in_iframe=1", text=icims_search_html)
    httpx_mock.add_response(url="https://incareers-jaggaer.icims.com/jobs/4197/associate-developer-agentic-ai/job?in_iframe=1", text=icims_detail_html)
    httpx_mock.add_response(url="https://incareers-jaggaer.icims.com/jobs/search?pr=1&in_iframe=1", text="<html><body></body></html>")
    ic_jobs = await ICIMSAdapter().extract_jobs("https://incareers-jaggaer.icims.com/jobs/")
    assert len(ic_jobs) == 1
    assert ic_jobs[0].title == "Associate Developer, Agentic AI"
    assert "Hyderabad" in (ic_jobs[0].location or "")

    # 3. JSONLDScraper follows "See Open Roles" -> /careers/job-listings/ & parses __NEXT_DATA__
    httpx_mock.add_response(url="https://www.seismic.com/careers/", text='<a href="/careers/job-listings/">See Open Roles</a>')
    httpx_mock.add_response(
        url="https://www.seismic.com/careers/job-listings/",
        text='<script id="__NEXT_DATA__" type="application/json">{"props":{"jobs":[{"id":4000,"jobPortalId":206,"jobtitle":"Software Engineer I - AI","formattedLocation":"Hyderabad","overview":"<p>0-2 years Python RAG</p>"}]}}</script>',
    )
    nx_jobs = await JSONLDScraper().extract_jobs("https://www.seismic.com/careers/")
    assert len(nx_jobs) == 1
    assert nx_jobs[0].title == "Software Engineer I - AI"
    assert nx_jobs[0].location == "Hyderabad"
    assert "0-2 years" in (nx_jobs[0].raw_description or "")

    # 4. Loose "wday" string in custom portal does NOT falsely classify as WORKDAY
    httpx_mock.add_response(url="https://custom-bank.example/careers", text="<html><body data-tag='wday_banner'>Search jobs</body></html>")
    det_custom = await ATSDetector.detect_from_html("https://custom-bank.example/careers")
    assert det_custom.ats_platform == "CUSTOM"

    # 5. JobsSearchServletAdapter resolves "Multiple Locations" + country="India" and fetches static JD
    from career_agent.adapters.jobs_servlet import JobsSearchServletAdapter
    boa_item = {
        "postingTitle": "Software Engineer",
        "location": "Multiple Locations",
        "country": "India",
        "city": "Mumbai",
        "jobRequisitionId": "26045561",
        "jcrURL": "/en-us/job-detail/26045561/software-engineer",
        "yearsOfExperience": "N/A",
        "postedDate": "12/12/2026",
    }
    for term in JobsSearchServletAdapter.SEARCH_TERMS:
        httpx_mock.add_response(
            url=f"https://careers.bankofamerica.com/services/jobssearchservlet?start=0&rows=100&search=jobsByKeyword&term={term.replace(' ', '+')}",
            json={"jobsList": [boa_item] if term == "India" else []},
        )
    httpx_mock.add_response(
        url="https://careers.bankofamerica.com/en-us/job-detail/26045561/software-engineer",
        text="<html><body><div>Job Description: Build Python APIs in Mumbai.</div></body></html>",
    )
    boa_jobs = await JobsSearchServletAdapter().extract_jobs("https://careers.bankofamerica.com/en-us/job-search")
    assert len(boa_jobs) == 1
    assert "India" in (boa_jobs[0].location or "")
    assert "Mumbai" in (boa_jobs[0].location or "")
    assert "Python" in (boa_jobs[0].raw_description or "")

