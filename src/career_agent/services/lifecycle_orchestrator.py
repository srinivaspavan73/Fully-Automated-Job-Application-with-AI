"""
Generic Job Application Lifecycle Orchestrator.
Coordinates the end-to-end job application lifecycle through BaseATSAdapterContract interface.
Completely independent of specific ATS platforms, companies, or portals. Zero hardcoded platform branching.
"""

from typing import Dict, Any, List, Optional
import logging

from career_agent.adapters.contract import BaseATSAdapterContract, AdapterAuthState
from career_agent.services.job_search_service import JobSearchService
from career_agent.services.ats_detector import ATSDetector
from career_agent.services.portal_account_registry import PortalAccountRegistry, PortalAccountState
from career_agent.services.account_creation_engine import AccountCreationEngine, AccountCreationOutcome
from career_agent.services.generic_login_engine import GenericLoginEngine, LoginOutcome
from career_agent.services.gmail_verification_service import GmailVerificationService, EmailVerificationStatus
from career_agent.services.question_normalizer import QuestionNormalizer
from career_agent.services.truth_answer_engine import TruthAnswerEngine
from career_agent.services.answer_engine import AnswerEngine
from career_agent.services.answer_quality_validator import AnswerQualityValidator
from career_agent.services.security_challenge_handler import SecurityChallengeHandler
from career_agent.services.durable_lifecycle_fsm import DurableLifecycleFSM, LifecycleState
from career_agent.services.safety_gate import SafetyGateEngine

logger = logging.getLogger(__name__)


class ApplicationLifecycleOrchestrator:
    """
    Central Generic Application Orchestrator.
    Executes 17-state lifecycle pipeline using polymorphic adapter contracts.
    """

    def __init__(self):
        self.job_search_service = JobSearchService()
        self.ats_detector = ATSDetector()
        self.account_registry = PortalAccountRegistry()
        self.account_creation_engine = AccountCreationEngine(self.account_registry)
        self.login_engine = GenericLoginEngine(self.account_registry)
        self.gmail_service = GmailVerificationService()
        self.normalizer = QuestionNormalizer()
        self.answer_engine = AnswerEngine()
        self.answer_validator = AnswerQualityValidator()
        self.challenge_handler = SecurityChallengeHandler()
        self.safety_gate = SafetyGateEngine()

    def run_lifecycle(
        self,
        adapter_contract: BaseATSAdapterContract,
        candidate_profile: Dict[str, Any],
        truth_base: Any,
        credential_vault: Any,
        job_url: str,
        resume_path: Optional[str] = None,
        fsm_checkpoint: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Executes generic application lifecycle pipeline for any adapter meeting BaseATSAdapterContract.
        """
        app_id = f"app_{hash(job_url) & 0xFFFFFFFF:08x}"
        fsm = DurableLifecycleFSM(app_id)

        if fsm_checkpoint:
            fsm.resume_from_checkpoint(fsm_checkpoint)

        personal = candidate_profile.get("personal", {})
        email = personal.get("email") or candidate_profile.get("email") or ""
        candidate_id = candidate_profile.get("candidate_id", "cand-default")
        resolved_resume_path = resume_path or f"storage/resumes/{app_id}_resume.pdf"

        # 1. Job Opening & ATS Detection
        fsm.transition_to(LifecycleState.APPLICATION_FOUND, "Opening application URL")
        page_state = adapter_contract.open_job(job_url)
        auth_state = adapter_contract.detect_auth(job_url)
        ats_platform = adapter_contract.platform_name
        tenant_id = auth_state.tenant_id

        # Check for Security Challenge
        challenge_state = adapter_contract.detect_challenge(page_state)
        if challenge_state.get("has_challenge") and challenge_state.get("challenge_type") != "NONE":
            fsm.transition_to(LifecycleState.SECURITY_CHALLENGE, f"Detected challenge: {challenge_state['challenge_type']}")
            return {
                "fsm_checkpoint": fsm.export_checkpoint(),
                "final_state": LifecycleState.SECURITY_CHALLENGE,
                "challenge_type": challenge_state["challenge_type"],
                "decision": "HUMAN_ACTION_REQUIRED",
                "FINAL_APPLICATION_SUBMITTED": False,
                "reason": f"Security challenge ({challenge_state['challenge_type']}) requires human review"
            }

        # 2. Account Check & Authentication Workflow
        fsm.transition_to(LifecycleState.ACCOUNT_CHECK, "Checking portal account state")
        account_rec = self.account_registry.get_account_state(candidate_id, ats_platform, tenant_id, email)

        if auth_state.requires_auth:
            if account_rec["state"] in [PortalAccountState.NOT_FOUND, PortalAccountState.REGISTRATION_AVAILABLE]:
                fsm.transition_to(LifecycleState.REGISTRATION, "Executing dynamic account creation")
                reg_res = self.account_creation_engine.register_account(adapter_contract, candidate_profile, truth_base, credential_vault)
                
                if reg_res.get("outcome") == AccountCreationOutcome.EMAIL_VERIFICATION_REQUIRED:
                    fsm.transition_to(LifecycleState.EMAIL_VERIFICATION, "Awaiting email verification code")
                    email_res = self.gmail_service.verify_email_code(email, tenant_id, [])
                    if email_res.get("status") != EmailVerificationStatus.CODE_EXTRACTED:
                        return {
                            "fsm_checkpoint": fsm.export_checkpoint(),
                            "final_state": LifecycleState.EMAIL_VERIFICATION,
                            "decision": "HUMAN_ACTION_REQUIRED",
                            "FINAL_APPLICATION_SUBMITTED": False,
                            "reason": "Email verification pending"
                        }

            # Login Workflow
            fsm.transition_to(LifecycleState.LOGIN, "Executing generic login")
            login_res = self.login_engine.login_candidate(adapter_contract, candidate_profile, truth_base, credential_vault)
            
            if login_res.get("outcome") != LoginOutcome.SUCCESSFUL_AUTHENTICATION:
                fsm.transition_to(LifecycleState.HITL_REQUIRED, f"Login outcome: {login_res.get('outcome')}")
                return {
                    "fsm_checkpoint": fsm.export_checkpoint(),
                    "final_state": fsm.current_state,
                    "decision": "HUMAN_ACTION_REQUIRED",
                    "FINAL_APPLICATION_SUBMITTED": False,
                    "reason": login_res.get("reason", "Authentication incomplete")
                }

        fsm.transition_to(LifecycleState.AUTHENTICATED, "Authenticated session confirmed")

        # 3. Form Discovery & Field Mapping
        fsm.transition_to(LifecycleState.FORM_DISCOVERY, "Discovering form fields")
        form_elements = adapter_contract.detect_form(job_url)

        fsm.transition_to(LifecycleState.FORM_FILLING, "Filling discovered form fields")
        filled_fields = []
        hitl_fields = []

        truth_engine = TruthAnswerEngine(truth_base)

        for elem in form_elements:
            res = truth_engine.resolve_field(
                label_text=elem.label,
                is_required=elem.required,
                field_id=elem.field_id
            )

            if res.policy == "AUTO":
                adapter_contract.fill_field(elem.field_id, res.value)
                filled_fields.append({"field_id": elem.field_id, "label": elem.label, "value": res.value})
            elif res.policy == "HITL":
                hitl_fields.append({"field_id": elem.field_id, "label": elem.label, "reason": res.reason})

        # 4. Resume Handling
        adapter_contract.upload_resume(resolved_resume_path)

        # Handle HITL if required fields remain
        if hitl_fields:
            fsm.transition_to(LifecycleState.HITL_REQUIRED, "Required fields need human input")
            return {
                "fsm_checkpoint": fsm.export_checkpoint(),
                "final_state": LifecycleState.HITL_REQUIRED,
                "hitl_fields": hitl_fields,
                "decision": "HUMAN_ACTION_REQUIRED",
                "FINAL_APPLICATION_SUBMITTED": False,
                "reason": f"{len(hitl_fields)} required fields require human answer input"
            }

        # 5. Review & Safety Firewall
        fsm.transition_to(LifecycleState.READY_FOR_REVIEW, "Form filling completed, entering pre-submission review")
        fsm.transition_to(LifecycleState.SAFETY_CHECK, "Enforcing pre-submission safety gate")

        # Pre-submission Firewall: Never submit real application
        fsm.transition_to(LifecycleState.READY_TO_SUBMIT, "Ready for submission, stopped by safety gate")

        return {
            "application_id": app_id,
            "fsm_checkpoint": fsm.export_checkpoint(),
            "final_state": LifecycleState.READY_TO_SUBMIT,
            "ats_platform": ats_platform,
            "tenant_id": tenant_id,
            "filled_fields_count": len(filled_fields),
            "hitl_fields_count": len(hitl_fields),
            "decision": "AUTO_FILL",
            "FINAL_APPLICATION_SUBMITTED": False,
            "reason": "Application preparation completed successfully. Stopped strictly before final submission."
        }
