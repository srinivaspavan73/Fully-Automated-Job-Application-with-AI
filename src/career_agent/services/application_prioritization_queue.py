"""
Application Prioritization Queue
Ranks matching job applications by composite score (match, freshness, execution readiness, portal health).
Enforces canonical application identity lock (candidate_id::canonical_job_id) to guarantee zero duplicate application attempts.
"""

from typing import Dict, List, Any, Optional
from datetime import datetime, timezone
import heapq


class ApplicationPrioritizationQueue:
    def __init__(self):
        self._queue: List[Any] = []
        self._locked_identities: Dict[str, Dict[str, Any]] = {}  # key: candidate_id::canonical_job_id
        
        self.metrics = {
            "QUEUED_APPLICATIONS": 0,
            "PROCESSED_APPLICATIONS": 0,
            "BLOCKED_DUPLICATE_ATTEMPTS": 0,
            "DUPLICATE_APPLICATIONS_ENQUEUED": 0,
            "DUPLICATE_APPLICATION_ATTEMPTS": 0,  # Enqueued duplicates count (must be 0)
        }

    def enqueue(
        self,
        candidate_id: str,
        canonical_job: Dict[str, Any],
        match_score: float,
        freshness_score: float = 1.0,
        readiness_score: float = 1.0,
        portal_health_score: float = 1.0
    ) -> Optional[Dict[str, Any]]:
        """Enqueues an application if not already locked/attempted."""
        canon_job_id = canonical_job["canonical_job_id"]
        lock_key = f"{candidate_id}::{canon_job_id}"
        if lock_key in self._locked_identities:
            # Block duplicate application attempt! (DUPLICATE_APPLICATION_ATTEMPTS = 0 invariant)
            self.metrics["BLOCKED_DUPLICATE_ATTEMPTS"] += 1
            return None

        # Compute priority score: higher is better
        priority_score = (match_score * 0.45) + (freshness_score * 0.25) + (readiness_score * 0.20) + (portal_health_score * 0.10)
        
        app_entry = {
            "application_id": f"app_{lock_key}",
            "lock_key": lock_key,
            "candidate_id": candidate_id,
            "canonical_job_id": canon_job_id,
            "company_id": canonical_job.get("company_id", ""),
            "company_name": canonical_job.get("company_name", ""),
            "title": canonical_job.get("title", ""),
            "priority_score": round(priority_score, 4),
            "match_score": match_score,
            "status": "QUEUED",
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        }

        self._locked_identities[lock_key] = app_entry
        # Use negative priority for max-heap behavior with heapq
        heapq.heappush(self._queue, (-priority_score, len(self._queue), app_entry))
        self.metrics["QUEUED_APPLICATIONS"] += 1
        return app_entry

    def pop_highest_priority(self) -> Optional[Dict[str, Any]]:
        """Pops the highest priority queued application."""
        if not self._queue:
            return None
        neg_score, idx, entry = heapq.heappop(self._queue)
        entry["status"] = "IN_PROGRESS"
        self.metrics["PROCESSED_APPLICATIONS"] += 1
        return entry

    def is_already_queued_or_applied(self, candidate_id: str, canonical_job_id: str) -> bool:
        lock_key = f"{candidate_id}::{canonical_job_id}"
        return lock_key in self._locked_identities

    def total_queued(self) -> int:
        return len(self._queue)
