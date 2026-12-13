"""
Durable FSM Recovery Engine and Replay Guard.
Recovers interrupted application sessions and verifies anti-replay guarantees.
"""

from typing import Dict, Any, Optional
from datetime import datetime, timezone
import logging
from sqlalchemy.orm import Session

from career_agent.db.models.application import Application
from career_agent.db.models.audit import AuditLog

logger = logging.getLogger(__name__)


class FSMRecoveryEngine:
    """
    Manages crash recovery, step resumption, and application submission idempotency.
    """

    def check_submission_replay_guard(
        self, session: Session, application_id: str, page_content: Optional[str] = None
    ) -> Dict[str, Any]:
        """
        Verifies whether an application has already been submitted to prevent duplicate submissions.
        """
        app = session.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise ValueError(f"Application {application_id} not found")

        # 1. DB-level status check
        if app.status == "SUBMITTED" or app.submitted_at is not None:
            logger.warning(f"Replay Guard Blocked: Application {application_id} is already SUBMITTED.")
            return {"can_proceed": False, "reason": "ALREADY_SUBMITTED_IN_DB"}

        # 2. Web page DOM text check (detect "Application Received" / "Thank you" banners)
        if page_content:
            content_lower = page_content.lower()
            confirmation_patterns = [
                "application received",
                "thank you for applying",
                "application submitted",
                "we have received your application",
                "your application has been submitted",
            ]
            for pattern in confirmation_patterns:
                if pattern in content_lower:
                    logger.warning(f"Replay Guard Blocked: Page DOM displays confirmation banner ('{pattern}').")
                    # Update DB record to reflect submitted state
                    app.status = "SUBMITTED"
                    app.submitted_at = datetime.now(timezone.utc)
                    session.commit()
                    return {"can_proceed": False, "reason": "CONFIRMATION_BANNER_DETECTED_ON_PAGE"}

        return {"can_proceed": True, "reason": "REPLAY_CHECK_PASSED"}

    def recover_interrupted_session(self, session: Session, application_id: str) -> Dict[str, Any]:
        """
        Recovers an application from an interrupted state (e.g. browser crash during FORM_FILLING).
        """
        app = session.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise ValueError(f"Application {application_id} not found")

        replay_check = self.check_submission_replay_guard(session, application_id)
        if not replay_check["can_proceed"]:
            return {"status": "BLOCKED", "reason": replay_check["reason"], "application_status": app.status}

        # Check interrupted status
        if app.status in ("FORM_FILLING", "PREPARING", "SUBMITTING"):
            previous_status = app.status
            app.status = "FORM_PREPARING"  # Reset to safe restart step
            session.commit()

            audit = AuditLog(
                application_id=app.id,
                action="FSM_SESSION_RECOVERED",
                details_json={"previous_status": previous_status, "new_status": app.status},
            )
            session.add(audit)
            session.commit()

            return {
                "status": "RECOVERED",
                "application_id": app.id,
                "previous_status": previous_status,
                "current_status": app.status,
                "current_step": app.current_step,
            }

        return {
            "status": "NO_RECOVERY_NEEDED",
            "application_id": app.id,
            "current_status": app.status,
        }
