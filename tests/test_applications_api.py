"""
Integration tests for Application Tracker REST API endpoints (/api/v1/applications).
"""

import pytest
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.company import Company
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.db.models.audit import AuditLog


@pytest.fixture
def app_tracker_data(db_session):
    candidate = CandidateProfile(
        id="cand-tracker-1",
        profile_json={"personal_information": {"name": "Dana Tracker"}},
    )
    company = Company(
        id="comp-tracker-1",
        name="TrackerCorp",
        domain="trackercorp.com",
        career_page_url="https://trackercorp.com/careers",
    )
    job1 = JobPosting(
        id="job-tracker-1",
        company_id=company.id,
        title="Senior Python Architect",
        normalized_title="senior python architect",
        job_url="https://trackercorp.com/jobs/1",
        apply_url="https://trackercorp.com/jobs/1/apply",
        canonical_hash="hash-tracker-1",
    )
    job2 = JobPosting(
        id="job-tracker-2",
        company_id=company.id,
        title="Full Stack Engineer",
        normalized_title="full stack engineer",
        job_url="https://trackercorp.com/jobs/2",
        apply_url="https://trackercorp.com/jobs/2/apply",
        canonical_hash="hash-tracker-2",
    )

    app1 = Application(
        id="app-tracker-1",
        job_id=job1.id,
        candidate_id=candidate.id,
        status="SUBMITTED",
        match_score=0.95,
    )
    app2 = Application(
        id="app-tracker-2",
        job_id=job2.id,
        candidate_id=candidate.id,
        status="DISCOVERED",
        match_score=0.75,
    )

    audit = AuditLog(
        application_id=app1.id,
        action="APPLICATION_SUBMITTED",
        details_json={"mode": "AUTONOMOUS_SAFE"},
    )

    db_session.add_all([candidate, company, job1, job2, app1, app2, audit])
    db_session.commit()
    return db_session, app1, app2


def test_list_applications(client, app_tracker_data):
    db, app1, app2 = app_tracker_data

    response = client.get("/api/v1/applications")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 2
    assert "status_summary" in data
    assert data["status_summary"]["SUBMITTED"] == 1
    assert data["status_summary"]["DISCOVERED"] == 1


def test_list_applications_filter_by_status(client, app_tracker_data):
    db, app1, app2 = app_tracker_data

    response = client.get("/api/v1/applications?status=SUBMITTED")
    assert response.status_code == 200
    data = response.json()
    assert data["total"] == 1
    assert data["applications"][0]["id"] == app1.id


def test_get_application_detail(client, app_tracker_data):
    db, app1, app2 = app_tracker_data

    response = client.get(f"/api/v1/applications/{app1.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["id"] == app1.id
    assert data["status"] == "SUBMITTED"
    assert data["job"]["company_name"] == "TrackerCorp"
    assert len(data["audit_logs"]) == 1
    assert data["audit_logs"][0]["action"] == "APPLICATION_SUBMITTED"
