"""
Security Challenge Handler and State Machine Transition Engine.
Classifies security challenges, handles email verification via GmailVerificationService,
enforces CAPTCHA/MFA human-required safety rules, and manages durable state transitions and audit logging.
"""

import logging
from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from sqlalchemy.orm import Session

from career_agent.db.models.application import Application
from career_agent.db.models.audit import AuditLog
from career_agent.services.gmail_service import GmailVerificationService

logger = logging.getLogger(__name__)


class SubmissionState:
    """
    Explicit Application Submission FSM States.
    """
    DISCOVERED = "DISCOVERED"
    PREPARING = "PREPARING"
    FORM_FILLING = "FORM_FILLING"
    WAITING_FOR_HUMAN = "WAITING_FOR_HUMAN"
    HUMAN_ACTION_REQUIRED = "HUMAN_ACTION_REQUIRED"
    READY_TO_SUBMIT = "READY_TO_SUBMIT"
    EMAIL_VERIFICATION_REQUIRED = "EMAIL_VERIFICATION_REQUIRED"
    CAPTCHA_REQUIRED = "CAPTCHA_REQUIRED"
    MULTI_SECURITY_CHALLENGE = "MULTI_SECURITY_CHALLENGE"
    FINAL_SUBMISSION_PENDING = "FINAL_SUBMISSION_PENDING"
    FINAL_SUBMISSION_CONFIRMED = "FINAL_SUBMISSION_CONFIRMED"
    SUBMISSION_FAILED = "SUBMISSION_FAILED"


class SecurityChallengeHandler:
    """
    Evaluates and processes security challenges presented during application submission.
    """

    def __init__(self, gmail_service: Optional[GmailVerificationService] = None):
        self.gmail_service = gmail_service or GmailVerificationService()

    async def handle_security_challenges(
        self,
        session: Session,
        application_id: str,
        challenges: List[str],
        page: Any,
        company_name: str = "MongoDB",
        candidate_email: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Evaluates active security challenges and executes safe automation or human-required state transitions.
        """
        app = session.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise ValueError(f"Application {application_id} not found")

        timestamp_str = datetime.now(timezone.utc).isoformat()
        
        # Default tracking parameters
        action_taken = "NONE"
        gmail_service_status = "SKIPPED"
        code_entered = False
        human_intervention_required = False
        final_submission_confirmation = "PENDING"
        new_state = app.status

        # Standardize challenge type representation
        if not challenges:
            challenge_type_str = "NONE"
        elif len(challenges) == 1:
            challenge_type_str = challenges[0]
        else:
            challenge_type_str = "MULTI_SECURITY_CHALLENGE"

        logger.info(f"Handling security challenges for Application {application_id}: challenges={challenges}")

        # Scenario 1: No challenges present
        if not challenges or challenges == ["NONE"]:
            final_submission_confirmation = "CONFIRMED"
            new_state = SubmissionState.FINAL_SUBMISSION_CONFIRMED
            action_taken = "NO_CHALLENGE_PROCEED"

        # Scenario 2: Multiple simultaneous challenges (e.g. EMAIL_VERIFICATION_CODE + CAPTCHA)
        elif "CAPTCHA" in challenges and "EMAIL_VERIFICATION_CODE" in challenges:
            action_taken = "ATTEMPT_EMAIL_CODE_AND_HALT_FOR_CAPTCHA"
            new_state = SubmissionState.HUMAN_ACTION_REQUIRED
            human_intervention_required = True
            final_submission_confirmation = "HUMAN_ACTION_REQUIRED"

            # Process email code safely if possible
            if self.gmail_service.is_oauth_configured():
                code = await self.gmail_service.fetch_latest_verification_code(
                    company_name=company_name, candidate_email=candidate_email
                )
                if code:
                    filled = await self._fill_verification_code_on_page(page, code)
                    if filled:
                        code_entered = True
                        gmail_service_status = "SUCCESS"
                    else:
                        gmail_service_status = "INPUT_ELEMENT_NOT_FOUND"
                else:
                    gmail_service_status = "EMAIL_NOT_FOUND"
            else:
                gmail_service_status = "OAUTH_UNCONFIGURED"

        # Scenario 3: Single EMAIL_VERIFICATION_CODE challenge
        elif "EMAIL_VERIFICATION_CODE" in challenges and len(challenges) == 1:
            if self.gmail_service.is_oauth_configured():
                code = await self.gmail_service.fetch_latest_verification_code(
                    company_name=company_name, candidate_email=candidate_email
                )
                if code and len(code) == 8:
                    filled = await self._fill_verification_code_on_page(page, code)
                    if filled:
                        code_entered = True
                        gmail_service_status = "SUCCESS"
                        action_taken = "FETCH_AND_ENTER_EMAIL_CODE"
                        human_intervention_required = False
                        new_state = SubmissionState.FINAL_SUBMISSION_PENDING
                        final_submission_confirmation = "PENDING"
                    else:
                        gmail_service_status = "INPUT_ELEMENT_NOT_FOUND"
                        action_taken = "HALT_INPUT_ELEMENT_MISSING"
                        human_intervention_required = True
                        new_state = SubmissionState.HUMAN_ACTION_REQUIRED
                        final_submission_confirmation = "HUMAN_ACTION_REQUIRED"
                else:
                    gmail_service_status = "EMAIL_NOT_FOUND" if not code else "MALFORMED_CODE"
                    action_taken = f"HALT_{gmail_service_status}"
                    human_intervention_required = True
                    new_state = SubmissionState.HUMAN_ACTION_REQUIRED
                    final_submission_confirmation = "HUMAN_ACTION_REQUIRED"
            else:
                gmail_service_status = "OAUTH_UNCONFIGURED"
                action_taken = "HALT_GMAIL_OAUTH_UNCONFIGURED"
                human_intervention_required = True
                new_state = SubmissionState.HUMAN_ACTION_REQUIRED
                final_submission_confirmation = "HUMAN_ACTION_REQUIRED"

        # Scenario 4: CAPTCHA alone
        elif "CAPTCHA" in challenges:
            action_taken = "HALT_FOR_HUMAN_CAPTCHA"
            human_intervention_required = True
            new_state = SubmissionState.HUMAN_ACTION_REQUIRED
            final_submission_confirmation = "CAPTCHA_BLOCKED"

        # Scenario 5: SMS_OTP, AUTHENTICATOR_MFA, SECURITY_KEY, UNKNOWN
        else:
            primary_ch = challenges[0] if challenges else "UNKNOWN"
            action_taken = f"HALT_UNAUTOMATED_CHALLENGE_{primary_ch}"
            human_intervention_required = True
            new_state = SubmissionState.HUMAN_ACTION_REQUIRED
            final_submission_confirmation = "HUMAN_ACTION_REQUIRED"

        # Update Application record state
        app.status = new_state
        session.commit()

        # Record AuditLog without exposing sensitive codes or tokens
        audit_details = {
            "challenge_type": challenge_type_str,
            "all_challenges": challenges,
            "detection_timestamp": timestamp_str,
            "action_taken": action_taken,
            "gmail_service_status": gmail_service_status,
            "code_entered": code_entered,
            "human_intervention_required": human_intervention_required,
            "final_submission_confirmation": final_submission_confirmation,
            "new_state": new_state,
        }
        
        audit_log = AuditLog(
            application_id=app.id,
            action="SECURITY_CHALLENGE_EVALUATED",
            details_json=audit_details,
        )
        session.add(audit_log)
        session.commit()

        return {
            "application_id": app.id,
            "challenge_type": challenge_type_str,
            "all_challenges": challenges,
            "status": new_state,
            "action_taken": action_taken,
            "gmail_service_status": gmail_service_status,
            "code_entered": code_entered,
            "human_intervention_required": human_intervention_required,
            "final_submission_confirmation": final_submission_confirmation,
        }

    async def _fill_verification_code_on_page(self, page: Any, code: str) -> bool:
        """
        Enters extracted verification code into browser form elements safely.
        """
        if not page or not code:
            return False

        try:
            # Query for code input controls
            selectors = [
                "input[name*='code']",
                "input[id*='code']",
                "input[placeholder*='code']",
                "input[autocomplete*='one-time-code']",
                "input[type='text'][maxlength='8']",
            ]
            for sel in selectors:
                elem = await page.query_selector(sel)
                if elem and await elem.is_visible():
                    await elem.fill(code)
                    await page.wait_for_timeout(500)
                    return True
        except Exception as e:
            logger.warning(f"Failed to fill verification code on page: {e}")
            return False
        return False
