"""
Comprehensive Unit Tests for SecurityChallengeHandler, Challenge Classifications,
Gmail Integration, State Machine Transitions, CAPTCHA Protections, and Audit Redaction.
"""

import pytest
import os
import json
from unittest.mock import AsyncMock, MagicMock, patch
from sqlalchemy.orm import Session

from career_agent.db.models.application import Application
from career_agent.db.models.audit import AuditLog
from career_agent.services.security_challenge_handler import (
    SecurityChallengeHandler,
    SubmissionState,
)
from career_agent.services.gmail_service import GmailVerificationService
from career_agent.browser.form_inspector import FormInspector


@pytest.fixture
def mock_db_session():
    session = MagicMock(spec=Session)
    mock_app = Application(id="app-test-123", job_id="job-1", candidate_id="cand-1", status="FORM_FILLING")
    session.query.return_value.filter.return_value.first.return_value = mock_app
    return session, mock_app


@pytest.mark.asyncio
async def test_email_challenge_gmail_success(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="A1B2C3D4")

    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
        company_name="MongoDB",
    )

    assert result["status"] == SubmissionState.FINAL_SUBMISSION_PENDING
    assert result["code_entered"] is True
    assert result["gmail_service_status"] == "SUCCESS"
    assert result["human_intervention_required"] is False
    assert result["final_submission_confirmation"] == "PENDING"
    assert mock_app.status == SubmissionState.FINAL_SUBMISSION_PENDING


@pytest.mark.asyncio
async def test_email_challenge_gmail_unavailable_unconfigured(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = False

    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["code_entered"] is False
    assert result["gmail_service_status"] == "OAUTH_UNCONFIGURED"
    assert result["human_intervention_required"] is True
    assert result["final_submission_confirmation"] == "HUMAN_ACTION_REQUIRED"
    assert mock_app.status == SubmissionState.HUMAN_ACTION_REQUIRED


@pytest.mark.asyncio
async def test_email_challenge_email_not_found(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value=None)

    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["code_entered"] is False
    assert result["gmail_service_status"] == "EMAIL_NOT_FOUND"
    assert result["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_email_challenge_ambiguous_email(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    # Service returns None when results are ambiguous or multiple conflicting messages exist
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value=None)

    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_email_challenge_malformed_verification_code(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    # Return 5-digit malformed code string (must be rejected)
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="12345")

    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["code_entered"] is False
    assert result["gmail_service_status"] == "MALFORMED_CODE"
    assert result["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_captcha_alone_remains_human_required(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)

    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["CAPTCHA"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["human_intervention_required"] is True
    assert result["final_submission_confirmation"] == "CAPTCHA_BLOCKED"
    assert mock_app.status == SubmissionState.HUMAN_ACTION_REQUIRED


@pytest.mark.asyncio
async def test_email_and_captcha_simultaneously(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="A1B2C3D4")

    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["CAPTCHA", "EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )

    # Email code filled, but because CAPTCHA is active, system halts for human
    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["code_entered"] is True
    assert result["gmail_service_status"] == "SUCCESS"
    assert result["human_intervention_required"] is True
    assert result["final_submission_confirmation"] == "HUMAN_ACTION_REQUIRED"
    assert mock_app.status == SubmissionState.HUMAN_ACTION_REQUIRED


@pytest.mark.asyncio
async def test_sms_otp_challenge(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["SMS_OTP"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["human_intervention_required"] is True
    assert result["action_taken"] == "HALT_UNAUTOMATED_CHALLENGE_SMS_OTP"


@pytest.mark.asyncio
async def test_authenticator_challenge(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["AUTHENTICATOR_MFA"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_unknown_challenge(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_page = AsyncMock()

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    result = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["UNKNOWN"],
        page=mock_page,
    )

    assert result["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert result["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_successful_email_verification_followed_by_captcha(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="A1B2C3D4")

    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    
    # Step 1: Email code handled
    res1 = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )
    assert res1["status"] == SubmissionState.FINAL_SUBMISSION_PENDING

    # Step 2: Next screen triggers CAPTCHA
    res2 = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["CAPTCHA"],
        page=mock_page,
    )
    assert res2["status"] == SubmissionState.HUMAN_ACTION_REQUIRED
    assert res2["human_intervention_required"] is True


@pytest.mark.asyncio
async def test_successful_email_verification_followed_by_final_confirmation(mock_db_session):
    session, mock_app = mock_db_session
    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="A1B2C3D4")

    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)

    # Step 1: Email code filled
    res1 = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    )
    assert res1["status"] == SubmissionState.FINAL_SUBMISSION_PENDING

    # Step 2: Confirmation page reached (no further challenges)
    res2 = await handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=[],
        page=mock_page,
    )
    assert res2["status"] == SubmissionState.FINAL_SUBMISSION_CONFIRMED
    assert res2["final_submission_confirmation"] == "CONFIRMED"
    assert mock_app.status == SubmissionState.FINAL_SUBMISSION_CONFIRMED


def test_audit_logs_redact_sensitive_codes(mock_db_session):
    session, mock_app = mock_db_session
    # Verify that AuditLog objects added to session NEVER contain verification codes or secrets
    added_logs = []
    session.add.side_effect = lambda obj: added_logs.append(obj) if isinstance(obj, AuditLog) else None

    mock_gmail = MagicMock(spec=GmailVerificationService)
    mock_gmail.is_oauth_configured.return_value = True
    mock_gmail.fetch_latest_verification_code = AsyncMock(return_value="SECRET99")

    mock_page = AsyncMock()
    mock_input = AsyncMock()
    mock_input.is_visible.return_value = True
    mock_page.query_selector.return_value = mock_input

    handler = SecurityChallengeHandler(gmail_service=mock_gmail)
    
    import asyncio
    asyncio.run(handler.handle_security_challenges(
        session=session,
        application_id="app-test-123",
        challenges=["EMAIL_VERIFICATION_CODE"],
        page=mock_page,
    ))

    assert len(added_logs) > 0
    audit_data_str = json.dumps(added_logs[0].details_json)
    assert "SECRET99" not in audit_data_str
    assert "access_token" not in audit_data_str
    assert "refresh_token" not in audit_data_str
