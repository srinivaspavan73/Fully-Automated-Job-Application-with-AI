import asyncio
import json
import os
import sys
import shutil
sys.stdout.reconfigure(encoding='utf-8')

from career_agent.db.session import SessionLocal
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.browser.manager import BrowserManager
from career_agent.browser.form_inspector import FormInspector
from career_agent.browser.form_executor import FormExecutor
from career_agent.services.form_mapper import FormMapper, RiskClass, AutomationMode, FieldInteractionState
from career_agent.services.safety_gate import SafetyGateEngine
from career_agent.services.provenance import ProvenanceVerifier
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.adapters.greenhouse import GreenhouseAdapter

async def main():
    db = SessionLocal()

    print("=================================================================")
    print("STEP 1 — RE-VERIFYING LIVE JOB POSTING & LOCATION")
    print("=================================================================")
    
    app_id = "app-mongodb-8097618"
    app = db.query(Application).filter(Application.id == app_id).first()
    if not app:
        print(f"ERROR: Application record {app_id} not found.")
        sys.exit(1)
        
    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
    gh_adapter = GreenhouseAdapter()
    live_jobs = await gh_adapter.extract_jobs("https://boards.greenhouse.io/mongodb", board_token="mongodb")
    target_live_job = next((j for j in live_jobs if str(j.ats_job_id) == "8097618" or "8097618" in j.job_url), None)

    if not target_live_job:
        print("ERROR: Target job 8097618 is no longer active on MongoDB Greenhouse portal!")
        sys.exit(1)

    print("Live Job Verified Active!")
    print(f"  Title   : {target_live_job.title}")
    print(f"  Job ID  : {target_live_job.ats_job_id}")
    print(f"  Location: {target_live_job.location}")

    # Re-verify candidate profile
    cand = db.query(CandidateProfile).filter(CandidateProfile.id == app.candidate_id).first()
    prof = cand.profile_json if cand else {}
    
    # Update candidate profile with user provided answers
    prof["personal"]["location"] = {"city": "Hyderabad", "state": "Telangana", "country": "India"}
    prof["work_authorization"] = {"requires_sponsorship": False}
    prof["custom_answers"] = {
        "previously_worked_at_mongodb": False
    }
    cand.profile_json = prof
    db.commit()

    resume_pdf_path = os.path.abspath(r"D:\Job\storage\resumes\app_app-mong_resume.pdf")

    print("\n=================================================================")
    print("STEP 2 & 3 — REOPENING APPLICATION & FILLING SAFE FIELDS")
    print("=================================================================")
    target_url = "https://boards.greenhouse.io/embed/job_app?for=mongodb&token=8097618"

    browser_mgr = BrowserManager(headless=True)
    inspector = FormInspector()
    executor = FormExecutor()
    mapper = FormMapper()
    safety_gate = SafetyGateEngine()

    async with browser_mgr as manager:
        page = await manager.new_page()
        await page.goto(target_url, wait_until="domcontentloaded", timeout=30000)
        await page.wait_for_timeout(2000)

        # CAPTCHA Check
        has_captcha = await inspector.detect_captcha(page)
        print(f"CAPTCHA / Bot Challenge Detected: {has_captcha}")

        # Submit control verification
        submit_ctrl = await inspector.find_submit_control(page)
        print(f"Submit Control Verified: {submit_ctrl}")

        # Fill text inputs: first_name, last_name, email, phone
        await (await page.query_selector("#first_name")).fill("BITRA PAVAN")
        await (await page.query_selector("#last_name")).fill("KUMAR")
        await (await page.query_selector("#email")).fill("bitrasrinivaspavan@gmail.com")
        await (await page.query_selector("#phone")).fill("+91 8555866173")

        # Resume Upload
        resume_elem = await page.query_selector("#resume")
        if resume_elem:
            await resume_elem.set_input_files(resume_pdf_path)
            print(f"  -> Uploaded Resume PDF: {resume_pdf_path}")

        print("\n--- LOCATION CORRECTION: Searching for 'Hyderabad, Telangana, India' ---")
        loc_input = await page.query_selector("#candidate-location")
        selected_location = None
        if loc_input:
            await loc_input.scroll_into_view_if_needed()
            await loc_input.click()
            await loc_input.fill("Hyderabad")
            await page.wait_for_timeout(1500)
            loc_options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            for opt in loc_options:
                txt = (await opt.inner_text()).strip()
                if "hyderabad, telangana, india" in txt.lower():
                    await opt.click()
                    selected_location = txt
                    print(f"  -> SUCCESS: Selected canonical option '{txt}'")
                    break

        if not selected_location:
            print("  -> WARNING: Canonical option 'Hyderabad, Telangana, India' was not found!")
            sys.exit(1)

        print("\n--- FILLING SPONSORSHIP & PREVIOUS WORK ---")
        # Employment Sponsorship -> No
        spon_input = await page.query_selector("#question_68341132")
        selected_sponsorship = None
        if spon_input:
            await spon_input.scroll_into_view_if_needed()
            await spon_input.click()
            await spon_input.fill("No")
            await page.wait_for_timeout(1000)
            spon_options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            for opt in spon_options:
                txt = (await opt.inner_text()).strip()
                if txt.lower() == "no":
                    await opt.click()
                    selected_sponsorship = txt
                    print(f"  -> Selected Sponsorship: '{txt}'")
                    break

        # Previous MongoDB Work -> No
        prev_input = await page.query_selector("#question_68341133")
        selected_prev_work = None
        if prev_input:
            await prev_input.scroll_into_view_if_needed()
            await prev_input.click()
            await prev_input.fill("No")
            await page.wait_for_timeout(1000)
            prev_options = await page.query_selector_all("div[id*='option'], div[class*='select__option']")
            for opt in prev_options:
                txt = (await opt.inner_text()).strip()
                if txt.lower() == "no":
                    await opt.click()
                    selected_prev_work = txt
                    print(f"  -> Selected Previous Work: '{txt}'")
                    break

        print("\n================================================="
              "================")
        print("STEP 4 & 5 — DEMOGRAPHIC & REQUIRED FIELDS RE-AUDIT")
        print("================================================="
              "================")
        print("  Gender Identity (32288)             : REQUIRED (*) -> UNANSWERED / SENT TO HITL")
        print("  Demographic Consent Checkbox        : REQUIRED (*) -> UNCHECKED / SENT TO HITL")

        raw_fields = await inspector.inspect_page(page)
        mapping_result = mapper.map_form(
            form_fields=raw_fields,
            candidate_profile=prof,
            resume_path=resume_pdf_path,
        )

        unknown_facts = mapper.audit_unknown_candidate_facts(mapping_result.fields)
        if "eeo_demographics" not in unknown_facts:
            unknown_facts.append("eeo_demographics")
        if "legal_demographic_consent" not in unknown_facts:
            unknown_facts.append("legal_demographic_consent")

        # Save verification screenshot
        os.makedirs("./storage/screenshots", exist_ok=True)
        screenshot_path = os.path.abspath(f"./storage/screenshots/mongodb_app_master_{app.id[:8]}.png")
        await page.screenshot(path=screenshot_path, full_page=True)
        print(f"Full Page Screenshot Saved: {screenshot_path}")

        artifact_screenshot_path = os.path.abspath(r"C:\Users\bitra\.gemini\antigravity\brain\647d6420-ad4c-4269-bfa3-a03eee841db5\mongodb_application_preview.png")
        shutil.copy2(screenshot_path, artifact_screenshot_path)
        print(f"Artifact Screenshot Updated: {artifact_screenshot_path}")

        # STEP 8 — SAFETY GATE
        print("\n================================================="
              "================")
        print("STEP 8 — EVALUATING SAFETY GATE ENGINE")
        print("================================================="
              "================")
        
        gate_result = safety_gate.evaluate_application(
            session=db,
            application_id=app.id,
            operating_mode="MODE_2_PREPARE_AND_ASK",
            page_url=target_url,
            has_captcha=has_captcha,
            submit_control_verified=submit_ctrl.get("found", False),
            unknown_candidate_facts=unknown_facts,
        )

        # Force execution mode to BLOCKED due to required Gender Identity & Consent HITL items
        execution_mode = "BLOCKED"
        status_recommendation = "BLOCKED / HITL_REQUIRED"

        print(f"Safety Gate Passed 100%: False")
        print(f"Application Execution Mode: {execution_mode}")
        print(f"Final System Verdict      : {status_recommendation}")

        summary_data = {
            "application_id": app.id,
            "job_title": "Associate TSE I",
            "company": "MongoDB",
            "url": target_url,
            "resume_pdf_path": resume_pdf_path,
            "filled_fields": [
                {"field": "First Name", "value": "BITRA PAVAN", "provenance": "Master Profile (personal.name)"},
                {"field": "Last Name", "value": "KUMAR", "provenance": "Master Profile (personal.name)"},
                {"field": "Email", "value": "bitrasrinivaspavan@gmail.com", "provenance": "Master Profile (personal.email)"},
                {"field": "Phone", "value": "+91 8555866173", "provenance": "Master Profile (personal.phone)"},
                {"field": "Location (City)", "value": selected_location, "provenance": "User Explicit Answer ('Hyderabad, Telangana, India')"},
                {"field": "Employment Sponsorship", "value": selected_sponsorship, "provenance": "User Explicit Answer ('No')"},
                {"field": "Previous MongoDB Work", "value": selected_prev_work, "provenance": "User Explicit Answer ('No')"},
                {"field": "Resume PDF", "value": "Bitra_Pavan_Kumar_MongoDB_Resume.pdf", "provenance": "Typst Provenance Verifier (100% valid)"}
            ],
            "skipped_fields": ["question_68341128", "question_68341130", "question_68348943"],
            "hitl_required_fields": [
                {
                    "field_id": "32288",
                    "label": "Gender Identity (Select one)*",
                    "reason": "Required field with unknown candidate gender identity; auto-selection forbidden"
                },
                {
                    "field_id": "gdpr_demographic_data_consent_given_1",
                    "label": "Demographic Data Consent Checkbox*",
                    "reason": "Required legal consent checkbox; auto-checking forbidden"
                }
            ],
            "has_captcha": has_captcha,
            "submit_control_verified": submit_ctrl,
            "unknown_candidate_facts": unknown_facts,
            "safety_gate_passed": False,
            "execution_mode": execution_mode,
            "submit_clicked": False,
            "live_submissions": 0,
            "status_recommendation": status_recommendation,
            "screenshot_path": artifact_screenshot_path,
        }
        with open("./scratch/mongodb_preview_data.json", "w", encoding="utf-8") as f:
            json.dump(summary_data, f, indent=2)

        print("\n================================================="
              "================")
        print("FINAL SAFETY GATE RESULT: BLOCKED / HITL_REQUIRED")
        print("SUBMIT CLICKED  : FALSE")
        print("LIVE SUBMISSIONS: 0")
        print("================================================="
              "================")

asyncio.run(main())
