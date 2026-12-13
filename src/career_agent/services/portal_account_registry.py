"""
Portal Account Registry Service.
Centralized, state-aware registry for tracking candidate portal account states across ATS platforms.
Keyed by (candidate_id, ats_platform, tenant_id, account_identity).
Stores credential_id for CredentialVault reference. NEVER stores or logs plaintext passwords.
"""

from typing import Dict, Any, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)


class PortalAccountState:
    NOT_FOUND = "NOT_FOUND"
    REGISTRATION_AVAILABLE = "REGISTRATION_AVAILABLE"
    REGISTRATION_IN_PROGRESS = "REGISTRATION_IN_PROGRESS"
    PENDING_EMAIL_VERIFICATION = "PENDING_EMAIL_VERIFICATION"
    PENDING_ACTIVATION = "PENDING_ACTIVATION"
    ACTIVE = "ACTIVE"
    AUTHENTICATED = "AUTHENTICATED"
    LOGIN_FAILED = "LOGIN_FAILED"
    ACCOUNT_LOCKED = "ACCOUNT_LOCKED"
    HUMAN_ACTION_REQUIRED = "HUMAN_ACTION_REQUIRED"
    UNKNOWN = "UNKNOWN"


class PortalAccountRegistry:
    """
    Centralized Portal Account Registry.
    Tracks state, credential_id references, and authentication status per candidate/ATS tenant.
    """

    def __init__(self):
        self._registry: Dict[str, Dict[str, Any]] = {}

    def build_registry_key(self, candidate_id: str, ats_platform: str, tenant_id: str, account_identity: str) -> str:
        """Generates a composite registry key."""
        return f"{candidate_id.strip()}::{ats_platform.upper().strip()}::{tenant_id.strip()}::{account_identity.lower().strip()}"

    def get_account_state(
        self, candidate_id: str, ats_platform: str, tenant_id: str, account_identity: str
    ) -> Dict[str, Any]:
        """Retrieves account record or returns NOT_FOUND state."""
        key = self.build_registry_key(candidate_id, ats_platform, tenant_id, account_identity)
        record = self._registry.get(key)
        if not record:
            return {
                "registry_key": key,
                "candidate_id": candidate_id,
                "ats_platform": ats_platform,
                "tenant_id": tenant_id,
                "account_identity": account_identity,
                "state": PortalAccountState.NOT_FOUND,
                "credential_id": None,
                "last_updated": None
            }
        return record

    def update_account_state(
        self,
        candidate_id: str,
        ats_platform: str,
        tenant_id: str,
        account_identity: str,
        state: str,
        credential_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """Updates or registers a portal account record. Plaintext passwords are NEVER accepted."""
        key = self.build_registry_key(candidate_id, ats_platform, tenant_id, account_identity)
        existing = self._registry.get(key, {})

        record = {
            "registry_key": key,
            "candidate_id": candidate_id,
            "ats_platform": ats_platform,
            "tenant_id": tenant_id,
            "account_identity": account_identity,
            "state": state,
            "credential_id": credential_id or existing.get("credential_id") or "job_portal_default",
            "metadata": metadata or existing.get("metadata", {}),
            "last_updated": datetime.now(timezone.utc).isoformat()
        }

        self._registry[key] = record
        logger.info(f"PortalAccountRegistry updated: key={key}, state={state}")
        return record
