"""
Unit tests for FormMapper, Risk Policy Engine, and Semantic Mapping.
"""

import pytest
from career_agent.browser.form_inspector import FormFieldMetaData, FormOption
from career_agent.services.form_mapper import FormMapper, RiskClass, AutomationMode


@pytest.fixture
def sample_candidate_profile():
    return {
        "personal_information": {
            "name": "Jane Doe",
            "first_name": "Jane",
            "last_name": "Doe",
            "contact": {
                "email": "jane.doe@example.com",
                "phone": "+1-555-0199",
                "linkedin": "https://linkedin.com/in/janedoe",
                "github": "https://github.com/janedoe",
            },
            "location": "San Francisco, CA",
        },
        "work_authorization": {
            "authorized_us": True,
            "require_sponsorship": False,
        },
        "job_preferences": {
            "desired_salary": "$150,000",
            "notice_period": "2 weeks",
        },
        "dei_preferences": {
            "gender": "Female",
            "race_ethnicity": "Asian",
            "veteran_status": "I am not a protected veteran",
            "disability_status": "No, I do not have a disability",
        },
    }


def test_form_mapper_low_risk_contact_fields(sample_candidate_profile):
    mapper = FormMapper()
    fields = [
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
        FormFieldMetaData(
            field_id="phone",
            element_selector="#phone",
            name="phone",
            label_text="Phone Number",
            control_type="phone",
            is_required=False,
        ),
    ]

    result = mapper.map_form(fields, sample_candidate_profile, resume_path="/path/to/resume.pdf")

    assert len(result.fields) == 3
    assert result.auto_fillable_count == 3
    assert not result.requires_hitl
    assert result.can_auto_fill_all

    fname_mapped = result.fields[0]
    assert fname_mapped.risk_class == RiskClass.LOW
    assert fname_mapped.value_to_fill == "Jane"
    assert fname_mapped.automation_mode == AutomationMode.AUTO_FILL

    email_mapped = result.fields[1]
    assert email_mapped.risk_class == RiskClass.LOW
    assert email_mapped.value_to_fill == "jane.doe@example.com"
    assert email_mapped.automation_mode == AutomationMode.AUTO_FILL


def test_form_mapper_medium_risk_work_authorization(sample_candidate_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="work_auth",
            element_selector="#work_auth",
            name="work_auth",
            label_text="Are you legally authorized to work in the United States?",
            control_type="radio",
            is_required=True,
        )
    ]

    result = mapper.map_form(fields, sample_candidate_profile)
    assert len(result.fields) == 1
    mapped = result.fields[0]

    assert mapped.risk_class == RiskClass.MEDIUM
    assert mapped.confidence_score >= 0.90
    assert mapped.value_to_fill == "Yes"
    assert mapped.automation_mode == AutomationMode.AUTO_FILL


def test_form_mapper_high_risk_salary(sample_candidate_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="salary",
            element_selector="#salary",
            name="salary",
            label_text="What is your desired salary expectation?",
            control_type="text",
            is_required=True,
        )
    ]

    result = mapper.map_form(fields, sample_candidate_profile)
    assert len(result.fields) == 1
    mapped = result.fields[0]

    assert mapped.risk_class == RiskClass.HIGH
    assert mapped.confidence_score >= 0.95
    assert mapped.value_to_fill == "$150,000"
    assert mapped.automation_mode == AutomationMode.AUTO_FILL


def test_form_mapper_critical_risk_legal_agreement_triggers_hitl(sample_candidate_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="terms",
            element_selector="#terms",
            name="terms",
            label_text="I acknowledge and agree to the background check authorization and non-compete terms.",
            control_type="checkbox",
            is_required=True,
        )
    ]

    result = mapper.map_form(fields, sample_candidate_profile)
    assert len(result.fields) == 1
    mapped = result.fields[0]

    assert mapped.risk_class == RiskClass.CRITICAL
    assert mapped.automation_mode == AutomationMode.HUMAN_INTERVENTION
    assert result.requires_hitl
    assert not result.can_auto_fill_all
    assert any(reason in result.hitl_reasons for reason in ["CRITICAL_LEGAL_AGREEMENT_REVIEW", "CRITICAL_DANGEROUS_LEGAL_CLAUSE_REVIEW"])


def test_form_mapper_missing_required_resume_triggers_hitl(sample_candidate_profile):
    mapper = FormMapper()
    fields = [
        FormFieldMetaData(
            field_id="resume_upload",
            element_selector="#resume",
            name="resume",
            label_text="Attach Resume / CV",
            control_type="file",
            is_required=True,
        )
    ]

    result = mapper.map_form(fields, sample_candidate_profile, resume_path=None)
    assert len(result.fields) == 1
    mapped = result.fields[0]

    assert mapped.automation_mode == AutomationMode.HUMAN_INTERVENTION
    assert result.requires_hitl
    assert "MISSING_RESUME_FILE" in result.hitl_reasons
