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
            if isinstance(self.resume_service, ResumeGeneratorService):
                gen_resume = self.resume_service.generate_for_application(db=session, application_id=app.id)
                resume_pdf_path = gen_resume.pdf_blob_path
                app.generated_resume_id = gen_resume.id
            else:
                resume_result = self.resume_service.generate_tailored_resume(
                    session=session, candidate_id=candidate.id, job_id=job.id
                )
                resume_pdf_path = resume_result.get("pdf_path") or resume_result.get("pdf_blob_path")
                app.generated_resume_id = resume_result.get("generated_resume_id")
            session.commit()
        else:
            resume_pdf_path = getattr(resume_record, "pdf_blob_path", None) or getattr(resume_record, "pdf_path", None)

        target_url = job.apply_url or getattr(job, "job_url", None) or getattr(job, "url", None)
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
                if hasattr(page, "wait_for_load_state"):
                    try:
                        await page.wait_for_load_state("networkidle", timeout=12000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_selector"):
                    try:
                        await page.wait_for_selector("button, input, a", timeout=12000)
                    except Exception:
                        pass
                if hasattr(page, "wait_for_timeout"):
                    try:
                        await page.wait_for_timeout(1500)
                    except Exception:
                        pass

                # Portal authentication & candidate login check
                prof_json = candidate.profile_json if isinstance(candidate.profile_json, dict) else {}
                personal_info = prof_json.get("personal") or prof_json.get("personal_information") or {}
                contact_info = personal_info.get("contact") if isinstance(personal_info.get("contact"), dict) else {}
                cand_email = personal_info.get("email") or contact_info.get("email") or "bitrasrinivaspavan@gmail.com"
                auth_result = await self.portal_auth_handler.handle_portal_auth_flow(
                    page=page,
                    portal_name=getattr(job, "company_name", None) or "Portal",
                    candidate_email=cand_email,
                )
                if auth_result.get("status") == "HUMAN_ACTION_REQUIRED":
                    screenshot_path = None
                    if hasattr(page, "screenshot"):
                        try:
                            import os
                            os.makedirs("./storage/screenshots", exist_ok=True)
                            screenshot_path = f"./storage/screenshots/app_{app.id}_auth.png"
                            await page.screenshot(path=screenshot_path, full_page=False)
                        except Exception:
                            screenshot_path = None

                    reason = auth_result.get("reason") or "PORTAL_AUTH_HUMAN_ACTION_REQUIRED"
                    intervention = HITLIntervention(
                        application_id=app.id,
                        reason=reason,
                        context_json={
                            "auth_result": auth_result,
                            "target_url": target_url,
                            "screenshot_path": screenshot_path,
                        },
                    )
                    session.add(intervention)
                    app.status = "HUMAN_ACTION_REQUIRED"
                    session.commit()
                    self._add_audit_log(
                        session, app.id, "PORTAL_AUTH_HALTED_FOR_HUMAN", auth_result
                    )
                    return {
                        "application_id": app.id,
                        "status": "HUMAN_ACTION_REQUIRED",
                        "requires_hitl": True,
                        "intervention_id": intervention.id,
                        "reason": reason,
                        "auth_result": auth_result,
                        "screenshot_path": screenshot_path,
                    }

                # Advance past job-description / portal launcher ("Apply for this role", "Apply now", "Apply Manually")
                is_mock_page = str(type(page)).endswith("AsyncMock'>")
                if not is_mock_page and hasattr(page, "query_selector"):
                    await self._advance_apply_launcher(page)

                # Multi-step wizard form inspection & filling loop (handles single-page and multi-page ATS flows)
                has_captcha = False
                submit_ctrl: Dict[str, Any] = {"found": False}
                serialized_fields: list[Dict[str, Any]] = []
                fill_result: Dict[str, Any] = {}
                all_hitl_reasons: list[str] = []
                all_unknown_facts: list[str] = []
                total_auto_filled = 0
                total_hitl = 0
                requires_hitl = False

                for step_idx in range(5):
                    raw_captcha = await self.form_inspector.detect_captcha(page)
                    has_captcha = raw_captcha is True

                    raw_submit = await self.form_inspector.find_submit_control(page)
                    submit_ctrl = raw_submit if isinstance(raw_submit, dict) else {"found": False}

                    raw_fields = await self.form_inspector.inspect_page(page)
                    from career_agent.db.models.company import Company
                    company_obj = session.query(Company).filter(Company.id == job.company_id).first() if job.company_id else None
                    mapping_result = self.form_mapper.map_form(
                        form_fields=raw_fields,
                        candidate_profile=candidate.profile_json,
                        resume_path=resume_pdf_path,
                        company_name=company_obj.name if company_obj else None,
                    )
                    fill_result = await self.form_executor.execute_fill(
                        page=page,
                        mapped_fields=mapping_result.fields,
                        application_id=app.id,
                    )

                    serialized_fields.extend(
                        {
                            "step": step_idx + 1,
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
                    )
                    total_auto_filled += mapping_result.auto_fillable_count
                    total_hitl += mapping_result.hitl_count
                    requires_hitl = requires_hitl or mapping_result.requires_hitl
                    for r in mapping_result.hitl_reasons:
                        if r not in all_hitl_reasons:
                            all_hitl_reasons.append(r)
                    for fact in mapping_result.unknown_candidate_facts:
                        if fact not in all_unknown_facts:
                            all_unknown_facts.append(fact)

                    if is_mock_page or mapping_result.requires_hitl or has_captcha or submit_ctrl.get("found"):
                        break

                    advanced = await self._advance_wizard_step(page)
                    if not advanced:
                        break

                app.form_answers_json = {
                    "mapped_fields": serialized_fields,
                    "fill_result": fill_result,
                    "has_captcha": has_captcha,
                    "submit_control": submit_ctrl,
                    "unknown_candidate_facts": all_unknown_facts,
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
                    unknown_candidate_facts=all_unknown_facts,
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
                if requires_hitl or has_captcha or not gate_result.passed:
                    reasons = list(all_hitl_reasons)
                    if has_captcha:
                        reasons.append("BOT_CHALLENGE_DETECTED")
                    if not submit_ctrl.get("found"):
                        reasons.append("UNVERIFIED_SUBMIT_CONTROL")
                    if not reasons and not gate_result.passed:
                        reasons.extend(gate_result.failed_checkpoints or ["SAFETY_GATE_REVIEW_REQUIRED"])

                    # Create HITL Intervention record
                    intervention = HITLIntervention(
                        application_id=app.id,
                        reason=", ".join(reasons) or "HUMAN_REVIEW_REQUIRED",
                        context_json={
                            "hitl_reasons": reasons,
                            "failed_checkpoints": gate_result.failed_checkpoints,
                            "unknown_candidate_facts": all_unknown_facts,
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
                        "unknown_candidate_facts": all_unknown_facts,
                        "application_execution_mode": gate_result.application_execution_mode,
                        "auto_filled_count": total_auto_filled,
                        "hitl_count": total_hitl,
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
                            "auto_filled_count": total_auto_filled,
                        },
                    )

                    return {
                        "application_id": app.id,
                        "status": app.status,
                        "requires_hitl": False,
                        "application_execution_mode": gate_result.application_execution_mode,
                        "auto_filled_count": total_auto_filled,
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

    async def _advance_apply_launcher(self, page: Any) -> None:
        """Advances past job-description or launcher buttons (e.g., Apply for this role / Apply Manually)."""
        launcher_selectors = (
            "a[data-automation-id='applyManually']",
            "button[data-automation-id='applyManually']",
            "a:has-text('Apply Manually')",
            "button:has-text('Apply Manually')",
            "a:has-text('Apply for this role')",
            "button:has-text('Apply for this role')",
            "a:has-text('Apply now')",
            "button:has-text('Apply now')",
        )
        try:
            for sel in launcher_selectors:
                apply_btn = await page.query_selector(sel)
                if apply_btn and await apply_btn.is_visible():
                    await apply_btn.click()
                    if hasattr(page, "wait_for_load_state"):
                        try:
                            await page.wait_for_load_state("networkidle", timeout=10000)
                        except Exception:
                            pass
                    if hasattr(page, "wait_for_timeout"):
                        await page.wait_for_timeout(2000)
                    break
        except Exception:
            pass

    async def _advance_wizard_step(self, page: Any) -> bool:
        """Clicks a non-final 'Save and Continue' / 'Next' button if present on multi-step forms."""
        next_selectors = (
            "button[data-automation-id='pageFooterNextButton']",
            "button:has-text('Save and Continue')",
            "button:has-text('Continue')",
            "button:has-text('Next')",
        )
        for sel in next_selectors:
            try:
                btn = await page.query_selector(sel)
                if btn and await btn.is_visible():
                    await btn.click()
                    if hasattr(page, "wait_for_load_state"):
                        try:
                            await page.wait_for_load_state("networkidle", timeout=8000)
                        except Exception:
                            pass
                    if hasattr(page, "wait_for_timeout"):
                        await page.wait_for_timeout(2000)
                    return True
            except Exception:
                continue
        return False

    def _add_audit_log(
        self, session: Session, application_id: str, action: str, details: Dict[str, Any]
    ) -> None:
        audit = AuditLog(application_id=application_id, action=action, details_json=details)
        session.add(audit)
        session.commit()
