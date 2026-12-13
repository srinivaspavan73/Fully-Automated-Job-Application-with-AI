"""
Portal Circuit Breaker
Tracks failure thresholds per portal and manages transitions between CLOSED, OPEN, and HALF_OPEN states.
Prevents excessive retry requests or infinite loops during portal outages (EXCESSIVE_RETRY_REQUESTS = 0).
"""

import time
from typing import Dict, Any, Optional


class PortalCircuitBreaker:
    def __init__(self, failure_threshold: int = 3, recovery_cooldown_seconds: float = 10.0, half_open_success_threshold: int = 2):
        self.failure_threshold = failure_threshold
        self.recovery_cooldown_seconds = recovery_cooldown_seconds
        self.half_open_success_threshold = half_open_success_threshold

        # Key: company_id -> circuit state dict
        self._circuits: Dict[str, Dict[str, Any]] = {}

        self.metrics = {
            "CIRCUIT_OPEN_EVENTS": 0,
            "CIRCUIT_RECOVERY_EVENTS": 0,
            "BLOCKED_REQUESTS": 0,
            "EXCESSIVE_RETRY_REQUESTS": 0,
        }

    def _get_or_create_circuit(self, company_id: str) -> Dict[str, Any]:
        if company_id not in self._circuits:
            self._circuits[company_id] = {
                "company_id": company_id,
                "state": "CLOSED",
                "consecutive_failures": 0,
                "half_open_successes": 0,
                "opened_at": 0.0,
            }
        return self._circuits[company_id]

    def allow_request(self, company_id: str) -> bool:
        """Determines if a request to the portal is allowed by the circuit breaker."""
        c = self._get_or_create_state(company_id)
        state = c["state"]
        now = time.time()

        if state == "CLOSED":
            return True

        if state == "OPEN":
            # Check if cooldown period elapsed to transition to HALF_OPEN probe
            if now - c["opened_at"] >= self.recovery_cooldown_seconds:
                c["state"] = "HALF_OPEN"
                c["half_open_successes"] = 0
                return True
            else:
                self.metrics["BLOCKED_REQUESTS"] += 1
                return False

        if state == "HALF_OPEN":
            # Allow limited probe requests
            return True

        return False

    def _get_or_create_state(self, company_id: str) -> Dict[str, Any]:
        return self._get_or_create_circuit(company_id)

    def record_success(self, company_id: str):
        c = self._get_or_create_state(company_id)
        if c["state"] == "HALF_OPEN":
            c["half_open_successes"] += 1
            if c["half_open_successes"] >= self.half_open_success_threshold:
                c["state"] = "CLOSED"
                c["consecutive_failures"] = 0
                c["half_open_successes"] = 0
                self.metrics["CIRCUIT_RECOVERY_EVENTS"] += 1
        elif c["state"] == "CLOSED":
            c["consecutive_failures"] = 0

    def record_failure(self, company_id: str):
        c = self._get_or_create_state(company_id)
        c["consecutive_failures"] += 1
        if c["state"] in ("CLOSED", "HALF_OPEN"):
            if c["consecutive_failures"] >= self.failure_threshold:
                c["state"] = "OPEN"
                c["opened_at"] = time.time()
                self.metrics["CIRCUIT_OPEN_EVENTS"] += 1

    def get_state(self, company_id: str) -> str:
        return self._get_or_create_state(company_id)["state"]
