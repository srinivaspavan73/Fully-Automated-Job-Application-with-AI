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


def test_form_mapper_middle_name_phone_split_and_address_fields():
    mapper = FormMapper()
    profile = {
        "personal": {
            "first_name": "Pavan",
            "last_name": "Bitra",
            "email": "pavan@example.com",
            "phone": "+91 8555866173",
            "address": {
                "street_address": "123 Cyber Towers Rd",
                "city": "Hyderabad",
                "state": "Telangana",
                "country": "India",
                "postal_code": "500081",
            },
        }
    }
    fields = [
        FormFieldMetaData("mname", "#mname", "name--legalName--middleName", "Middle Name", "plain_text", is_required=False),
        FormFieldMetaData("ccode", "#ccode", "phoneNumber--countryPhoneCode", "Country/Territory Phone Code*", "plain_text", is_required=True),
        FormFieldMetaData("pnum", "#pnum", "phoneNumber--phoneNumber", "Phone Number*", "plain_text", is_required=True),
        FormFieldMetaData("pext", "#pext", "phoneNumber--extension", "Phone Extension", "plain_text", is_required=False),
        FormFieldMetaData("addr1", "#addr1", "address--addressLine1", "Address Line 1*", "plain_text", is_required=True),
        FormFieldMetaData("city", "#city", "address--city", "City*", "plain_text", is_required=True),
        FormFieldMetaData("zip", "#zip", "address--postalCode", "Postal Code*", "plain_text", is_required=True),
        FormFieldMetaData("hear", "#hear", "source--source", "How Did You Hear About Us?*", "plain_text", is_required=True),
    ]

    result = mapper.map_form(fields, profile)
    by_id = {f.field_id: f for f in result.fields}

    assert by_id["mname"].candidate_attribute == "middle_name"
    assert by_id["mname"].automation_mode == AutomationMode.SKIP
    assert by_id["pext"].candidate_attribute == "phone_extension"
    assert by_id["pext"].automation_mode == AutomationMode.SKIP
    assert by_id["pnum"].value_to_fill == "8555866173"
    assert by_id["addr1"].value_to_fill == "123 Cyber Towers Rd"
    assert by_id["city"].value_to_fill == "Hyderabad"
    assert by_id["zip"].value_to_fill == "500081"
    assert by_id["hear"].value_to_fill == "Company Career Site"


def test_form_mapper_flexible_rules_middle_address_and_company_history():
    mapper = FormMapper()
    profile = {
        "personal": {
            "first_name": "Bitra",
            "middle_name": None,
            "last_name": "Pavan Kumar",
            "email": "bitra@example.com",
            "phone": "+91 8555866173",
            "address": {
                "street_address": "Chanda Naik Nagar (Tanda), Appaya Society, Madhapur",
                "address_line_2": "Hitech City",
                "city": "Hyderabad",
                "state": "Telangana",
                "country": "India",
                "postal_code": "500081",
            },
        },
        "standard_answers": {
            "work_authorization_india": True,
            "work_authorization_us": True,
            "sponsorship_required": True,
            "notice_period_days": 15,
            "previously_worked_for_company": False,
            "previously_worked_companies": ["Cognizant"],
        },
    }

    # Case 1: Single street field + mandatory Middle Name + Cognizant
    fields_single_street = [
        FormFieldMetaData("mname", "#mname", "middleName", "Middle Name*", "plain_text", is_required=True),
        FormFieldMetaData("lname", "#lname", "lastName", "Last Name*", "plain_text", is_required=True),
        FormFieldMetaData("addr1", "#addr1", "addressLine1", "Address Line 1*", "plain_text", is_required=True),
        FormFieldMetaData("prev", "#prev", "formerEmployee", "Have you previously worked for Cognizant?", "radio", is_required=True),
        FormFieldMetaData("np", "#np", "noticePeriod", "Notice Period (number of days)", "number", is_required=True),
    ]
    res_cog = mapper.map_form(fields_single_street, profile, company_name="Cognizant")
    by_cog = {f.field_id: f for f in res_cog.fields}
    assert by_cog["mname"].value_to_fill == "Pavan"
    assert by_cog["lname"].value_to_fill == "Kumar"
    assert by_cog["addr1"].value_to_fill == "Chanda Naik Nagar (Tanda), Appaya Society, Madhapur, Hitech City"
    assert by_cog["prev"].value_to_fill == "Yes"
    assert by_cog["np"].value_to_fill == 15

    # Case 2: Optional Middle Name + separate Line 2 + non-Cognizant company
    fields_split = [
        FormFieldMetaData("mname", "#mname", "middleName", "Middle Name", "plain_text", is_required=False),
        FormFieldMetaData("lname", "#lname", "lastName", "Last Name*", "plain_text", is_required=True),
        FormFieldMetaData("addr1", "#addr1", "addressLine1", "Address Line 1*", "plain_text", is_required=True),
        FormFieldMetaData("addr2", "#addr2", "addressLine2", "Address Line 2", "plain_text", is_required=False),
        FormFieldMetaData("prev", "#prev", "formerEmployee", "Have you previously worked for Accenture?", "radio", is_required=True),
    ]
    res_acc = mapper.map_form(fields_split, profile, company_name="Accenture")
    by_acc = {f.field_id: f for f in res_acc.fields}
    assert by_acc["mname"].automation_mode == AutomationMode.SKIP
    assert by_acc["lname"].value_to_fill == "Pavan Kumar"
    assert by_acc["addr1"].value_to_fill == "Chanda Naik Nagar (Tanda), Appaya Society, Madhapur"
    assert by_acc["addr2"].value_to_fill == "Hitech City"
    assert by_acc["prev"].value_to_fill == "No"
