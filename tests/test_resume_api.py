import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from career_agent.db.models import Company, JobPosting, CandidateProfile, Application
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


def test_resume_api_endpoints(client: TestClient, db_session: Session):
    # Setup candidate, company, job, and application
    company = Company(name="Google", domain="google.com", career_page_url="https://google.com/careers")
    db_session.add(company)
    db_session.commit()

    job = JobPosting(
        company_id=company.id,
        title="Software Engineer - Python",
        normalized_title="software engineer python",
        raw_description="Python microservices and REST APIs",
        job_url="https://google.com/jobs/10",
        apply_url="https://google.com/jobs/10/apply",
        canonical_hash="google_10"
    )
    db_session.add(job)

    candidate = CandidateProfile(is_active=True, profile_json=SAMPLE_PROFILE_PAYLOAD)
    db_session.add(candidate)
    db_session.commit()

    app = Application(
        job_id=job.id,
        candidate_id=candidate.id,
        status="MATCHED",
        match_score=0.95
    )
    db_session.add(app)
    db_session.commit()

    # 1. Generate Resume API
    gen_resp = client.post(f"/api/v1/resume/generate/{app.id}")
    assert gen_resp.status_code == 201
    resume_data = gen_resp.json()
    resume_id = resume_data["id"]
    assert resume_data["provenance_verified"] is True
    assert "= Pavan Kumar" in resume_data["typst_source"]

    # 2. Get Resume Metadata API
    meta_resp = client.get(f"/api/v1/resume/{resume_id}")
    assert meta_resp.status_code == 200
    assert meta_resp.json()["application_id"] == app.id

    # 3. Download PDF API
    pdf_resp = client.get(f"/api/v1/resume/{resume_id}/pdf")
    assert pdf_resp.status_code == 200
    assert pdf_resp.headers["content-type"] == "application/pdf"
    assert len(pdf_resp.content) > 0
