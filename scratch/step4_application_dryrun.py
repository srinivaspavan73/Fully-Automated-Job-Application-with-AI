import asyncio
import json
import os
import sys
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.db.session import SessionLocal
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.browser.manager import BrowserManager
from career_agent.browser.form_inspector import FormInspector
from career_agent.browser.form_executor import FormExecutor
from career_agent.services.form_mapper import FormMapper, RiskClass, AutomationMode
from career_agent.services.safety_gate import SafetyGateEngine

db = SessionLocal()

cand = db.query(CandidateProfile).filter(CandidateProfile.id == 'cand-bitra-pavan-kumar').first()
prof = cand.profile_json if cand else {}

app = db.query(Application).filter(Application.candidate_id == cand.id, Application.job_id == 'mongodb-8097618').first()
if not app:
    print('ERROR: Application record app-mongodb-8097618 not found in DB.')
    sys.exit(1)

resume_pdf_path = os.path.abspath(r'D:\Job\storage\resumes\app_app-mong_resume.pdf')
if not os.path.exists(resume_pdf_path):
    print(f'ERROR: Resume PDF not found at {resume_pdf_path}')
    sys.exit(1)

async def main():
    target_url = 'https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618'
    browser_mgr = BrowserManager(headless=True)
    inspector = FormInspector()
    executor = FormExecutor()
    mapper = FormMapper()
    safety_gate = SafetyGateEngine()

    print('=== STEP 4: OPENING REAL MONGODB GREENHOUSE APPLICATION ===')
    print('URL:', target_url)

    async with browser_mgr as manager:
        page = await manager.new_page()
        await page.goto(target_url, wait_until='domcontentloaded', timeout=30000)
        await page.wait_for_timeout(2000)

        # 1. Detect CAPTCHA / Bot Challenge
        has_captcha = await inspector.detect_captcha(page)
        print('CAPTCHA Detected:', has_captcha)

        # 2. Detect Submit Control
        submit_ctrl = await inspector.find_submit_control(page)
        print('Submit Control Verified:', submit_ctrl)

        # 3. Inspect Form Fields
        raw_fields = await inspector.inspect_page(page)
        print(f'Total Form Fields Inspected: {len(raw_fields)}')

        # 4. Map Form Fields against Master Profile
        mapping_result = mapper.map_form(
            form_fields=raw_fields,
            candidate_profile=prof,
            resume_path=resume_pdf_path,
        )

        # Audit UNKNOWN Candidate Facts
        unknown_facts = mapper.audit_unknown_candidate_facts(mapping_result.fields)
        print('Unknown Candidate Facts:', unknown_facts)

        # 5. Execute Form Filling for Safe LOW-risk Fields
        fill_result = await executor.execute_fill(
            page=page,
            mapped_fields=mapping_result.fields,
            application_id=app.id,
        )

        # Screenshot path
        os.makedirs('./storage/screenshots', exist_ok=True)
        screenshot_path = os.path.abspath(f'./storage/screenshots/mongodb_app_{app.id[:8]}.png')
        await page.screenshot(path=screenshot_path, full_page=True)
        print('Screenshot Saved:', screenshot_path)

        # Copy screenshot to artifact directory as well
        artifact_screenshot_path = os.path.abspath(r'C:\Users\bitra\.gemini\antigravity\brain\647d6420-ad4c-4269-bfa3-a03eee841db5\mongodb_application_preview.png')
        import shutil
        shutil.copy2(screenshot_path, artifact_screenshot_path)
        print('Artifact Screenshot Saved:', artifact_screenshot_path)

        # Save answers to Application DB record
        serialized_fields = [
            {
                'field_id': f.field_id,
                'label_text': f.label_text,
                'control_type': f.control_type,
                'candidate_attribute': f.candidate_attribute,
                'risk_class': f.risk_class,
                'confidence_score': f.confidence_score,
                'automation_mode': f.automation_mode,
                'hitl_reason': f.hitl_reason,
                'is_required': f.is_required,
                'value_to_fill': f.value_to_fill,
            }
            for f in mapping_result.fields
        ]

        app.form_answers_json = {
            'mapped_fields': serialized_fields,
            'fill_result': fill_result,
            'has_captcha': has_captcha,
            'submit_control': submit_ctrl,
            'unknown_candidate_facts': unknown_facts,
        }
        db.commit()

        # 6. Safety Gate Engine Evaluation
        gate_result = safety_gate.evaluate_application(
            session=db,
            application_id=app.id,
            operating_mode='MODE_2_PREPARE_AND_ASK',
            page_url=target_url,
            has_captcha=has_captcha,
            submit_control_verified=submit_ctrl.get('found', False),
            unknown_candidate_facts=unknown_facts,
        )

        print('\n=== STEP 5, 6, 7: SAFETY GATE & PRE-SUBMISSION SUMMARY ===')
        print('Safety Gate Passed 100%:', gate_result.passed)
        print('Application Execution Mode:', gate_result.application_execution_mode)
        print('Failed Checkpoints:', gate_result.failed_checkpoints)
        print('Summary Reason:', gate_result.summary_reason)

        # Save mapping summary file for step 6 output
        summary_data = {
            'application_id': app.id,
            'job_title': 'Associate TSE I',
            'company': 'MongoDB',
            'url': target_url,
            'resume_pdf_path': resume_pdf_path,
            'filled_fields': fill_result.get('filled_fields', []),
            'verified_fields': fill_result.get('verified_fields', []),
            'skipped_fields': fill_result.get('skipped_fields', []),
            'failed_fields': fill_result.get('failed_fields', []),
            'has_captcha': has_captcha,
            'submit_control_verified': submit_ctrl,
            'unknown_candidate_facts': unknown_facts,
            'safety_gate_passed': gate_result.passed,
            'execution_mode': gate_result.application_execution_mode,
            'screenshot_path': artifact_screenshot_path,
            'fields_detail': serialized_fields,
        }
        with open('./scratch/mongodb_preview_data.json', 'w', encoding='utf-8') as f:
            json.dump(summary_data, f, indent=2)

asyncio.run(main())
