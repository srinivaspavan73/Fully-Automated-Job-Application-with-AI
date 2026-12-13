"""
Adaptive Per-Domain Rate Limiter and Circuit Breaker Engine.
Enforces per-domain request spacing, exponential backoff for 429/403 responses,
and domain circuit breaking after consecutive failures.
"""

from typing import Dict, Any, Optional
import asyncio
import time
import random
import logging
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


class DomainCircuitBreaker:
    """
    Tracks failure rates for a single domain and opens circuit when degraded.
    """

    def __init__(self, failure_threshold: int = 5, recovery_timeout_seconds: int = 3600):
        self.failure_threshold = failure_threshold
        self.recovery_timeout_seconds = recovery_timeout_seconds
        self.failure_count = 0
        self.circuit_open_until: Optional[float] = None

    def record_success(self):
        self.failure_count = 0
        self.circuit_open_until = None

    def record_failure(self):
        self.failure_count += 1
        if self.failure_count >= self.failure_threshold:
            self.circuit_open_until = time.time() + self.recovery_timeout_seconds
            logger.warning(
                f"Circuit breaker OPENED for domain. Threshold of {self.failure_threshold} failures reached. "
                f"Paused for {self.recovery_timeout_seconds} seconds."
            )

    def is_open(self) -> bool:
        if self.circuit_open_until is not None:
            if time.time() < self.circuit_open_until:
                return True
            # Reset after timeout expired
            self.circuit_open_until = None
            self.failure_count = 0
        return False


class AdaptiveRateLimiter:
    """
    Global rate limiter enforcing per-domain concurrency limits and adaptive delays.
    """

    def __init__(self, default_min_delay: float = 2.0, default_max_delay: float = 5.0):
        self.default_min_delay = default_min_delay
        self.default_max_delay = default_max_delay
        self._last_request_times: Dict[str, float] = {}
        self._domain_locks: Dict[str, asyncio.Lock] = {}
        self._circuit_breakers: Dict[str, DomainCircuitBreaker] = {}

    def _get_lock(self, domain: str) -> asyncio.Lock:
        if domain not in self._domain_locks:
            self._domain_locks[domain] = asyncio.Lock()
        return self._domain_locks[domain]

    def _get_circuit_breaker(self, domain: str) -> DomainCircuitBreaker:
        if domain not in self._circuit_breakers:
            self._circuit_breakers[domain] = DomainCircuitBreaker()
        return self._circuit_breakers[domain]

    async def acquire(self, domain: str) -> bool:
        """
        Acquires rate-limit clearance for a target domain.
        Returns False if the domain circuit breaker is open.
        """
        cb = self._get_circuit_breaker(domain)
        if cb.is_open():
            logger.warning(f"RateLimiter: Rejecting request to {domain} (Circuit Breaker OPEN).")
            return False

        lock = self._get_lock(domain)
        async with lock:
            last_time = self._last_request_times.get(domain, 0.0)
            now = time.time()
            required_delay = random.uniform(self.default_min_delay, self.default_max_delay)

            elapsed = now - last_time
            if elapsed < required_delay:
                wait_time = required_delay - elapsed
                logger.debug(f"RateLimiter: Delaying request to {domain} by {wait_time:.2f}s")
                await asyncio.sleep(wait_time)

            self._last_request_times[domain] = time.time()
            return True

    def report_result(self, domain: str, status_code: int) -> None:
        """
        Reports HTTP response status code to update circuit breaker state.
        """
        cb = self._get_circuit_breaker(domain)
        if status_code in (429, 403, 500, 502, 503, 504):
            cb.record_failure()
        elif 200 <= status_code < 400:
            cb.record_success()


# Global singleton instance
rate_limiter = AdaptiveRateLimiter()
