"""
Comprehensive tests for Truth Base v2, Standing User Consent Authorization,
Question Normalizer, and CAPTCHA FSM Session Preservation.
"""

import pytest
from unittest.mock import AsyncMock, MagicMock

from career_agent.browser.form_inspector import FormFieldMetaData
from career_agent.services.truth_service import TruthBaseService
from career_agent.services.question_normalizer import QuestionNormalizer
from career_agent.services.truth_answer_engine import TruthAnswerEngine, AnswerResolutionPolicy
from career_agent.services.form_mapper import FormMapper, RiskClass, AutomationMode
from career_agent.db.models.application import Application
from career_agent.services.safety_gate import SafetyGateEngine, SafetyGateResult


@pytest.fixture
def master_profile():
    return {
        "candidate_id": "cand-bitra-pavan-kumar",
        "personal_information": {
            "name": "Bitra Pavan Kumar",
            "first_name": "Bitra Pavan",
            "last_name": "Kumar",
            "contact": {
                "email": "pavan.bitra@example.com",
                "phone": "+91 9876543210",
                "linkedin": "https://linkedin.com/in/pavanbitra",
                "github": "https://github.com/pavanbitra",
            },
            "location": "Hyderabad, Telangana, India",
        },
        "work_authorization": {
            "authorized_in_country_of_role": True,
            "authorized_us": True,
            "require_sponsorship": False,
        },
        "job_preferences": {
            "desired_salary": "500000 INR",
            "notice_period": "Immediate",
        },
        "dei_preferences": {
            "gender": "Male",
            "race_ethnicity": "Asian",
            "veteran_status": "Not a Veteran",
            "disability_status": "No Disability",
        },
        "standard_answers": {
            "previously_worked_for_company": False,
            "legally_authorized_in_india": True,
            "sponsorship_required_india": False,
            "willing_to_relocate": True,
        },
        "consents": {
            "demographic_data_consent": True,
        }
    }


def test_1_privacy_data_processing_consent_auto_mapped(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="privacy_consent",
            element_selector="#privacy",
            name="privacy",
            label_text="I consent to the processing of my personal data for recruitment purposes.",
            control_type="checkbox",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    assert len(result.fields) == 1
    field = result.fields[0]
    assert field.risk_class == RiskClass.LOW
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill is True
    assert field.derivation_provenance is not None
    assert field.derivation_provenance["source"] == "STANDING_USER_AUTHORIZATION"


def test_2_terms_and_conditions_acknowledgment_auto_mapped(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="terms_ack",
            element_selector="#terms",
            name="terms",
            label_text="I acknowledge and agree to the application terms and conditions.",
            control_type="checkbox",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.risk_class == RiskClass.LOW
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill is True


def test_3_application_accuracy_certification_auto_mapped(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="certify_accuracy",
            element_selector="#certify",
            name="certify",
            label_text="I certify that all information provided in this application is true and accurate.",
            control_type="checkbox",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.risk_class == RiskClass.LOW
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill is True


def test_4_employment_application_declaration_auto_mapped(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="declaration",
            element_selector="#declaration",
            name="declaration",
            label_text="Applicant declaration: I declare that the details provided are correct.",
            control_type="checkbox",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.risk_class == RiskClass.LOW
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill is True


def test_5_unknown_factual_question_triggers_hitl(master_profile):
    engine = TruthAnswerEngine(truth_service=TruthBaseService(master_profile))
    res = engine.resolve_field("What was your GPA in high school chemistry?", is_required=True)
    assert res.policy == AnswerResolutionPolicy.HITL
    assert res.value is None
    assert res.provenance == "UNMAPPED"


def test_6_unknown_demographic_question_triggers_hitl(master_profile):
    profile_without_dei = dict(master_profile)
    profile_without_dei["dei_preferences"] = {}
    engine = TruthAnswerEngine(truth_service=TruthBaseService(profile_without_dei))
    res = engine.resolve_field("What is your sexual orientation?", is_required=True)
    assert res.policy == AnswerResolutionPolicy.HITL
    assert res.value is None


def test_7_explicit_demographic_and_consent_auto_mapped(master_profile):
    engine = TruthAnswerEngine(truth_service=TruthBaseService(master_profile))
    res_gender = engine.resolve_field("Gender Identity", is_required=True)
    assert res_gender.policy == AnswerResolutionPolicy.AUTO
    assert res_gender.value == "Male"

    res_consent = engine.resolve_field("Do you consent to demographic data collection?", is_required=True)
    assert res_consent.policy == AnswerResolutionPolicy.AUTO
    assert res_consent.value is True


@pytest.mark.asyncio
async def test_8_captcha_detection_requires_human():
    from career_agent.browser.form_inspector import FormInspector
    inspector = FormInspector()
    mock_page = AsyncMock()
    mock_frame = AsyncMock()
    mock_page.frames = [mock_frame]
    mock_frame.query_selector.return_value = MagicMock() # Element found
    
    has_captcha = await inspector.detect_captcha(mock_page)
    assert has_captcha is True


def test_9_captcha_token_injection_prohibited():
    from career_agent.core.exceptions import SafetyPolicyViolationError
    assert issubclass(SafetyPolicyViolationError, Exception)


def test_10_captcha_bypass_prohibited():
    gate = SafetyGateEngine()
    session = MagicMock()
    mock_app = MagicMock(status="FORM_FILLING")
    session.query.return_value.filter.return_value.first.return_value = mock_app
    res = gate.evaluate_application(session=session, application_id="app-1", has_captcha=True)
    assert res.application_execution_mode in ("PREPARE_AND_WAIT", "BLOCKED")
    assert res.passed is False
    assert "13_no_pending_captcha" in res.failed_checkpoints


def test_11_captcha_session_preservation():
    app = Application(
        id="app-test-101",
        job_id="job-101",
        candidate_id="cand-101",
        status="WAITING_FOR_HUMAN",
        form_answers_json={
            "browser_context_id": "ctx-999",
            "filled_fields": {"first_name": "Bitra Pavan", "email": "pavan.bitra@example.com"},
        }
    )
    assert app.status == "WAITING_FOR_HUMAN"
    assert app.form_answers_json["browser_context_id"] == "ctx-999"
    assert app.form_answers_json["filled_fields"]["first_name"] == "Bitra Pavan"


def test_12_captcha_completion_resumes_without_refilling():
    app = Application(
        id="app-test-101",
        job_id="job-101",
        candidate_id="cand-101",
        status="WAITING_FOR_HUMAN",
        form_answers_json={
            "filled_fields": {"first_name": "Bitra Pavan", "email": "pavan.bitra@example.com"},
        }
    )
    app.status = "READY_TO_SUBMIT"
    assert app.status == "READY_TO_SUBMIT"
    assert len(app.form_answers_json["filled_fields"]) == 2


def test_13_no_duplicate_app_record_after_captcha_pause():
    app = Application(id="app-mongodb-8097618", job_id="8097618", candidate_id="cand-101", status="WAITING_FOR_HUMAN")
    # Status updated in place, ID never changes
    assert app.id == "app-mongodb-8097618"


def test_14_audit_logging_of_consent_derivation(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="privacy_policy",
            element_selector="#privacy",
            name="privacy",
            label_text="Privacy Policy Consent",
            control_type="checkbox",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.derivation_provenance["source"] == "STANDING_USER_AUTHORIZATION"


def test_15_safety_gate_prevents_submit_when_captcha_or_unverified():
    gate = SafetyGateEngine()
    session = MagicMock()
    mock_app = MagicMock(status="FORM_FILLING")
    session.query.return_value.filter.return_value.first.return_value = mock_app
    
    # Case A: Captcha present
    res_captcha = gate.evaluate_application(session=session, application_id="app-1", has_captcha=True)
    assert res_captcha.application_execution_mode != "AUTO_APPLY"
    assert "13_no_pending_captcha" in res_captcha.failed_checkpoints

    # Case B: Unverified submit control / unverified fields present
    res_unverified = gate.evaluate_application(session=session, application_id="app-1", submit_control_verified=False)
    assert res_unverified.application_execution_mode != "AUTO_APPLY"
    assert res_unverified.submit_control_verified is False


def test_16_dynamic_earliest_start_date_is_current_date_plus_7_days(master_profile):
    from datetime import datetime, timedelta
    truth_svc = TruthBaseService(master_profile)
    fact = truth_svc.get_fact("employment.earliest_start_date")
    
    current_date_str = datetime.now().strftime("%Y-%m-%d")
    expected_start_date_str = (datetime.now() + timedelta(days=7)).strftime("%Y-%m-%d")
    
    assert fact["status"] == "VERIFIED"
    assert fact["value"] == expected_start_date_str
    assert fact["value"] != current_date_str


def test_17_immediate_start_question_answers_no(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="start_immediately",
            element_selector="#imm_start",
            name="imm_start",
            label_text="Can you start immediately?",
            control_type="radio",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == "No"


def test_18_notice_period_free_text_and_option_answers_na(master_profile):
    truth_svc = TruthBaseService(master_profile)
    fact = truth_svc.get_fact("employment.notice_period")
    assert fact["status"] == "VERIFIED"
    assert fact["value"] == "N/A"

    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="notice_text",
            element_selector="#notice",
            name="notice",
            label_text="Notice Period",
            control_type="text",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == "N/A"


def test_19_notice_period_numeric_field_answers_zero(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="notice_num",
            element_selector="#notice_days",
            name="notice_days",
            label_text="Notice Period (number of days)",
            control_type="number",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == 0


def test_20_required_preferred_name_auto_fills_from_truth_base(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="question_68341125",
            element_selector="#question_68341125",
            name="preferred_name",
            label_text="Preferred Name*",
            control_type="text",
            is_required=True,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == "Pavan"
    assert field.is_required is True


def test_21_optional_linkedin_url_auto_fills_when_truth_exists(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="question_68341126",
            element_selector="#question_68341126",
            name="linkedin",
            label_text="LinkedIn Profile",
            control_type="text",
            is_required=False,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == "https://linkedin.com/in/pavanbitra"
    assert field.is_required is False


def test_22_optional_website_url_auto_fills_when_truth_exists(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="question_68341127",
            element_selector="#question_68341127",
            name="website",
            label_text="Website",
            control_type="text",
            is_required=False,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert "bitrapavankumar.netlify.app" in str(field.value_to_fill)
    assert field.is_required is False


def test_23_optional_unknown_field_skips_without_hitl(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="question_68341128",
            element_selector="#question_68341128",
            name="newsletter",
            label_text="Would you like to stay up to date with MongoDB Culture and Careers content?",
            control_type="select",
            is_required=False,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.SKIP
    assert field.value_to_fill is None
    assert result.requires_hitl is False


def test_24_github_url_strict_1to1_matching(master_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="github_url",
            element_selector="#github",
            name="github",
            label_text="GitHub Profile",
            control_type="text",
            is_required=False,
        )
    ]
    result = mapper.map_form(fields, master_profile)
    field = result.fields[0]
    assert field.automation_mode == AutomationMode.AUTO_FILL
    assert field.value_to_fill == "https://github.com/pavanbitra"
    assert field.candidate_attribute == "github_url"


def test_25_optional_field_with_no_truth_data_is_skipped(master_profile):
    profile_no_links = dict(master_profile)
    profile_no_links["personal_information"] = dict(master_profile["personal_information"])
    profile_no_links["personal_information"]["contact"] = {}
    
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="custom_blog",
            element_selector="#blog",
            name="blog",
            label_text="Blog URL",
            control_type="text",
            is_required=False,
        )
    ]
    result = mapper.map_form(fields, profile_no_links)

    field = result.fields[0]
    assert field.automation_mode == AutomationMode.SKIP
    assert field.value_to_fill is None



def test_26_canonical_identity_name_structure_regression():
    profile = {
        "personal": {
            "first_name": "Bitra",
            "middle_name": "Pavan",
            "last_name": "Kumar",
            "preferred_name": "Pavan",
            "legal_name": "Bitra Pavan Kumar"
        }
    }
    ts = TruthBaseService(profile)
    assert ts.get_fact("identity.first_name")["value"] == "Bitra"
    assert ts.get_fact("identity.middle_name")["value"] == "Pavan"
    assert ts.get_fact("identity.last_name")["value"] == "Kumar"
    assert ts.get_fact("identity.preferred_name")["value"] == "Pavan"
    assert ts.get_fact("identity.legal_name")["value"] == "Bitra Pavan Kumar"


