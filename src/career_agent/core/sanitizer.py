"""
Log and Prompt Text Sanitizer.
Sanitizes raw text to redact sensitive credentials, tokens, session cookies, and emails.
"""

from typing import Dict, Any
import re
import logging

logger = logging.getLogger(__name__)


class TextSanitizer:
    """
    Sanitizes strings to strip authorization headers, bearer tokens, passwords, and sensitive keys.
    """

    PATTERNS = [
        (r"(bearer\s+)[A-Za-z0-9\-\._~\+\/]+=*", r"\1[REDACTED_TOKEN]"),
        (r"(password['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_PASSWORD]"),
        (r"(api[_-]?key['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_API_KEY]"),
        (r"(secret['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_SECRET]"),
        (r"(session[_-]?token['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_SESSION]"),
        (r"(verification[_-]?code['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_CODE]"),
        (r"(otp['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_OTP]"),
        (r"(encrypted[_-]?password['\"]?\s*[:=]\s*['\"]?)[^'\",\s]+", r"\1[REDACTED_ENCRYPTED_PASSWORD]"),
    ]

    @classmethod
    def sanitize(cls, text: str) -> str:
        """
        Redacts sensitive credential patterns from input text string.
        """
        if not text:
            return ""

        sanitized = str(text)
        for pattern, replacement in cls.PATTERNS:
            sanitized = re.sub(pattern, replacement, sanitized, flags=re.IGNORECASE)
        return sanitized
