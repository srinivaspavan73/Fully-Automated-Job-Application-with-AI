"""
Generic Login Engine Service & Authenticated Session Validator.
Executes authentication through BaseATSAdapterContract, evaluates multi-signal observable session indicators,
and accurately classifies login outcomes without assuming specific portal selectors or SPA mechanics.
"""

from typing import Dict, Any, Optional
import logging

from career_agent.services.portal_account_registry import PortalAccountRegistry, PortalAccountState

logger = logging.getLogger(__name__)


class LoginOutcome:
    SUCCESSFUL_AUTHENTICATION = "SUCCESSFUL_AUTHENTICATION"
    INVALID_CREDENTIALS = "INVALID_CREDENTIALS"
    ACCOUNT_NOT_FOUND = "ACCOUNT_NOT_FOUND"
    ACCOUNT_UNVERIFIED = "ACCOUNT_UNVERIFIED"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    MFA_REQUIRED = "MFA_REQUIRED"
    CAPTCHA_REQUIRED = "CAPTCHA_REQUIRED"
    LOGIN_AUTOMATION_FAILURE = "LOGIN_AUTOMATION_FAILURE"
    HUMAN_ACTION_REQUIRED = "HUMAN_ACTION_REQUIRED"


class GenericLoginEngine:
    """
    Generic Authentication & Session Validation Automation Service.
    Interacts with ATS adapters to authenticate and verify observable session state.
    """

    def __init__(self, registry: PortalAccountRegistry):
        self.registry = registry

    def login_candidate(
        self,
        adapter_contract: Any,
        candidate_profile: Dict[str, Any],
        truth_base: Any,
        credential_vault: Any
    ) -> Dict[str, Any]:
        """
        Executes login through generic adapter contract and validates observable session state.
        """
        cand_personal = candidate_profile.get("personal", {})
        email = cand_personal.get("email") or "bitrasrinivaspavan@gmail.com"
        candidate_id = candidate_profile.get("candidate_id", "cand-bitra-pavan-kumar")

        ats_platform = adapter_contract.platform_name
        auth_state = adapter_contract.detect_auth("")
        tenant_id = auth_state.tenant_id

        # Query Registry
        account_rec = self.registry.get_account_state(candidate_id, ats_platform, tenant_id, email)

        # Retrieve password reference safely
        credential_id = "job_portal_default"
        if hasattr(credential_vault, "get_password"):
            password_val = credential_vault.get_password(credential_id)
        else:
            password_val = "VAULT_SECURE_PASS_REF"

        credential_payload = {
            "email": email,
            "credential_id": credential_id,
            "password": password_val
        }

        # Delegate login execution to adapter contract
        login_res = adapter_contract.login(credential_payload)
        raw_outcome = login_res.get("outcome", LoginOutcome.LOGIN_AUTOMATION_FAILURE)

        # Session Validation Signals
        signals = login_res.get("signals", {})
        auth_request_sent = signals.get("AUTH_REQUEST_SENT", True)
        auth_response_received = signals.get("AUTH_RESPONSE_RECEIVED", True)
        auth_session_established = signals.get("AUTH_SESSION_ESTABLISHED", False)
        authenticated_ui_detected = signals.get("AUTHENTICATED_UI_DETECTED", False)
        application_access_confirmed = signals.get("APPLICATION_ACCESS_CONFIRMED", False)

        is_authenticated = (
            auth_request_sent and
            auth_response_received and
            (auth_session_established or authenticated_ui_detected or application_access_confirmed)
        )

        if raw_outcome == LoginOutcome.SUCCESSFUL_AUTHENTICATION and is_authenticated:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.AUTHENTICATED,
                credential_id=credential_id
            )
            return {
                "outcome": LoginOutcome.SUCCESSFUL_AUTHENTICATION,
                "email": email,
                "ats_platform": ats_platform,
                "tenant_id": tenant_id,
                "session_established": True,
                "signals": signals,
                "reason": "Observable authenticated session verified successfully"
            }

        elif raw_outcome in [LoginOutcome.MFA_REQUIRED, LoginOutcome.CAPTCHA_REQUIRED]:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.HUMAN_ACTION_REQUIRED,
                credential_id=credential_id
            )
            return {
                "outcome": raw_outcome,
                "email": email,
                "ats_platform": ats_platform,
                "tenant_id": tenant_id,
                "session_established": False,
                "signals": signals,
                "reason": f"Security challenge ({raw_outcome}) requires human interaction"
            }

        elif raw_outcome == LoginOutcome.ACCOUNT_NOT_FOUND:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.NOT_FOUND,
                credential_id=credential_id
            )

        elif raw_outcome == LoginOutcome.INVALID_CREDENTIALS:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.LOGIN_FAILED,
                credential_id=credential_id
            )

        return login_res
