"""
Unit tests for Pre-Submission Safety Gate Engine and 20-Checkpoint Validation.
"""

import pytest
import os
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.company import Company
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.db.models.resume import GeneratedResume
from career_agent.db.models.hitl import HITLIntervention
from career_agent.services.safety_gate import SafetyGateEngine


@pytest.fixture
def safety_gate_data(db_session, tmp_path):
    # Create temp PDF file
    pdf_path = str(tmp_path / "resume.pdf")
    with open(pdf_path, "wb") as f:
        f.write(b"%PDF-1.4 mock resume content")

    candidate = CandidateProfile(
        id="cand-gate-1",
        profile_json={
            "personal_information": {
                "name": "Eve Safety",
                "contact": {"email": "eve@example.com", "phone": "+1-555-0188"},
            }
        },
    )
    company = Company(
        id="comp-gate-1",
        name="SafetyCorp",
        domain="safetycorp.com",
        career_page_url="https://safetycorp.com/careers",
    )
    job = JobPosting(
        id="job-gate-1",
        company_id=company.id,
        title="Security Engineer",
        normalized_title="security engineer",
        job_url="https://safetycorp.com/jobs/1",
        apply_url="https://safetycorp.com/jobs/1/apply",
        canonical_hash="hash-gate-1",
    )
    app = Application(
        id="app-gate-1",
        job_id=job.id,
        candidate_id=candidate.id,
        status="FORM_FILLING",
        match_score=0.94,
    )
    resume = GeneratedResume(
        id="res-gate-1",
        application_id=app.id,
        resume_content_json={"sections": []},
        typst_source="= Resume",
        pdf_blob_path=pdf_path,
        provenance_verified=True,
    )
    app.generated_resume_id = resume.id
    app.form_answers_json = {
        "mapped_fields": [
            {
                "field_id": "name",
                "is_required": True,
                "automation_mode": "AUTO_FILL",
                "confidence_score": 0.98,
                "risk_class": "LOW",
            },
            {
                "field_id": "email",
                "is_required": True,
                "automation_mode": "AUTO_FILL",
                "confidence_score": 0.98,
                "risk_class": "LOW",
            },
        ]
    }

    db_session.add_all([candidate, company, job, app, resume])
    db_session.commit()
    return db_session, app, candidate, job


def test_safety_gate_all_checkpoints_pass_mode_3(safety_gate_data):
    db, app, candidate, job = safety_gate_data
    engine = SafetyGateEngine()

    result = engine.evaluate_application(
        session=db,
        application_id=app.id,
        operating_mode="MODE_3_AUTONOMOUS_SAFE",
        page_url="https://safetycorp.com/jobs/1/apply",
    )

    assert result.passed
    assert len(result.failed_checkpoints) == 0
    assert "Passed 100%" in result.summary_reason


def test_safety_gate_fails_on_unresolved_hitl(safety_gate_data):
    db, app, candidate, job = safety_gate_data
    engine = SafetyGateEngine()

    # Add active unresolved HITL intervention
    intervention = HITLIntervention(
        id="hitl-gate-1",
        application_id=app.id,
        reason="CRITICAL_LEGAL_AGREEMENT_REVIEW",
        context_json={"field": "background_check"},
    )
    db.add(intervention)
    db.commit()

    result = engine.evaluate_application(
        session=db,
        application_id=app.id,
        operating_mode="MODE_3_AUTONOMOUS_SAFE",
        page_url="https://safetycorp.com/jobs/1/apply",
    )

    assert not result.passed
    assert "17_no_unconsented_legal_declarations" in result.failed_checkpoints


def test_safety_gate_fails_on_already_submitted(safety_gate_data):
    db, app, candidate, job = safety_gate_data
    app.status = "SUBMITTED"
    db.commit()

    engine = SafetyGateEngine()
    result = engine.evaluate_application(
        session=db,
        application_id=app.id,
        operating_mode="MODE_3_AUTONOMOUS_SAFE",
    )

    assert not result.passed
    assert "16_replay_guard_not_previously_submitted" in result.failed_checkpoints
