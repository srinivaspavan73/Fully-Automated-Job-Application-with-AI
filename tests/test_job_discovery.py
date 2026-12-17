import pytest
from sqlalchemy.orm import Session
from career_agent.db.models import Company, PortalCapability, JobPosting
from career_agent.services.job_discovery import JobDiscoveryService

@pytest.mark.asyncio
async def test_job_discovery_and_deduplication(db_session: Session, httpx_mock):
    # Setup company and Greenhouse capability
    company = Company(name="Stripe", domain="stripe.com", career_page_url="https://boards.greenhouse.io/stripe")
    db_session.add(company)
    db_session.commit()

    cap = PortalCapability(company_id=company.id, ats_platform="GREENHOUSE", extraction_tier="TIER_1_REST_API")
    db_session.add(cap)
    db_session.commit()

    # Mock Greenhouse API response
    httpx_mock.add_response(
        url="https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true",
        json={
            "jobs": [
                {
                    "id": 998877,
                    "title": "Staff Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/stripe/jobs/998877",
                    "location": {"name": "Remote"},
                    "content": "<p>Design payment engine</p>"
                }
            ]
        }
    )

    # First Scan
    summary1 = await JobDiscoveryService.scan_company_portal(db_session, company.id)
    assert summary1.total_extracted == 1
    assert summary1.new_jobs_count == 1
    assert summary1.updated_jobs_count == 0

    jobs = db_session.query(JobPosting).filter(JobPosting.company_id == company.id).all()
    assert len(jobs) == 1
    assert jobs[0].title == "Staff Backend Engineer"

    # Second Scan (Rescan same job)
    httpx_mock.add_response(
        url="https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true",
        json={
            "jobs": [
                {
                    "id": 998877,
                    "title": "Staff Backend Engineer",
                    "absolute_url": "https://boards.greenhouse.io/stripe/jobs/998877",
                    "location": {"name": "Remote"},
                    "content": "<p>Design payment engine (updated description)</p>"
                }
            ]
        }
    )

    summary2 = await JobDiscoveryService.scan_company_portal(db_session, company.id)
    assert summary2.total_extracted == 1
    assert summary2.new_jobs_count == 0
    assert summary2.updated_jobs_count == 1

    # Total jobs should remain 1 due to canonical deduplication hash
    jobs_after = db_session.query(JobPosting).filter(JobPosting.company_id == company.id).all()
    assert len(jobs_after) == 1
    assert jobs_after[0].raw_description == "<p>Design payment engine (updated description)</p>"

    # Third Scan: job disappears from complete Tier 1 REST API response -> marked CLOSED
    httpx_mock.add_response(
        url="https://boards-api.greenhouse.io/v1/boards/stripe/jobs?content=true",
        json={
            "jobs": [
                {
                    "id": 112233,
                    "title": "New Role",
                    "absolute_url": "https://boards.greenhouse.io/stripe/jobs/112233",
                    "location": {"name": "Bengaluru, India"},
                    "content": "<p>New role</p>",
                }
            ]
        },
    )
    await JobDiscoveryService.scan_company_portal(db_session, company.id)
    closed_old = db_session.query(JobPosting).filter(JobPosting.ats_job_id == "998877").first()
    active_new = db_session.query(JobPosting).filter(JobPosting.ats_job_id == "112233").first()
    assert closed_old.status == "CLOSED"
    assert active_new.status == "OPEN"
