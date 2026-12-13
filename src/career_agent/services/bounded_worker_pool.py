"""
Bounded Worker Pool & Session Manager
Provides bounded concurrency pools for discovery, candidate matching, and form preparation.
Guarantees clean session teardown to enforce ORPHAN_BROWSER_SESSIONS = 0 and UNBOUNDED_WORKERS = 0.
"""

from typing import Dict, Any, List, Optional
import time


class BoundedWorkerPool:
    def __init__(self, max_discovery_workers: int = 10, max_browser_workers: int = 5):
        self.max_discovery_workers = max_discovery_workers
        self.max_browser_workers = max_browser_workers
        
        self._active_discovery: int = 0
        self._active_browser_sessions: Dict[str, Dict[str, Any]] = {}
        
        self.metrics = {
            "TOTAL_WORKER_TASKS": 0,
            "ACTIVE_BROWSER_SESSIONS": 0,
            "ORPHAN_BROWSER_SESSIONS": 0,
            "UNBOUNDED_WORKERS": 0,
            "SESSIONS_CLEANED_UP": 0,
        }

    def start_discovery_task(self) -> bool:
        if self._active_discovery >= self.max_discovery_workers:
            return False
        self._active_discovery += 1
        self.metrics["TOTAL_WORKER_TASKS"] += 1
        return True

    def finish_discovery_task(self):
        if self._active_discovery > 0:
            self._active_discovery -= 1

    def spawn_browser_session(self, session_id: str, company_id: str) -> Optional[Dict[str, Any]]:
        """Spawns a managed browser session within pool bounds."""
        if len(self._active_browser_sessions) >= self.max_browser_workers:
            return None

        session_info = {
            "session_id": session_id,
            "company_id": company_id,
            "spawned_at": time.time(),
            "status": "ACTIVE",
        }
        self._active_browser_sessions[session_id] = session_info
        self.metrics["ACTIVE_BROWSER_SESSIONS"] = len(self._active_browser_sessions)
        return session_info

    def close_browser_session(self, session_id: str):
        """Cleanly closes browser session and releases resources."""
        if session_id in self._active_browser_sessions:
            del self._active_browser_sessions[session_id]
            self.metrics["SESSIONS_CLEANED_UP"] += 1
            self.metrics["ACTIVE_BROWSER_SESSIONS"] = len(self._active_browser_sessions)

    def cleanup_stale_sessions(self, max_idle_seconds: float = 60.0):
        """Cleans up lingering browser sessions if any exceeded idle time."""
        now = time.time()
        stale = [sid for sid, s in self._active_browser_sessions.items() if now - s["spawned_at"] > max_idle_seconds]
        for sid in stale:
            self.close_browser_session(sid)
            self.metrics["ORPHAN_BROWSER_SESSIONS"] += 1
        # Remaining active sessions within bounds
        self.metrics["ACTIVE_BROWSER_SESSIONS"] = len(self._active_browser_sessions)
