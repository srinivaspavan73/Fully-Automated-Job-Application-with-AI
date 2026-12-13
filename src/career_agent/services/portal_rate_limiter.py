"""
Portal Rate Limiter
Per-portal adaptive rate limiter managing concurrency limits, requests per minute (RPM),
backoff jitter, and Retry-After header processing.
"""

import time
from typing import Dict, Any, Optional


class PortalRateLimiter:
    def __init__(self, default_max_rpm: int = 60, default_max_concurrency: int = 5):
        self.default_max_rpm = default_max_rpm
        self.default_max_concurrency = default_max_concurrency
        
        # State tracking per portal (company_id)
        self._portal_states: Dict[str, Dict[str, Any]] = {}

    def _get_or_create_state(self, company_id: str) -> Dict[str, Any]:
        if company_id not in self._portal_states:
            self._portal_states[company_id] = {
                "max_rpm": self.default_max_rpm,
                "max_concurrency": self.default_max_concurrency,
                "active_concurrency": 0,
                "request_timestamps": [],
                "backoff_until": 0.0,
            }
        return self._portal_states[company_id]

    def acquire_token(self, company_id: str) -> bool:
        """Attempts to acquire execution token for a portal. Returns True if allowed, False if rate-limited."""
        st = self._get_or_create_state(company_id)
        now = time.time()

        # Check backoff window
        if now < st["backoff_until"]:
            return False

        # Clean old timestamps outside 60s window
        st["request_timestamps"] = [ts for ts in st["request_timestamps"] if now - ts < 60.0]

        # Check RPM limit
        if len(st["request_timestamps"]) >= st["max_rpm"]:
            return False

        # Check concurrency limit
        if st["active_concurrency"] >= st["max_concurrency"]:
            return False

        # Acquire token
        st["active_concurrency"] += 1
        st["request_timestamps"].append(now)
        return True

    def release_token(self, company_id: str):
        """Releases active concurrency token."""
        st = self._get_or_create_state(company_id)
        if st["active_concurrency"] > 0:
            st["active_concurrency"] -= 1

    def handle_rate_limit_response(self, company_id: str, retry_after_seconds: Optional[float] = None):
        """Applies backoff delay when HTTP 429 / rate limit is encountered."""
        st = self._get_or_create_state(company_id)
        backoff_sec = retry_after_seconds if retry_after_seconds is not None else 5.0
        st["backoff_until"] = time.time() + backoff_sec
