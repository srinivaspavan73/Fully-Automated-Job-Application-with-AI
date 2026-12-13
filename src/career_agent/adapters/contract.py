"""
Base ATS Adapter Contract Interface.
Defines the unified lifecycle contract that all ATS adapters
must implement to decouple platform mechanics from the generic orchestrator.
"""

from abc import ABC, abstractmethod
from typing import Dict, Any, List, Optional
from pydantic import BaseModel, Field


class AdapterJobRecord(BaseModel):
    company_id: str
    company_name: str
    title: str
    location: str
    job_url: str
    source_url: str
    source_type: str
    ats_platform: str
    external_job_id: str
    description: str
    discovered_at: str


class AdapterAuthState(BaseModel):
    ats_platform: str
    tenant_id: str
    account_state: str  # NOT_FOUND, REGISTRATION_AVAILABLE, ACTIVE, etc.
    requires_auth: bool
    requires_registration: bool
    requires_email_verification: bool
    auth_mechanism: str  # FORM_BASED, OAuth, NONE, etc.


class AdapterFormElement(BaseModel):
    field_id: str
    label: str
    type: str  # text, select, radio, checkbox, file, textarea
    required: bool
    options: List[str] = Field(default_factory=list)
    placeholder: str = ""
    aria_label: str = ""
    dom_selector: str = ""
    current_value: Optional[Any] = None


class BaseATSAdapterContract(ABC):
    """
    Unified Lifecycle Adapter Contract Interface.
    Encapsulates all platform-specific DOM, API, and view mechanics.
    """

    @property
    @abstractmethod
    def platform_name(self) -> str:
        """Returns the platform identifier string."""
        pass

    @abstractmethod
    def search_jobs(self, query: str, filters: Optional[Dict[str, Any]] = None) -> List[AdapterJobRecord]:
        """Discovers and returns normalized job records matching query and filters."""
        pass

    @abstractmethod
    def open_job(self, job_url: str) -> Dict[str, Any]:
        """Navigates to job application page and returns initial DOM/page state."""
        pass

    @abstractmethod
    def detect_auth(self, job_url: str) -> AdapterAuthState:
        """Detects authentication requirement, tenant identity, and account availability."""
        pass

    @abstractmethod
    def create_account(self, registration_payload: Dict[str, Any]) -> Dict[str, Any]:
        """Executes account creation flow dynamically using candidate payload."""
        pass

    @abstractmethod
    def login(self, credential_payload: Dict[str, Any]) -> Dict[str, Any]:
        """Executes login flow and returns session result."""
        pass

    @abstractmethod
    def detect_form(self, job_url: str) -> List[AdapterFormElement]:
        """Discovers all interactive form fields on the application form."""
        pass

    @abstractmethod
    def fill_field(self, field_id: str, value: Any) -> Dict[str, Any]:
        """Populates a form field and returns DOM commit verification state."""
        pass

    @abstractmethod
    def upload_resume(self, resume_path: str) -> Dict[str, Any]:
        """Uploads candidate resume and verifies committed upload state."""
        pass

    @abstractmethod
    def detect_challenge(self, page_state: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        """Detects security challenges (CAPTCHA, MFA, SMS OTP, Email verification)."""
        pass

    @abstractmethod
    def get_application_state(self) -> Dict[str, Any]:
        """Returns current application page state and submission readiness."""
        pass
