"""
Test ATS Adapter Implementation for Zero-Core-Change Architectural Proof.
Simulates a brand-new, previously unseen ATS platform with custom job search, auth flow,
registration flow, form structure, field identifiers, and security challenges.
Implements BaseATSAdapterContract without requiring any modifications to generic core code.
"""

from typing import Dict, Any, List, Optional
from career_agent.adapters.contract import (
    BaseATSAdapterContract, AdapterJobRecord, AdapterAuthState, AdapterFormElement
)
from career_agent.services.account_creation_engine import AccountCreationOutcome
from career_agent.services.generic_login_engine import LoginOutcome


class TestATSAdapter(BaseATSAdapterContract):
    """
    Brand-New Unseen ATS Adapter Implementation.
    Demonstrates zero-core-change pluggability.
    """

    def __init__(self, tenant_id: str = "nova_corp", requires_auth: bool = True, challenge_type: str = "NONE"):
        self._tenant_id = tenant_id
        self._requires_auth = requires_auth
        self._challenge_type = challenge_type
        self._account_created = False
        self._logged_in = False
        self._fields_filled: Dict[str, Any] = {}
        self._resume_uploaded = False

    @property
    def platform_name(self) -> str:
        return "TEST_ATS"

    def search_jobs(self, query: str, filters: Optional[Dict[str, Any]] = None) -> List[AdapterJobRecord]:
        return [
            AdapterJobRecord(
                company_id=f"comp_{self._tenant_id}",
                company_name="NovaCorp Systems",
                title=f"Senior Systems Architect ({query})",
                location="Hyderabad, India",
                job_url=f"https://novacorp.testats.io/jobs/view/4040",
                source_url=f"https://novacorp.testats.io/jobs",
                source_type="TEST_PORTAL",
                ats_platform="TEST_ATS",
                external_job_id="test_req_4040",
                description="Custom test ATS requisition description",
                discovered_at="2026-09-08T02:45:00Z"
            )
        ]

    def open_job(self, job_url: str) -> Dict[str, Any]:
        return {
            "page_loaded": True,
            "job_url": job_url,
            "title": "Senior Systems Architect",
            "dom_ready": True
        }

    def detect_auth(self, job_url: str) -> AdapterAuthState:
        return AdapterAuthState(
            ats_platform="TEST_ATS",
            tenant_id=self._tenant_id,
            account_state="NOT_FOUND" if not self._account_created else "ACTIVE",
            requires_auth=self._requires_auth,
            requires_registration=not self._account_created if self._requires_auth else False,
            requires_email_verification=False,
            auth_mechanism="TEST_PORTAL_AUTH"
        )

    def create_account(self, registration_payload: Dict[str, Any]) -> Dict[str, Any]:
        self._account_created = True
        return {
            "outcome": AccountCreationOutcome.ACCOUNT_CREATED,
            "email": registration_payload.get("email"),
            "ats_platform": "TEST_ATS",
            "tenant_id": self._tenant_id
        }

    def login(self, credential_payload: Dict[str, Any]) -> Dict[str, Any]:
        if credential_payload.get("password") == "SECURE_VAULT_PASS_REF":
            self._logged_in = True
            return {
                "outcome": LoginOutcome.SUCCESSFUL_AUTHENTICATION,
                "email": credential_payload.get("email"),
                "signals": {
                    "AUTH_REQUEST_SENT": True,
                    "AUTH_RESPONSE_RECEIVED": True,
                    "AUTH_SESSION_ESTABLISHED": True,
                    "AUTHENTICATED_UI_DETECTED": True,
                    "APPLICATION_ACCESS_CONFIRMED": True
                }
            }
        return {"outcome": LoginOutcome.INVALID_CREDENTIALS, "signals": {}}

    def detect_form(self, job_url: str) -> List[AdapterFormElement]:
        return [
            AdapterFormElement(field_id="first_name", label="First Name", type="text", required=True),
            AdapterFormElement(field_id="last_name", label="Last Name", type="text", required=True),
            AdapterFormElement(field_id="email", label="Email", type="text", required=True),
            AdapterFormElement(field_id="phone", label="Phone", type="text", required=True),
            AdapterFormElement(field_id="custom_test_field", label="Preferred System Architecture", type="text", required=False)
        ]

    def fill_field(self, field_id: str, value: Any) -> Dict[str, Any]:
        self._fields_filled[field_id] = value
        return {"field_id": field_id, "committed": True, "value": value}

    def upload_resume(self, resume_path: str) -> Dict[str, Any]:
        self._resume_uploaded = True
        return {"uploaded": True, "resume_path": resume_path}

    def detect_challenge(self, page_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        if self._challenge_type != "NONE":
            return {"has_challenge": True, "challenge_type": self._challenge_type}
        return {"has_challenge": False, "challenge_type": "NONE"}

    def get_application_state(self) -> Dict[str, Any]:
        return {"ready_to_submit": True, "fields_filled_count": len(self._fields_filled)}
