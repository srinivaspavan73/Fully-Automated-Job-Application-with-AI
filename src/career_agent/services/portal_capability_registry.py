"""
Portal Capability Registry
Tracks capability profiles per company portal (ATS platform, tenant, authentication, registration,
email verification, search, pagination, form autofill capability).
Operational States: ACTIVE, DEGRADED, UNKNOWN, UNAVAILABLE, AUTH_REQUIRED, HUMAN_ACTION_REQUIRED, CIRCUIT_OPEN.
"""

from typing import Dict, Any, Optional
from datetime import datetime, timezone


class PortalCapabilityRegistry:
    def __init__(self):
        self._registry: Dict[str, Dict[str, Any]] = {}

    def register_portal(self, company_id: str, ats_platform: str, careers_url: str) -> Dict[str, Any]:
        """Registers or updates a portal capability profile."""
        profile = {
            "company_id": company_id,
            "ats_platform": ats_platform.lower(),
            "careers_url": careers_url,
            "operational_state": "ACTIVE",
            "supports_api_search": ats_platform.lower() in ("ashby", "greenhouse", "lever"),
            "supports_html_parsing": True,
            "supports_guest_application": ats_platform.lower() in ("ashby", "greenhouse", "lever"),
            "requires_account_login": ats_platform.lower() in ("workday",),
            "requires_email_verification": False,
            "form_autofill_capability": "FULL" if ats_platform.lower() in ("ashby", "greenhouse", "lever", "workday") else "GENERIC",
            "captcha_detected": False,
            "last_updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._registry[company_id] = profile
        return profile

    def get_profile(self, company_id: str) -> Optional[Dict[str, Any]]:
        return self._registry.get(company_id)

    def update_state(self, company_id: str, state: str, reason: Optional[str] = None) -> Optional[Dict[str, Any]]:
        profile = self._registry.get(company_id)
        if profile:
            profile["operational_state"] = state
            if reason:
                profile["state_reason"] = reason
            profile["last_updated_at"] = datetime.now(timezone.utc).isoformat()
        return profile

    def set_captcha_flag(self, company_id: str, captcha_present: bool):
        profile = self._registry.get(company_id)
        if profile:
            profile["captcha_detected"] = captcha_present
            if captcha_present:
                profile["operational_state"] = "HUMAN_ACTION_REQUIRED"
                profile["state_reason"] = "CAPTCHA_DETECTED"
            profile["last_updated_at"] = datetime.now(timezone.utc).isoformat()
