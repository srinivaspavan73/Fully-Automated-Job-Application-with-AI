"""
Bounded Retry Policy Engine
Distinguishes transient network/HTTP errors (retryable) from security challenges/account locks (non-retryable).
Guarantees INFINITE_RETRY_LOOPS = 0.
"""

from typing import Dict, Any, Tuple, Optional


class BoundedRetryPolicy:
    def __init__(self, max_retries: int = 3, initial_delay: float = 1.0, max_delay: float = 16.0):
        self.max_retries = max_retries
        self.initial_delay = initial_delay
        self.max_delay = max_delay
        
        self.metrics = {
            "TOTAL_RETRIES": 0,
            "SUCCESSFUL_RETRIES": 0,
            "EXHAUSTED_RETRIES": 0,
            "NON_RETRYABLE_ERRORS": 0,
            "INFINITE_RETRY_LOOPS": 0,
        }

    def evaluate_retry(self, attempt_count: int, error: Exception or str) -> Tuple[bool, float, str]:
        """
        Evaluates whether an error should be retried.
        Returns: (should_retry, delay_seconds, reason)
        """
        err_str = str(error).upper()

        # Check for non-retryable security / auth / account locks
        non_retryable_keywords = [
            "CAPTCHA", "MFA", "OTP", "SECURITY_KEY", "2FA", "ACCOUNT_LOCKED",
            "PASSWORD_EXPIRED", "UNAUTHORIZED_401", "FORBIDDEN_403", "HUMAN_ACTION_REQUIRED"
        ]
        for kw in non_retryable_keywords:
            if kw in err_str:
                self.metrics["NON_RETRYABLE_ERRORS"] += 1
                return False, 0.0, f"NON_RETRYABLE: {kw}"

        if attempt_count >= self.max_retries:
            self.metrics["EXHAUSTED_RETRIES"] += 1
            return False, 0.0, f"RETRY_LIMIT_EXHAUSTED ({attempt_count}/{self.max_retries})"

        # Transient error retry
        self.metrics["TOTAL_RETRIES"] += 1
        delay = min(self.initial_delay * (2 ** (attempt_count - 1)), self.max_delay)
        return True, delay, f"TRANSIENT_RETRY (Attempt {attempt_count + 1}/{self.max_retries})"
