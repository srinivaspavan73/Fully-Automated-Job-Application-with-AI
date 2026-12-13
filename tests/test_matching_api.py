import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session
from career_agent.db.models import Company, JobPosting, CandidateProfile
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


def test_matching_preferences_api(client: TestClient):
    # GET preferences
    get_resp = client.get("/api/v1/matching/preferences")
    assert get_resp.status_code == 200
    prefs = get_resp.json()
    assert "Backend Engineer" in prefs["target_roles"]

    # PUT preferences
    prefs["target_roles"] = ["Cloud Engineer", "Python Developer"]
    put_resp = client.put("/api/v1/matching/preferences", json=prefs)
    assert put_resp.status_code == 200
    assert "Cloud Engineer" in put_resp.json()["target_roles"]


def test_matching_evaluate_and_list_applications_api(client: TestClient, db_session: Session):
    # 1. Setup Active Candidate Profile
    client.post("/api/v1/candidate/profile", json={
        "is_active": True,
        "profile": SAMPLE_PROFILE_PAYLOAD
    })

    # 2. Setup Company & Jobs
    company = Company(name="Meta", domain="meta.com", career_page_url="https://meta.com/careers")
    db_session.add(company)
    db_session.commit()

    job1 = JobPosting(
        company_id=company.id,
        title="Python Backend Developer",
        normalized_title="python backend developer",
        raw_description="Python, FastAPI, Docker",
        location="Remote",
        is_remote=True,
        job_url="https://meta.com/jobs/1",
        apply_url="https://meta.com/jobs/1/apply",
        canonical_hash="meta_1"
    )
    job2 = JobPosting(
        company_id=company.id,
        title="Sales Manager",
        normalized_title="sales manager",
        raw_description="Sales calls",
        location="New York",
        is_remote=False,
        job_url="https://meta.com/jobs/2",
        apply_url="https://meta.com/jobs/2/apply",
        canonical_hash="meta_2"
    )
    db_session.add_all([job1, job2])
    db_session.commit()

    # 3. Evaluate All Jobs API
    eval_resp = client.post("/api/v1/matching/evaluate-all")
    assert eval_resp.status_code == 200
    results = eval_resp.json()
    assert len(results) == 2

    # 4. List Applications API
    apps_resp = client.get("/api/v1/matching/applications?status_filter=MATCHED")
    assert apps_resp.status_code == 200
    matched_apps = apps_resp.json()
    assert len(matched_apps) == 1
    assert matched_apps[0]["job_title"] == "Python Backend Developer"
    assert matched_apps[0]["company_name"] == "Meta"
    assert matched_apps[0]["status"] == "MATCHED"
