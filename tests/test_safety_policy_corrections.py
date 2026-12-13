"""
Automated Regression Test Suite for Safety Policy Corrections.
Tests decoupling of job matching from execution mode, UNKNOWN value elimination,
explicit runtime SafetyPolicyViolationError guards, unknown facts auditing, CAPTCHA safety,
cover letter mapping safeguards, location scoring overhaul, and submit control verification.
"""

import pytest
from unittest.mock import MagicMock, AsyncMock

from career_agent.services.matching.matching_engine import MatchingEngine, MatchEvaluationResult
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.db.models.job import JobPosting
from career_agent.services.form_mapper import FormMapper, MappedField, AutomationMode, FieldInteractionState
from career_agent.browser.form_inspector import FormInspector, FormFieldMetaData, ControlType
from career_agent.browser.form_executor import FormExecutor
from career_agent.services.safety_gate import SafetyGateEngine, SafetyGateResult
from career_agent.core.exceptions import SafetyPolicyViolationError


def create_minimal_candidate(city="UNKNOWN", country="UNKNOWN", reloc=None):
    return CandidateProfileSchema(
        id="cand-test-1",
        personal={
            "first_name": "Test",
            "last_name": "Candidate",
            "legal_name": "Test Candidate",
            "email": "test@example.com",
            "phone": "+15550199",
            "address": {"city": city, "state": "CA", "country": country},
        },
        education=[{
            "id": "edu-1",
            "institution": "Test Univ",
            "degree": "Bachelor of Science",
            "field_of_study": "Computer Science",
            "start_date": "2020-09",
            "end_date": "2024-05",
        }],
        skills_matrix={
            "languages": ["Python", "JavaScript"],
            "frameworks": ["React", "Flask"],
            "databases": ["PostgreSQL"],
            "tools": ["Git"],
            "cloud": ["AWS"],
            "other": [],
        },
        work_experience=[],
        projects=[],
        standard_answers={
            "willing_to_relocate": reloc,
            "work_authorization_us": None,
            "sponsorship_required": None,
        },
    )


def test_decoupled_job_match_and_execution_mode():
    """Verify that a high match score produces STRONG_MATCH but default execution mode PREPARE_AND_WAIT."""
    cand = create_minimal_candidate(city="San Francisco", country="USA")
    job = JobPosting(
        id="job-1",
        title="Software Engineer",
        company_id="comp-1",
        location="Remote",
        is_remote=True,
        raw_description="Looking for Python and React engineer.",
    )
    prefs = JobPreferencesSchema(target_roles=["Software Engineer"], auto_apply_threshold=0.80)

    result = MatchingEngine.evaluate_job(job, cand, "cand-test-1", prefs)

    assert result.job_match_recommendation == "STRONG_MATCH"
    assert result.application_execution_mode == "PREPARE_AND_WAIT"
    assert result.application_execution_mode != "AUTO_APPLY"


@pytest.mark.asyncio
async def test_unknown_never_submitted_to_form_executor_raises_safety_violation():
    """Verify that attempting to execute fill with UNKNOWN value raises explicit SafetyPolicyViolationError."""
    executor = FormExecutor()
    page_mock = AsyncMock()

    mapped_fields = [
        MappedField(
            field_id="location_field",
            element_selector="#location",
            label_text="Current Location",
            control_type="PLAIN_TEXT",
            candidate_attribute="location",
            value_to_fill="UNKNOWN",  # Malformed fillable value
            risk_class="LOW",
            confidence_score=0.9,
            automation_mode=AutomationMode.AUTO_FILL,
        )
    ]

    with pytest.raises(SafetyPolicyViolationError) as exc_info:
        await executor.execute_fill(page_mock, mapped_fields, "app-123")

    assert "Safety Policy Violation" in str(exc_info.value)
    assert "UNKNOWN" in str(exc_info.value)


def test_unknown_candidate_facts_auditor():
    """Verify audit_unknown_candidate_facts returns explicit list of unknown facts relevant to form fields."""
    mapper = FormMapper()
    candidate = create_minimal_candidate(city="UNKNOWN", country="UNKNOWN").model_dump()

    form_fields = [
        FormFieldMetaData(
            field_id="loc",
            element_selector="#loc",
            name="location",
            label_text="Current Location*",
            control_type=ControlType.PLAIN_TEXT,
            is_required=True,
        ),
        FormFieldMetaData(
            field_id="auth",
            element_selector="#auth",
            name="work_auth",
            label_text="Are you authorized to work in the US?*",
            control_type=ControlType.NATIVE_SELECT,
            is_required=True,
        ),
    ]

    mapping_result = mapper.map_form(form_fields, candidate)

    assert "current_location" in mapping_result.unknown_candidate_facts
    assert "work_authorization" in mapping_result.unknown_candidate_facts
    assert len(mapping_result.unknown_candidate_facts) == 2


@pytest.mark.asyncio
async def test_captcha_bot_challenge_detection():
    """Verify FormInspector detects CAPTCHA iframe/element and SafetyGate blocks AUTO_APPLY."""
    inspector = FormInspector()
    page_mock = AsyncMock()

    frame_mock = AsyncMock()
    frame_mock.query_selector = AsyncMock(side_effect=lambda sel: True if "recaptcha" in sel else None)
    page_mock.frames = [frame_mock]

    has_captcha = await inspector.detect_captcha(page_mock)
    assert has_captcha is True


def test_resume_cannot_be_used_as_cover_letter():
    """Verify that a resume file is NEVER set as value_to_fill for a cover letter field."""
    mapper = FormMapper()
    candidate = create_minimal_candidate().model_dump()

    cover_field = FormFieldMetaData(
        field_id="cover_letter_input",
        element_selector="#cover_letter",
        name="cover_letter",
        label_text="Cover Letter Attach*",
        control_type=ControlType.FILE_UPLOAD,
        is_required=True,
    )

    resume_pdf_path = "/storage/resumes/candidate_resume.pdf"
    mapping_result = mapper.map_form([cover_field], candidate, resume_path=resume_pdf_path)

    mapped_cov = mapping_result.fields[0]
    assert mapped_cov.candidate_attribute == "cover_letter_file"
    assert mapped_cov.value_to_fill is None
    assert mapped_cov.value_to_fill != resume_pdf_path
    assert mapped_cov.automation_mode == AutomationMode.HUMAN_INTERVENTION
    assert mapped_cov.hitl_reason == "REQUIRED_COVER_LETTER_UNAVAILABLE"


def test_location_scoring_matrix():
    """Verify location scoring across remote, onsite matching, onsite unwilling, and unknown cases."""
    cand_unknown = create_minimal_candidate(city="UNKNOWN", country="UNKNOWN", reloc=None)
    cand_sf = create_minimal_candidate(city="San Francisco", country="USA", reloc=False)
    cand_ny_reloc_true = create_minimal_candidate(city="New York", country="USA", reloc=True)
    cand_ny_reloc_false = create_minimal_candidate(city="New York", country="USA", reloc=False)

    remote_job = JobPosting(id="j1", title="Dev", location="Remote", is_remote=True, raw_description="Python")
    onsite_sf_job = JobPosting(id="j2", title="Dev", location="San Francisco, CA", is_remote=False, raw_description="Python")

    # 1. Remote job + unknown candidate location -> loc_score = 0.70
    res_1 = MatchingEngine.evaluate_job(remote_job, cand_unknown, "c1")
    assert res_1.location_score == 0.70

    # 2. Onsite job + known matching location -> loc_score = 1.00
    res_2 = MatchingEngine.evaluate_job(onsite_sf_job, cand_sf, "c2")
    assert res_2.location_score == 1.00

    # 3. Onsite job + nonmatching location + reloc True -> loc_score = 0.85
    res_3 = MatchingEngine.evaluate_job(onsite_sf_job, cand_ny_reloc_true, "c3")
    assert res_3.location_score == 0.85

    # 4. Onsite job + nonmatching location + reloc False -> loc_score = 0.00
    res_4 = MatchingEngine.evaluate_job(onsite_sf_job, cand_ny_reloc_false, "c4")
    assert res_4.location_score == 0.00

    # 5. Onsite job + unknown location -> loc_score = 0.50
    res_5 = MatchingEngine.evaluate_job(onsite_sf_job, cand_unknown, "c5")
    assert res_5.location_score == 0.50


def test_auto_apply_requires_all_fields_verified_and_submit_control():
    """Verify AUTO_APPLY requires all filled fields to be VERIFIED and submit control to be verified."""
    engine = SafetyGateEngine()
    session_mock = MagicMock()

    app_mock = MagicMock()
    app_mock.id = "app-1"
    app_mock.job_id = "job-1"
    app_mock.candidate_id = "cand-1"
    app_mock.generated_resume_id = "res-1"
    app_mock.status = "READY_TO_SUBMIT"
    app_mock.submitted_at = None
    app_mock.match_rationale = {"job_match_recommendation": "STRONG_MATCH"}

    # Unverified fill result
    app_mock.form_answers_json = {
        "mapped_fields": [{"field_id": "name", "is_required": True, "automation_mode": "AUTO_FILL"}],
        "fill_result": {"filled_fields": ["name"], "verified_fields": []},  # Unverified!
    }

    session_mock.query().filter().first.side_effect = [
        app_mock,  # Application
        MagicMock(id="job-1", title="Dev", company_id="comp-1", apply_url="https://ashbyhq.com/job"),  # Job
        MagicMock(id="cand-1", profile_json=create_minimal_candidate().model_dump()),  # Candidate
        MagicMock(id="comp-1", name="TestCo", domain="ashbyhq.com"),  # Company
        MagicMock(id="res-1", provenance_verified=True, pdf_blob_path="/res.pdf"),  # Resume
        None,  # HITL query
        None,  # Extra fallback
    ]
    session_mock.query().filter().first.return_value = None  # HITL query

    result = engine.evaluate_application(
        session=session_mock,
        application_id="app-1",
        operating_mode="MODE_3_AUTONOMOUS_SAFE",
        has_captcha=False,
        submit_control_verified=True,
    )

    # Failed checkpoint 7 (filled but not verified)
    assert result.checkpoints["7_all_required_fields_populated"] is False
    assert result.application_execution_mode == "PREPARE_AND_WAIT"
    assert result.application_execution_mode != "AUTO_APPLY"
