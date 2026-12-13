"""
Integration tests for Browser Agent, Form Executor, and Application Automation Service.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock, patch
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.company import Company
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.db.models.hitl import HITLIntervention
from career_agent.services.application_automation import ApplicationAutomationService
from career_agent.browser.form_inspector import FormFieldMetaData
from career_agent.services.form_mapper import MappedField, AutomationMode, RiskClass


@pytest.fixture
def db_session_with_data(db_session):
    db = db_session
    candidate = CandidateProfile(
        id="cand-automation-101",
        profile_json={
            "personal_information": {
                "name": "Alice Automation",
                "first_name": "Alice",
                "last_name": "Automation",
                "contact": {
                    "email": "alice@example.com",
                    "phone": "+1-555-0100",
                    "linkedin": "https://linkedin.com/in/alice",
                },
                "location": "Seattle, WA",
            },
            "work_authorization": {
                "authorized_us": True,
                "require_sponsorship": False,
            },
        },
    )
    company = Company(
        id="comp-automation-101",
        name="TechCorp",
        domain="techcorp.com",
        career_page_url="https://techcorp.com/careers",
    )
    job = JobPosting(
        id="job-automation-201",
        company_id=company.id,
        title="Senior Python Backend Engineer",
        normalized_title="senior python backend engineer",
        job_url="https://boards.greenhouse.io/techcorp/jobs/201",
        apply_url="https://boards.greenhouse.io/techcorp/jobs/201#app",
        location="Seattle, WA",
        canonical_hash="hash-automation-201",
    )
    app = Application(
        id="app-automation-301",
        job_id=job.id,
        candidate_id=candidate.id,
        status="DISCOVERED",
        match_score=0.92,
    )
    db.add(candidate)
    db.add(company)
    db.add(job)
    db.add(app)
    db.commit()
    return db, app, candidate, job


@pytest.mark.asyncio
async def test_application_automation_service_safe_fields(db_session_with_data):
    db, app, candidate, job = db_session_with_data

    # Mock dependencies
    mock_browser_mgr = AsyncMock()
    mock_page = AsyncMock()
    mock_browser_mgr.__aenter__.return_value = mock_browser_mgr
    mock_browser_mgr.new_page.return_value = mock_page

    mock_inspector = AsyncMock()
    mock_inspector.detect_captcha.return_value = False
    mock_inspector.find_submit_control.return_value = {"found": True, "selector": "#submit", "type": "button", "text": "Submit"}
    mock_inspector.inspect_page.return_value = [
        FormFieldMetaData(
            field_id="first_name",
            element_selector="#first_name",
            name="first_name",
            label_text="First Name",
            control_type="text",
            is_required=True,
        ),
        FormFieldMetaData(
            field_id="email",
            element_selector="#email",
            name="email",
            label_text="Email Address",
            control_type="email",
            is_required=True,
        ),
    ]

    mock_executor = AsyncMock()
    mock_executor.execute_fill.return_value = {
        "application_id": app.id,
        "filled_fields": ["first_name", "email"],
        "skipped_fields": [],
        "failed_fields": [],
        "screenshot_path": "./storage/screenshots/test.png",
        "status": "SUCCESS",
    }

    mock_resume_svc = MagicMock()
    mock_resume_svc.generate_tailored_resume.return_value = {
        "generated_resume_id": "gen-resume-101",
        "pdf_path": "./storage/resumes/test.pdf",
    }

    service = ApplicationAutomationService(
        browser_manager=mock_browser_mgr,
        form_inspector=mock_inspector,
        form_executor=mock_executor,
        resume_service=mock_resume_svc,
    )

    result = await service.automate_application(db, app.id, auto_submit=False)

    assert result["application_id"] == app.id
    assert result["status"] == "READY_TO_SUBMIT"
    assert not result["requires_hitl"]
    assert result["auto_filled_count"] == 2

    # Verify DB state update
    updated_app = db.query(Application).filter(Application.id == app.id).first()
    assert updated_app.status == "READY_TO_SUBMIT"


@pytest.mark.asyncio
async def test_application_automation_service_critical_field_triggers_hitl(db_session_with_data):
    db, app, candidate, job = db_session_with_data

    mock_browser_mgr = AsyncMock()
    mock_page = AsyncMock()
    mock_browser_mgr.__aenter__.return_value = mock_browser_mgr
    mock_browser_mgr.new_page.return_value = mock_page

    mock_inspector = AsyncMock()
    mock_inspector.inspect_page.return_value = [
        FormFieldMetaData(
            field_id="terms",
            element_selector="#terms",
            name="terms",
            label_text="I accept the mandatory non-compete and legal agreement terms.",
            control_type="checkbox",
            is_required=True,
        )
    ]

    mock_executor = AsyncMock()
    mock_executor.execute_fill.return_value = {
        "application_id": app.id,
        "filled_fields": [],
        "skipped_fields": ["terms"],
        "failed_fields": [],
        "screenshot_path": "./storage/screenshots/test_hitl.png",
        "status": "SUCCESS",
    }

    mock_resume_svc = MagicMock()
    mock_resume_svc.generate_tailored_resume.return_value = {
        "generated_resume_id": "gen-resume-102",
        "pdf_path": "./storage/resumes/test.pdf",
    }

    service = ApplicationAutomationService(
        browser_manager=mock_browser_mgr,
        form_inspector=mock_inspector,
        form_executor=mock_executor,
        resume_service=mock_resume_svc,
    )

    result = await service.automate_application(db, app.id, auto_submit=False)

    assert result["status"] == "WAITING_FOR_HUMAN"
    assert result["requires_hitl"]
    assert "intervention_id" in result

    # Check HITL Intervention record in DB
    intervention = db.query(HITLIntervention).filter(HITLIntervention.id == result["intervention_id"]).first()
    assert intervention is not None
    assert intervention.application_id == app.id
    assert any(reason in intervention.reason for reason in ["CRITICAL_LEGAL_AGREEMENT_REVIEW", "CRITICAL_DANGEROUS_LEGAL_CLAUSE_REVIEW"])
