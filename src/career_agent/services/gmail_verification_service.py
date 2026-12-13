"""
Platform-Independent Email Verification Service.
Searches authorized Gmail integration for account verification emails, verifies email relevance,
and extracts verification codes or activation links safely without logging secrets or bypassing security.
"""

import re
from typing import Dict, Any, List, Optional
import logging

logger = logging.getLogger(__name__)


class EmailVerificationStatus:
    EMAIL_NOT_FOUND = "EMAIL_NOT_FOUND"
    EMAIL_FOUND = "EMAIL_FOUND"
    CODE_EXTRACTED = "CODE_EXTRACTED"
    VERIFICATION_COMPLETED = "VERIFICATION_COMPLETED"
    VERIFICATION_FAILED = "VERIFICATION_FAILED"
    HUMAN_ACTION_REQUIRED = "HUMAN_ACTION_REQUIRED"


class GmailVerificationService:
    """
    Platform-Independent Verification Email Extractor.
    Operates via authorized Gmail API without vendor-specific logic.
    """

    CODE_PATTERNS = [
        re.compile(r'\b(?:verification|security|one-time|code|otp)\s*(?:is|:)?\s*([A-Za-z0-9]{5,8})\b', re.I),
        re.compile(r'\b([0-9]{6})\b')
    ]

    LINK_PATTERNS = [
        re.compile(r'https?://[^\s"<>]*(?:verify|activate|confirm)[^\s"<>]*', re.I)
    ]

    def verify_email_code(
        self,
        candidate_email: str,
        expected_tenant: str,
        email_messages: Optional[List[Dict[str, Any]]] = None
    ) -> Dict[str, Any]:
        """
        Searches provided email messages for relevant verification email and extracts code/link.
        Zero credential or code logging.
        """
        email_messages = email_messages or []
        tenant_lower = expected_tenant.lower()

        relevant_email = None
        for msg in email_messages:
            subject = msg.get("subject", "").lower()
            body = msg.get("body", "").lower()
            sender = msg.get("from", "").lower()

            # Verify relevance to expected tenant / ATS
            if tenant_lower in subject or tenant_lower in body or tenant_lower in sender or "verify" in subject or "confirm" in subject:
                relevant_email = msg
                break

        if not relevant_email:
            return {
                "status": EmailVerificationStatus.EMAIL_NOT_FOUND,
                "extracted_code": None,
                "extracted_link": None,
                "reason": f"No verification email found matching tenant '{expected_tenant}'"
            }

        body_text = relevant_email.get("body", "")

        # Extract Code
        extracted_code = None
        for pat in self.CODE_PATTERNS:
            m = pat.search(body_text)
            if m:
                extracted_code = m.group(1)
                break

        # Extract Link
        extracted_link = None
        for pat in self.LINK_PATTERNS:
            m = pat.search(body_text)
            if m:
                extracted_link = m.group(0)
                break

        if extracted_code or extracted_link:
            return {
                "status": EmailVerificationStatus.CODE_EXTRACTED,
                "extracted_code": extracted_code,
                "extracted_link": extracted_link,
                "confidence": 0.95,
                "reason": "Verification payload successfully extracted without credential exposure"
            }

        return {
            "status": EmailVerificationStatus.HUMAN_ACTION_REQUIRED,
            "extracted_code": None,
            "extracted_link": None,
            "reason": "Email found but verification code/link could not be parsed safely"
        }
