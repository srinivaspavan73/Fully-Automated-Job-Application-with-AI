"""
Durable Application Lifecycle FSM Service.
Manages explicit 17-state transitions, state persistence, failure recovery, and replay logic.
Ensures application workflow can resume from exact state without duplicate registration or submission.
"""

from typing import Dict, Any, List, Optional
from datetime import datetime, timezone
import logging

logger = logging.getLogger(__name__)


class LifecycleState:
    DISCOVERED = "DISCOVERED"
    MATCHED = "MATCHED"
    APPLICATION_FOUND = "APPLICATION_FOUND"
    ACCOUNT_CHECK = "ACCOUNT_CHECK"
    REGISTRATION = "REGISTRATION"
    EMAIL_VERIFICATION = "EMAIL_VERIFICATION"
    LOGIN = "LOGIN"
    AUTHENTICATED = "AUTHENTICATED"
    FORM_DISCOVERY = "FORM_DISCOVERY"
    FORM_FILLING = "FORM_FILLING"
    HITL_REQUIRED = "HITL_REQUIRED"
    SECURITY_CHALLENGE = "SECURITY_CHALLENGE"
    READY_FOR_REVIEW = "READY_FOR_REVIEW"
    SAFETY_CHECK = "SAFETY_CHECK"
    READY_TO_SUBMIT = "READY_TO_SUBMIT"
    SUBMITTED = "SUBMITTED"
    SUBMISSION_FAILED = "SUBMISSION_FAILED"


class DurableLifecycleFSM:
    """
    Durable Lifecycle State Machine for Job Applications.
    Tracks, persists, and recovers application state.
    """

    STATE_ORDER = [
        LifecycleState.DISCOVERED,
        LifecycleState.MATCHED,
        LifecycleState.APPLICATION_FOUND,
        LifecycleState.ACCOUNT_CHECK,
        LifecycleState.REGISTRATION,
        LifecycleState.EMAIL_VERIFICATION,
        LifecycleState.LOGIN,
        LifecycleState.AUTHENTICATED,
        LifecycleState.FORM_DISCOVERY,
        LifecycleState.FORM_FILLING,
        LifecycleState.HITL_REQUIRED,
        LifecycleState.SECURITY_CHALLENGE,
        LifecycleState.READY_FOR_REVIEW,
        LifecycleState.SAFETY_CHECK,
        LifecycleState.READY_TO_SUBMIT,
        LifecycleState.SUBMITTED,
        LifecycleState.SUBMISSION_FAILED
    ]

    def __init__(self, application_id: str, initial_state: str = LifecycleState.DISCOVERED):
        self.application_id = application_id
        self.current_state = initial_state
        self.state_history: List[Dict[str, Any]] = []
        self.context: Dict[str, Any] = {}

        self._record_transition(initial_state, "Initialization")

    def transition_to(self, target_state: str, reason: str = "", metadata: Optional[Dict[str, Any]] = None) -> str:
        """Transitions FSM to target state and records timestamped event log."""
        previous = self.current_state
        self.current_state = target_state
        if metadata:
            self.context.update(metadata)

        self._record_transition(target_state, f"Transition from {previous}: {reason}")
        logger.info(f"FSM [{self.application_id}] transitioned: {previous} -> {target_state} ({reason})")
        return self.current_state

    def resume_from_checkpoint(self, saved_state_payload: Dict[str, Any]) -> str:
        """Restores FSM state and context from persisted state payload."""
        self.current_state = saved_state_payload.get("current_state", LifecycleState.DISCOVERED)
        self.context = saved_state_payload.get("context", {})
        self.state_history = saved_state_payload.get("state_history", [])
        self._record_transition(self.current_state, "Resumed from durable checkpoint")
        return self.current_state

    def export_checkpoint(self) -> Dict[str, Any]:
        """Exports current FSM state and context for durable persistence."""
        return {
            "application_id": self.application_id,
            "current_state": self.current_state,
            "context": self.context,
            "state_history": self.state_history,
            "exported_at": datetime.now(timezone.utc).isoformat()
        }

    def _record_transition(self, state: str, note: str):
        self.state_history.append({
            "state": state,
            "note": note,
            "timestamp": datetime.now(timezone.utc).isoformat()
        })
