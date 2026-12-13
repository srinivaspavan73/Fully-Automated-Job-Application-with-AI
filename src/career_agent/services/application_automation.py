"""
Application Automation Coordinator.
Orchestrates form inspection, field mapping, form filling, safety verification, and application state transitions.
"""

from typing import Dict, Any, Optional
from datetime import datetime, timezone
import logging
from sqlalchemy.orm import Session

from career_agent.db.models.application import Application
from career_agent.db.models.job import JobPosting
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.resume import GeneratedResume
from career_agent.db.models.hitl import HITLIntervention
from career_agent.db.models.audit import AuditLog

from career_agent.browser.manager import BrowserManager
from career_agent.browser.form_inspector import FormInspector
from career_agent.services.form_mapper import FormMapper, RiskClass, AutomationMode
from career_agent.browser.form_executor import FormExecutor
from career_agent.services.resume_generator import ResumeGeneratorService

from career_agent.services.safety_gate import SafetyGateEngine
from career_agent.services.portal_auth_handler import PortalAuthHandler

logger = logging.getLogger(__name__)


class ApplicationAutomationService:
    """
    Coordinates System B automation lifecycle for application submissions.
    """

    def __init__(
        self,
        browser_manager: Optional[BrowserManager] = None,
        form_inspector: Optional[FormInspector] = None,
        form_mapper: Optional[FormMapper] = None,
        form_executor: Optional[FormExecutor] = None,
        resume_service: Optional[ResumeGeneratorService] = None,
        safety_gate: Optional[SafetyGateEngine] = None,
        portal_auth_handler: Optional[PortalAuthHandler] = None,
    ):
        self.browser_manager = browser_manager or BrowserManager()
        self.form_inspector = form_inspector or FormInspector()
        self.form_mapper = form_mapper or FormMapper()
        self.form_executor = form_executor or FormExecutor()
        self.resume_service = resume_service or ResumeGeneratorService()
        self.safety_gate = safety_gate or SafetyGateEngine()
        self.portal_auth_handler = portal_auth_handler or PortalAuthHandler(
            form_inspector=self.form_inspector
        )

    async def automate_application(
        self, session: Session, application_id: str, auto_submit: bool = False
    ) -> Dict[str, Any]:
        """
        Executes automated form filling and safety policy validation for an application.
        """
        # 1. Fetch application record and dependencies
        app = session.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise ValueError(f"Application {application_id} not found")

        job = session.query(JobPosting).filter(JobPosting.id == app.job_id).first()
        candidate = session.query(CandidateProfile).filter(CandidateProfile.id == app.candidate_id).first()

        if not job or not candidate:
            raise ValueError("Associated Job or Candidate Profile not found for application")

        # 2. Check or generate tailored resume
        resume_record = None
        if app.generated_resume_id:
            resume_record = session.query(GeneratedResume).filter(GeneratedResume.id == app.generated_resume_id).first()

        if not resume_record:
            logger.info(f"Generating tailored resume for application {application_id}...")
            resume_result = self.resume_service.generate_tailored_resume(
                session=session, candidate_id=candidate.id, job_id=job.id
            )
            resume_pdf_path = resume_result.get("pdf_path")
            app.generated_resume_id = resume_result.get("generated_resume_id")
            session.commit()
        else:
            resume_pdf_path = resume_record.pdf_path

        target_url = job.apply_url or job.url
        logger.info(f"Opening job application URL for application {application_id}: {target_url}")

        # Update application status to FORM_FILLING
        app.status = "FORM_FILLING"
        session.commit()

        # Record audit log
        self._add_audit_log(session, app.id, "FORM_FILLING_STARTED", {"target_url": target_url})

        # 3. Launch browser and run form filling pipeline
        try:
            async with self.browser_manager as manager:
                page = await manager.new_page()
                await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)

                # Portal authentication & candidate login check
                auth_result = await self.portal_auth_handler.handle_portal_auth_flow(
                    page=page, portal_name=getattr(job, "company_name", None) or "Portal"
                )
                if auth_result.get("status") == "HUMAN_ACTION_REQUIRED":
                    app.status = "HUMAN_ACTION_REQUIRED"
                    session.commit()
                    self._add_audit_log(
                        session, app.id, "PORTAL_AUTH_HALTED_FOR_HUMAN", auth_result
                    )
                    return {
                        "application_id": app.id,
                        "status": "HUMAN_ACTION_REQUIRED",
                        "requires_hitl": True,
                        "reason": auth_result.get("reason") or "PORTAL_AUTH_HUMAN_ACTION_REQUIRED",
                        "auth_result": auth_result,
                    }

                # Check for CAPTCHA / bot challenge
                raw_captcha = await self.form_inspector.detect_captcha(page)
                has_captcha = raw_captcha is True

                # Check for intended submit control
                raw_submit = await self.form_inspector.find_submit_control(page)
                submit_ctrl = raw_submit if isinstance(raw_submit, dict) else {"found": False}

                # Inspect page fields
                raw_fields = await self.form_inspector.inspect_page(page)

                # Map form fields against profile
                mapping_result = self.form_mapper.map_form(
                    form_fields=raw_fields,
                    candidate_profile=candidate.profile_json,
                    resume_path=resume_pdf_path,
                )

                # Execute filling for safe fields
                fill_result = await self.form_executor.execute_fill(
                    page=page,
                    mapped_fields=mapping_result.fields,
                    application_id=app.id,
                )

                # Store mapped field information in application
                serialized_fields = [
                    {
                        "field_id": f.field_id,
                        "label_text": f.label_text,
                        "control_type": f.control_type,
                        "candidate_attribute": f.candidate_attribute,
                        "risk_class": f.risk_class,
                        "confidence_score": f.confidence_score,
                        "automation_mode": f.automation_mode,
                        "hitl_reason": f.hitl_reason,
                        "is_required": f.is_required,
                    }
                    for f in mapping_result.fields
                ]

                app.form_answers_json = {
                    "mapped_fields": serialized_fields,
                    "fill_result": fill_result,
                    "has_captcha": has_captcha,
                    "submit_control": submit_ctrl,
                    "unknown_candidate_facts": mapping_result.unknown_candidate_facts,
                }
                session.commit()

                page_url_str = target_url
                try:
                    if hasattr(page, "url") and isinstance(page.url, str):
                        page_url_str = page.url
                except Exception:
                    pass

                # Evaluate Safety Gate Engine
                gate_result = self.safety_gate.evaluate_application(
                    session=session,
                    application_id=app.id,
                    operating_mode="MODE_3_AUTONOMOUS_SAFE" if auto_submit else "MODE_2_PREPARE_AND_ASK",
                    page_url=page_url_str,
                    has_captcha=has_captcha,
                    submit_control_verified=submit_ctrl.get("found", False),
                    unknown_candidate_facts=mapping_result.unknown_candidate_facts,
                )

                # Handle CAPTCHA detection explicitly
                if has_captcha:
                    self._add_audit_log(
                        session,
                        app.id,
                        "BOT_CHALLENGE_DETECTED",
                        {
                            "severity": "CRITICAL",
                            "automation_action": "HALT",
                            "submit_allowed": False,
                            "human_intervention_required": True,
                            "details": "CAPTCHA / Security Challenge detected on form page",
                        },
                    )

                # Evaluate state transition & safety policy
                if mapping_result.requires_hitl or has_captcha or not gate_result.passed:
                    reasons = list(mapping_result.hitl_reasons)
                    if has_captcha:
                        reasons.append("BOT_CHALLENGE_DETECTED")
                    if not submit_ctrl.get("found"):
                        reasons.append("UNVERIFIED_SUBMIT_CONTROL")

                    # Create HITL Intervention record
                    intervention = HITLIntervention(
                        application_id=app.id,
                        reason=", ".join(reasons) or "HUMAN_REVIEW_REQUIRED",
                        context_json={
                            "hitl_reasons": reasons,
                            "unknown_candidate_facts": mapping_result.unknown_candidate_facts,
                            "has_captcha": has_captcha,
                            "submit_control": submit_ctrl,
                            "screenshot_path": fill_result.get("screenshot_path"),
                            "hitl_fields": [
                                f for f in serialized_fields if f["automation_mode"] == AutomationMode.HUMAN_INTERVENTION
                            ],
                        },
                    )
                    session.add(intervention)
                    app.status = "WAITING_FOR_HUMAN"
                    session.commit()

                    self._add_audit_log(
                        session,
                        app.id,
                        "HITL_INTERVENTION_TRIGGERED",
                        {"reasons": reasons, "intervention_id": intervention.id},
                    )

                    return {
                        "application_id": app.id,
                        "status": "WAITING_FOR_HUMAN",
                        "requires_hitl": True,
                        "intervention_id": intervention.id,
                        "hitl_reasons": reasons,
                        "unknown_candidate_facts": mapping_result.unknown_candidate_facts,
                        "application_execution_mode": gate_result.application_execution_mode,
                        "auto_filled_count": mapping_result.auto_fillable_count,
                        "hitl_count": mapping_result.hitl_count,
                        "screenshot_path": fill_result.get("screenshot_path"),
                    }

                else:
                    # All fields safe, verified & no HITL / CAPTCHA
                    if auto_submit and gate_result.application_execution_mode == "AUTO_APPLY":
                        app.status = "SUBMITTED"
                        app.submitted_at = datetime.now(timezone.utc)
                    else:
                        app.status = "READY_TO_SUBMIT"

                    session.commit()
                    self._add_audit_log(
                        session,
                        app.id,
                        "FORM_AUTOMATION_COMPLETED",
                        {
                            "status": app.status,
                            "execution_mode": gate_result.application_execution_mode,
                            "auto_filled_count": mapping_result.auto_fillable_count,
                        },
                    )

                    return {
                        "application_id": app.id,
                        "status": app.status,
                        "requires_hitl": False,
                        "application_execution_mode": gate_result.application_execution_mode,
                        "auto_filled_count": mapping_result.auto_fillable_count,
                        "screenshot_path": fill_result.get("screenshot_path"),
                    }

        except Exception as e:
            logger.error(f"Error during application automation: {e}")
            app.status = "FAILED"
            session.commit()
            self._add_audit_log(session, app.id, "FORM_AUTOMATION_FAILED", {"error": str(e)})
            raise RuntimeError(f"Automation failed: {e}") from e

    def resolve_hitl_intervention(
        self, session: Session, intervention_id: str, user_decision: str, updated_answers: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        """
        Resolves an active HITL intervention with human decision and updates application state.
        """
        intervention = session.query(HITLIntervention).filter(HITLIntervention.id == intervention_id).first()
        if not intervention:
            raise ValueError(f"HITL Intervention {intervention_id} not found")

        app = session.query(Application).filter(Application.id == intervention.application_id).first()
        if not app:
            raise ValueError(f"Application {intervention.application_id} not found")

        intervention.user_decision = user_decision
        intervention.resolved_at = datetime.now(timezone.utc)

        if updated_answers and app.form_answers_json:
            answers = dict(app.form_answers_json)
            answers["human_override_answers"] = updated_answers
            app.form_answers_json = answers

        if user_decision == "APPROVED" or user_decision == "SUBMIT":
            app.status = "READY_TO_SUBMIT"
        elif user_decision == "REJECTED" or user_decision == "CANCEL":
            app.status = "CANCELLED"
        else:
            app.status = "READY_TO_SUBMIT"

        session.commit()
        self._add_audit_log(
            session,
            app.id,
            "HITL_INTERVENTION_RESOLVED",
            {"intervention_id": intervention.id, "user_decision": user_decision, "new_status": app.status},
        )

        return {
            "intervention_id": intervention.id,
            "application_id": app.id,
            "user_decision": user_decision,
            "application_status": app.status,
            "resolved_at": intervention.resolved_at.isoformat(),
        }

    def _add_audit_log(
        self, session: Session, application_id: str, action: str, details: Dict[str, Any]
    ) -> None:
        audit = AuditLog(application_id=application_id, action=action, details_json=details)
        session.add(audit)
        session.commit()
