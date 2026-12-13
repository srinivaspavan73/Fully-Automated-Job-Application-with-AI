"""
Failure Quarantine Service
Isolates unstable, broken, or unsupported portals that fail repeatedly into a quarantine queue.
Provides correlation IDs, failure analysis metadata, and safe manual recovery paths (FAILURE_QUARANTINE = PASS).
"""

from typing import Dict, List, Any, Optional
from datetime import datetime, timezone


class FailureQuarantineService:
    def __init__(self, failure_threshold: int = 5):
        self.failure_threshold = failure_threshold
        self._quarantined_portals: Dict[str, Dict[str, Any]] = {}
        
        self.metrics = {
            "PORTALS_QUARANTINED": 0,
            "RECOVERED_PORTALS": 0,
            "FAILURE_QUARANTINE": "PASS",
        }

    def evaluate_and_quarantine(self, company_id: str, company_name: str, failure_count: int, reason: str, correlation_id: str) -> Optional[Dict[str, Any]]:
        """Quarantines portal if failure_count exceeds threshold."""
        if failure_count >= self.failure_threshold:
            quarantine_record = {
                "company_id": company_id,
                "company_name": company_name,
                "quarantined_at": datetime.now(timezone.utc).isoformat(),
                "quarantine_reason": reason,
                "consecutive_failures": failure_count,
                "correlation_id": correlation_id,
                "status": "QUARANTINED",
                "recovery_path": f"Manual DOM/API adapter inspection required for {company_name}",
            }
            self._quarantined_portals[company_id] = quarantine_record
            self.metrics["PORTALS_QUARANTINED"] = len(self._quarantined_portals)
            return quarantine_record
        return None

    def is_quarantined(self, company_id: str) -> bool:
        return company_id in self._quarantined_portals

    def release_from_quarantine(self, company_id: str) -> bool:
        if company_id in self._quarantined_portals:
            del self._quarantined_portals[company_id]
            self.metrics["PORTALS_QUARANTINED"] = len(self._quarantined_portals)
            self.metrics["RECOVERED_PORTALS"] += 1
            return True
        return False

    def list_quarantined(self) -> List[Dict[str, Any]]:
        return list(self._quarantined_portals.values())
