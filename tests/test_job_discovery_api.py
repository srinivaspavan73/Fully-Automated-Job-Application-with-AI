import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from career_agent.db.models import Company, PortalCapability

@pytest.mark.asyncio
async def test_job_discovery_endpoints(client: TestClient, db_session: Session, httpx_mock):
    # Setup company
    company = Company(name="Lever Co", domain="leverco.com", career_page_url="https://jobs.lever.co/leverco")
    db_session.add(company)
    db_session.commit()

    cap = PortalCapability(company_id=company.id, ats_platform="LEVER", extraction_tier="TIER_1_REST_API")
    db_session.add(cap)
    db_session.commit()

    # Mock Lever API
    httpx_mock.add_response(
        url="https://api.lever.co/v0/postings/leverco",
        json=[
            {
                "id": "lever-101",
                "text": "Site Reliability Engineer",
                "hostedUrl": "https://jobs.lever.co/leverco/lever-101",
                "applyUrl": "https://jobs.lever.co/leverco/lever-101/apply",
                "categories": {"location": "Remote", "team": "DevOps"}
            }
        ]
    )

    # 1. Trigger Scan API
    scan_resp = client.post(f"/api/v1/discovery/scan-company/{company.id}")
    assert scan_resp.status_code == 200
    scan_data = scan_resp.json()
    assert scan_data["new_jobs_count"] == 1
    assert scan_data["total_extracted"] == 1

    # 2. List Discovered Jobs API
    jobs_resp = client.get("/api/v1/discovery/jobs")
    assert jobs_resp.status_code == 200
    jobs = jobs_resp.json()
    assert len(jobs) == 1
    job_id = jobs[0]["id"]
    assert jobs[0]["title"] == "Site Reliability Engineer"
    assert jobs[0]["company_name"] == "Lever Co"

    # 3. Get Job Details API
    detail_resp = client.get(f"/api/v1/discovery/jobs/{job_id}")
    assert detail_resp.status_code == 200
    assert detail_resp.json()["ats_job_id"] == "lever-101"
