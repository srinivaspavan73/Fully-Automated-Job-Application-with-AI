"""
Dry-run test for SecurityChallengeHandler, explicit FSM submission states,
and challenge classification without clicking submit or performing live submissions.
"""

import asyncio
import json
import os
import sys
from unittest.mock import AsyncMock, MagicMock

sys.stdout.reconfigure(encoding="utf-8")

from career_agent.db.session import SessionLocal
from career_agent.db.models.application import Application
from career_agent.db.models.candidate import CandidateProfile
from career_agent.db.models.job import JobPosting
from career_agent.services.security_challenge_handler import (
    SecurityChallengeHandler,
    SubmissionState,
)
from career_agent.services.gmail_service import GmailVerificationService


async def main():
    print("=================================================================")
    print("MOCK / DRY-RUN INTEGRATION TEST — SECURITY CHALLENGE FSM")
    print("=================================================================")

    db = SessionLocal()
    app_id = "app-mongodb-8097618"
    app = db.query(Application).filter(Application.id == app_id).first()

    if not app:
        print(f"ERROR: Application record {app_id} not found.")
        sys.exit(1)

    print(f"Target Application ID : {app.id}")
    print(f"Initial Status        : {app.status}")

    # Mock Gmail Verification Service
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="M0NG0DB1")

    # Mock Page
    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)

    # 1. Test EMAIL_VERIFICATION_CODE state transition
    print("\n--- Test Case 1: EMAIL_VERIFICATION_CODE Challenge ---")
    res1 = await handler.handle_security_challenges(
        session=db,
        application_id=app.id,
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
        company_name="MongoDB",
        candidate_email="bitrasrinivaspavan@gmail.com",
    )
    print(f"  -> State Transition: {res1['status']}")
    print(f"  -> Action Taken     : {res1['action_taken']}")
    print(f"  -> Code Entered     : {res1['code_entered']}")
    print(f"  -> Human Required   : {res1['human_intervention_required']}")

    assert res1["status"] == SubmissionState.FINAL_SUBMISSION_PENDING
    assert res1["code_entered"] is True

    # 2. Test CAPTCHA + EMAIL_VERIFICATION_CODE simultaneous challenge
    print("\n--- Test Case 2: Multi-Challenge (CAPTCHA + EMAIL_VERIFICATION_CODE) ---")
    res2 = await handler.handle_security_challenges(
        session=db,
        application_id=app.id,
        challenges=["CAPTCHA", "EMAIL_VERIFICATION_CODE"],
        page=mock_page,
        company_name="MongoDB",
    )
    print(f"  -> State Transition: {res2['status']}")
    print(f"  -> Action Taken     : {res2['action_taken']}")
    print(f"  -> Code Entered     : {res2['code_entered']}")
    print(f"  -> Human Required   : {res2['human_intervention_required']}")
    print(f"  -> Final Confirmation: {res2['final_submission_confirmation']}")

    assert res2["status"] == SubmissionState.MULTI_SECURITY_CHALLENGE
    assert res2["human_intervention_required"] is True
    assert res2["final_submission_confirmation"] == "CAPTCHA_BLOCKED"

    # Reset DB status to safe PREPARE_AND_WAIT status after mock dry run
    app.status = "HUMAN_REQUIRED_CAPTCHA"
    db.commit()

    print("\n=================================================================")
    print("MOCK DRY-RUN INTEGRATION TEST PASSED SUCCESSFULLY")
    print("Zero live submissions performed. Zero Submit buttons clicked.")
    print("=================================================================")


if __name__ == "__main__":
    asyncio.run(main())
