"""
Integration tests for Human-In-The-Loop (HITL) REST API endpoints (/api/v1/hitl).
"""

import pytest
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.company import Company
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.db.models.hitl import HITLIntervention


@pytest.fixture
def hitl_test_data(db_session):
    candidate = CandidateProfile(
        id="cand-hitl-1",
        profile_json={"personal_information": {"name": "Charlie HITL"}},
    )
    company = Company(
        id="comp-hitl-1",
        name="HITLCorp",
        domain="hitlcorp.com",
        career_page_url="https://hitlcorp.com/careers",
    )
    job = JobPosting(
        id="job-hitl-1",
        company_id=company.id,
        title="Lead DevOps Engineer",
        normalized_title="lead devops engineer",
        job_url="https://hitlcorp.com/jobs/1",
        apply_url="https://hitlcorp.com/jobs/1/apply",
        canonical_hash="hash-hitl-1",
    )
    app = Application(
        id="app-hitl-1",
        job_id=job.id,
        candidate_id=candidate.id,
        status="WAITING_FOR_HUMAN",
        match_score=0.91,
    )
    intervention = HITLIntervention(
        id="hitl-inv-1",
        application_id=app.id,
        reason="CRITICAL_LEGAL_AGREEMENT_REVIEW",
        context_json={
            "question_text": "Do you accept the background check authorization?",
            "field_type": "checkbox",
        },
    )

    db_session.add(candidate)
    db_session.add(company)
    db_session.add(job)
    db_session.add(app)
    db_session.add(intervention)
    db_session.commit()
    return db_session, app, intervention


def test_list_pending_hitl_interventions(client, hitl_test_data):
    db, app, intervention = hitl_test_data

    response = client.get("/api/v1/hitl/pending")
    assert response.status_code == 200
    data = response.json()
    assert data["count"] == 1
    assert len(data["interventions"]) == 1
    item = data["interventions"][0]
    assert item["intervention_id"] == intervention.id
    assert item["reason"] == "CRITICAL_LEGAL_AGREEMENT_REVIEW"
    assert item["job"]["company_name"] == "HITLCorp"


def test_get_hitl_intervention_detail(client, hitl_test_data):
    db, app, intervention = hitl_test_data

    response = client.get(f"/api/v1/hitl/{intervention.id}")
    assert response.status_code == 200
    data = response.json()
    assert data["intervention_id"] == intervention.id
    assert data["application_id"] == app.id
    assert data["user_decision"] is None


@pytest.mark.asyncio
async def test_respond_to_hitl_intervention(client, hitl_test_data):
    db, app, intervention = hitl_test_data

    response = client.post(
        f"/api/v1/hitl/{intervention.id}/respond",
        json={"user_decision": "APPROVED", "notes": "Approved by candidate"},
    )
    assert response.status_code == 200
    data = response.json()
    assert data["intervention_id"] == intervention.id
    assert data["user_decision"] == "APPROVED"
    assert data["application_status"] == "READY_TO_SUBMIT"

    # Verify DB update
    updated_inv = db.query(HITLIntervention).filter(HITLIntervention.id == intervention.id).first()
    assert updated_inv.user_decision == "APPROVED"
    assert updated_inv.resolved_at is not None
