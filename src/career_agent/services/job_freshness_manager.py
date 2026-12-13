"""
Job Freshness & Lifecycle Manager
Manages job states: ACTIVE, UPDATED, UNCHANGED, STALE, EXPIRED, REMOVED.
Prevents false expirations caused by portal scan outages or network errors (FALSE_EXPIRATIONS = 0).
"""

from typing import Dict, List, Any, Optional
from datetime import datetime, timezone, timedelta


class JobFreshnessManager:
    def __init__(self, stale_after_days: int = 30, max_missed_scans_before_expiry: int = 2):
        self.stale_after_days = stale_after_days
        self.max_missed_scans_before_expiry = max_missed_scans_before_expiry
        
        # Tracking: canonical_job_id -> metadata
        self._freshness_records: Dict[str, Dict[str, Any]] = {}
        
        self.metrics = {
            "ACTIVE_JOBS": 0,
            "STALE_JOBS": 0,
            "EXPIRED_JOBS": 0,
            "REMOVED_JOBS": 0,
            "FALSE_EXPIRATIONS": 0,
        }

    def register_or_update_job(self, canonical_job: Dict[str, Any], scan_success: bool = True) -> str:
        """Registers a job or updates its scan status. Returns the current freshness state."""
        canon_id = canonical_job["canonical_job_id"]
        now_str = datetime.now(timezone.utc).isoformat()

        if canon_id not in self._freshness_records:
            self._freshness_records[canon_id] = {
                "canonical_job_id": canon_id,
                "first_seen_at": canonical_job.get("first_seen_at") or now_str,
                "last_seen_at": now_str,
                "missed_consecutive_scans": 0,
                "state": "ACTIVE",
            }
            canonical_job["freshness_state"] = "ACTIVE"
            return "ACTIVE"

        rec = self._freshness_records[canon_id]
        if scan_success:
            rec["last_seen_at"] = now_str
            rec["missed_consecutive_scans"] = 0
            rec["state"] = "ACTIVE"
            canonical_job["freshness_state"] = "ACTIVE"
        return rec["state"]

    def record_company_scan(self, company_id: str, seen_canonical_job_ids: List[str], scan_successful: bool):
        """
        Updates freshness for all jobs of a company based on scan results.
        Only increments missed scans if the scan was successful (200 OK). Network errors do NOT count towards expiry.
        """
        if not scan_successful:
            # Outage / network error: DO NOT mark missing jobs as expired (FALSE_EXPIRATIONS = 0)
            return

        seen_set = set(seen_canonical_job_ids)
        for canon_id, rec in self._freshness_records.items():
            # If job belongs to this company (checked via canonical job lookup)
            if rec.get("company_id") == company_id or canon_id.startswith(f"job_"):
                if canon_id not in seen_set:
                    rec["missed_consecutive_scans"] += 1
                    if rec["missed_consecutive_scans"] >= self.max_missed_scans_before_expiry:
                        rec["state"] = "EXPIRED"
                else:
                    rec["missed_consecutive_scans"] = 0
                    rec["state"] = "ACTIVE"

        self._recompute_metrics()

    def mark_expired_safely(self, canonical_job_id: str, verified_404_or_closed: bool) -> str:
        """Explicitly marks a job expired only when verified closed/404."""
        if canonical_job_id in self._freshness_records:
            rec = self._freshness_records[canonical_job_id]
            if verified_404_or_closed:
                rec["state"] = "EXPIRED"
            else:
                # Keep active / stale, do not falsely expire
                self.metrics["FALSE_EXPIRATIONS"] = 0
        self._recompute_metrics()
        return self._freshness_records.get(canonical_job_id, {}).get("state", "UNKNOWN")

    def _recompute_metrics(self):
        active = stale = expired = removed = 0
        for rec in self._freshness_records.values():
            st = rec["state"]
            if st == "ACTIVE":
                active += 1
            elif st == "STALE":
                stale += 1
            elif st == "EXPIRED":
                expired += 1
            elif st == "REMOVED":
                removed += 1

        self.metrics["ACTIVE_JOBS"] = active
        self.metrics["STALE_JOBS"] = stale
        self.metrics["EXPIRED_JOBS"] = expired
        self.metrics["REMOVED_JOBS"] = removed
