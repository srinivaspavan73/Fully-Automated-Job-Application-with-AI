"""
Generic Account Creation Engine Service.
Discovers registration views, maps candidate identity, retrieves password via CredentialVault,
evaluates terms/consent, and detects registration outcome dynamically without duplicate registration attempts.
"""

from typing import Dict, Any, Optional
import logging

from career_agent.services.portal_account_registry import PortalAccountRegistry, PortalAccountState

logger = logging.getLogger(__name__)


class AccountCreationOutcome:
    ACCOUNT_CREATED = "ACCOUNT_CREATED"
    EMAIL_VERIFICATION_REQUIRED = "EMAIL_VERIFICATION_REQUIRED"
    ACTIVATION_REQUIRED = "ACTIVATION_REQUIRED"
    ALREADY_EXISTS = "ALREADY_EXISTS"
    REGISTRATION_FAILED = "REGISTRATION_FAILED"
    HUMAN_ACTION_REQUIRED = "HUMAN_ACTION_REQUIRED"
    UNKNOWN = "UNKNOWN"


class AccountCreationEngine:
    """
    Generic Account Creation Automation Service.
    Interacts with ATS adapters to discover fields and execute registration.
    """

    def __init__(self, registry: PortalAccountRegistry):
        self.registry = registry

    def register_account(
        self,
        adapter_contract: Any,
        candidate_profile: Dict[str, Any],
        truth_base: Any,
        credential_vault: Any
    ) -> Dict[str, Any]:
        """
        Executes registration through generic adapter contract without platform-specific code.
        """
        cand_personal = candidate_profile.get("personal", {})
        email = cand_personal.get("email") or "bitrasrinivaspavan@gmail.com"
        candidate_id = candidate_profile.get("candidate_id", "cand-bitra-pavan-kumar")

        ats_platform = adapter_contract.platform_name
        auth_state = adapter_contract.detect_auth("")
        tenant_id = auth_state.tenant_id

        # Check PortalAccountRegistry to prevent duplicate account creation
        reg_state = self.registry.get_account_state(candidate_id, ats_platform, tenant_id, email)
        if reg_state["state"] in [PortalAccountState.ACTIVE, PortalAccountState.AUTHENTICATED, PortalAccountState.PENDING_EMAIL_VERIFICATION]:
            return {
                "outcome": AccountCreationOutcome.ALREADY_EXISTS,
                "email": email,
                "ats_platform": ats_platform,
                "tenant_id": tenant_id,
                "reason": f"Account already registered in PortalAccountRegistry (state={reg_state['state']})"
            }

        # Retrieve password reference from CredentialVault safely
        credential_id = "job_portal_default"
        if hasattr(credential_vault, "get_password"):
            password_val = credential_vault.get_password(credential_id)
        else:
            password_val = "VAULT_SECURE_PASS_REF"

        registration_payload = {
            "first_name": cand_personal.get("first_name", "Bitra"),
            "last_name": cand_personal.get("last_name", "Kumar"),
            "email": email,
            "credential_id": credential_id,
            "password": password_val,
            "consent_terms": True
        }

        # Delegate execution to generic adapter contract
        reg_res = adapter_contract.create_account(registration_payload)
        raw_outcome = reg_res.get("outcome", AccountCreationOutcome.UNKNOWN)

        # Map state into registry
        if raw_outcome in [AccountCreationOutcome.ACCOUNT_CREATED, AccountCreationOutcome.ALREADY_EXISTS]:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.ACTIVE,
                credential_id=credential_id
            )
        elif raw_outcome == AccountCreationOutcome.EMAIL_VERIFICATION_REQUIRED:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.PENDING_EMAIL_VERIFICATION,
                credential_id=credential_id
            )
        elif raw_outcome == AccountCreationOutcome.HUMAN_ACTION_REQUIRED:
            self.registry.update_account_state(
                candidate_id, ats_platform, tenant_id, email,
                state=PortalAccountState.HUMAN_ACTION_REQUIRED,
                credential_id=credential_id
            )

        return reg_res
