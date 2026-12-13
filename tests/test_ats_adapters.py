import pytest
import httpx
from career_agent.adapters.greenhouse import GreenhouseAdapter
from career_agent.adapters.lever import LeverAdapter
from career_agent.adapters.ashby import AshbyAdapter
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

