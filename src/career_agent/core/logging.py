import logging
import re
import sys
from typing import Any
from career_agent.core.config import settings

# Regex patterns for identifying sensitive credentials and PII in log records
SENSITIVE_PATTERNS = [
    # Passwords / Keys / Tokens
    (re.compile(r'(?i)(password|secret|token|api_key|authorization|bearer|auth|pwd)\s*=\s*[\'"]?([^\s\'"]+)[\'"]?'), r'\1=[REDACTED]'),
    (re.compile(r'(?i)bearer\s+[a-zA-Z0-9\-\._~\+\/]+=*', re.IGNORECASE), 'Bearer [REDACTED]'),
    # Email addresses
    (re.compile(r'[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+'), '[EMAIL_REDACTED]'),
    # Phone numbers (Simple international/domestic match)
    (re.compile(r'\+?\d{1,4}?[-.\s]?\(?\d{1,3}?\)?[-.\s]?\d{1,4}[-.\s]?\d{1,4}[-.\s]?\d{1,9}'), '[PHONE_REDACTED]'),
]


class SensitiveDataFilter(logging.Filter):
    """
    Filter that redacts sensitive information such as passwords, API keys, emails, and phone numbers.
    """
    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.msg, str):
            record.msg = self.redact(record.msg)
        if record.args:
            if isinstance(record.args, dict):
                record.args = {k: self.redact(v) if isinstance(v, str) else v for k, v in record.args.items()}
            elif isinstance(record.args, tuple):
                record.args = tuple(self.redact(arg) if isinstance(arg, str) else arg for arg in record.args)
        return True

    @staticmethod
    def redact(text: Any) -> str:
        if not isinstance(text, str):
            return text
        redacted_text = text
        for pattern, replacement in SENSITIVE_PATTERNS:
            redacted_text = pattern.sub(replacement, redacted_text)
        return redacted_text


def setup_logging() -> logging.Logger:
    """
    Configures standard application logging with sensitive data redaction filter.
    """
    logger = logging.getLogger("career_agent")
    logger.setLevel(getattr(logging, settings.LOG_LEVEL.upper(), logging.INFO))
    
    # Avoid duplicate handlers
    if not logger.handlers:
        handler = logging.StreamHandler(sys.stdout)
        formatter = logging.Formatter(
            "[%(asctime)s] [%(levelname)s] [%(name)s:%(filename)s:%(lineno)d] - %(message)s"
        )
        handler.setFormatter(formatter)
        handler.addFilter(SensitiveDataFilter())
        logger.addHandler(handler)
        
    return logger


logger = setup_logging()
