"""
Integration tests for Automation REST API endpoints (/api/v1/automation).
"""

import pytest
from unittest.mock import patch, AsyncMock
from fastapi.testclient import TestClient
from career_agent.app.main import app as fastapi_app
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.company import Company
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.db.models.hitl import HITLIntervention



@pytest.fixture
def api_test_data(db_session):
    db = db_session
    candidate = CandidateProfile(
        id="cand-api-1",
        profile_json={"personal_information": {"name": "Bob API", "contact": {"email": "bob@example.com"}}},
    )
    company = Company(
        id="comp-api-1",
        name="APICorp",
        domain="apicorp.com",
        career_page_url="https://jobs.lever.co/apicorp",
    )
    job = JobPosting(
        id="job-api-1",
        company_id=company.id,
        title="Software Engineer",
        normalized_title="software engineer",
        job_url="https://jobs.lever.co/apicorp/1",
        apply_url="https://jobs.lever.co/apicorp/1/apply",
        canonical_hash="hash-api-1",
    )
    application = Application(
        id="app-api-1",
        job_id=job.id,
        candidate_id=candidate.id,
        status="DISCOVERED",
        match_score=0.88,
    )
    db.add(candidate)
    db.add(company)
    db.add(job)
    db.add(application)
    db.commit()
    return db, application, candidate, job


@pytest.mark.asyncio
async def test_automation_fill_endpoint(client, api_test_data):
    db, application, candidate, job = api_test_data

    with patch(
        "career_agent.app.api.form_agent.ApplicationAutomationService.automate_application",
        new_callable=AsyncMock,
    ) as mock_automate:
        mock_automate.return_value = {
            "application_id": application.id,
            "status": "READY_TO_SUBMIT",
            "requires_hitl": False,
            "auto_filled_count": 5,
            "screenshot_path": "./storage/screenshots/app_app-api-1.png",
        }

        response = client.post(
            "/api/v1/automation/fill",
            json={"application_id": application.id, "auto_submit": False},
        )

        assert response.status_code == 200
        data = response.json()
        assert data["application_id"] == application.id
        assert data["status"] == "READY_TO_SUBMIT"
        assert not data["requires_hitl"]


def test_get_automation_status_endpoint(client, api_test_data):
    db, application, candidate, job = api_test_data

    # Add a mock HITL intervention
    intervention = HITLIntervention(
        id="hitl-api-1",
        application_id=application.id,
        reason="UNMAPPED_REQUIRED_FIELD",
        context_json={"field": "cover_letter"},
    )
    db.add(intervention)
    db.commit()

    response = client.get(f"/api/v1/automation/{application.id}/status")
    assert response.status_code == 200
    data = response.json()
    assert data["application_id"] == application.id
    assert len(data["hitl_interventions"]) == 1
    assert data["hitl_interventions"][0]["id"] == "hitl-api-1"


def test_resolve_hitl_intervention_endpoint(client, api_test_data):
    db, application, candidate, job = api_test_data

    intervention = HITLIntervention(
        id="hitl-api-2",
        application_id=application.id,
        reason="CRITICAL_LEGAL_AGREEMENT_REVIEW",
        context_json={"field": "legal_checkbox"},
    )
    db.add(intervention)
    db.commit()

    response = client.post(
        f"/api/v1/automation/interventions/{intervention.id}/resolve",
        json={"user_decision": "APPROVED", "updated_answers": {"legal_checkbox": True}},
    )

    assert response.status_code == 200
    data = response.json()
    assert data["intervention_id"] == intervention.id
    assert data["user_decision"] == "APPROVED"
    assert data["application_status"] == "READY_TO_SUBMIT"
