"""
Comprehensive Unit and Integration Tests for GmailVerificationService,
Google OAuth 2.0 inbox retrieval, Security Challenge Detection, and Security Redaction.
"""

import pytest
import os
import json
import base64
from unittest.mock import AsyncMock, MagicMock, patch
from career_agent.services.gmail_service import GmailVerificationService
from career_agent.browser.form_inspector import FormInspector


def test_gmail_service_unconfigured_fallback():
    service = GmailVerificationService(
        client_secrets_path="non_existent_client.json",
        token_path="non_existent_token.json",
    )
    assert service.is_oauth_configured() is False


@pytest.mark.asyncio
async def test_gmail_service_fetch_code_unconfigured_returns_none():
    service = GmailVerificationService(
        client_secrets_path="non_existent_client.json",
        token_path="non_existent_token.json",
    )
    code = await service.fetch_latest_verification_code(company_name="MongoDB")
    assert code is None


def test_gmail_service_is_oauth_configured_with_valid_token(tmp_path):
    token_file = tmp_path / "gmail_oauth_token.json"
    token_file.write_text(json.dumps({"access_token": "valid_token", "refresh_token": "valid_refresh"}))

    service = GmailVerificationService(token_path=str(token_file))
    assert service.is_oauth_configured() is True


def test_gmail_service_extract_8_char_code_variations():
    service = GmailVerificationService()
    
    # Case 1: Standard verification code format
    text1 = "Your MongoDB verification code is A1B2C3D4. It will expire in 10 minutes."
    code1 = service.extract_code_from_text(text1)
    assert code1 == "A1B2C3D4"
    assert len(code1) == 8

    # Case 2: Numeric 8-digit code
    text2 = "Enter the following verification code: 87654321 to confirm your email."
    code2 = service.extract_code_from_text(text2)
    assert code2 == "87654321"
    assert len(code2) == 8

    # Case 3: Code with prefix
    text3 = "Verification Code: 9X8Y7Z6W"
    code3 = service.extract_code_from_text(text3)
    assert code3 == "9X8Y7Z6W"
    assert len(code3) == 8


def test_gmail_service_reject_malformed_non_8_char_codes():
    service = GmailVerificationService()

    # Reject 5-digit code
    assert service.extract_code_from_text("Your code is 12345") is None

    # Reject 6-digit code (must be strictly 8-character)
    assert service.extract_code_from_text("Security code: 123456") is None

    # Reject empty or None text
    assert service.extract_code_from_text("") is None
    assert service.extract_code_from_text(None) is None


def test_gmail_service_unrelated_emails_rejected():
    service = GmailVerificationService()

    # Unrelated newsletter or marketing email without 8-char verification pattern
    unrelated_text = "Welcome to MongoDB newsletter! Check out our latest MongoDB Atlas updates and developer tutorials at mongodb.com."
    assert service.extract_code_from_text(unrelated_text) is None


@pytest.mark.asyncio
async def test_gmail_service_search_verification_email():
    service = GmailVerificationService()
    
    with patch.object(service, "is_oauth_configured", return_value=True), \
         patch.object(service, "get_valid_access_token", return_value="mock_access_token"):

        mock_messages_resp = MagicMock()
        mock_messages_resp.status_code = 200
        mock_messages_resp.json.return_value = {"messages": [{"id": "msg_mongo_1"}]}

        encoded_body = base64.urlsafe_b64encode(b"Your MongoDB verification code is M0NG0DB1.").decode("utf-8")
        mock_msg_detail_resp = MagicMock()
        mock_msg_detail_resp.status_code = 200
        mock_msg_detail_resp.json.return_value = {
            "payload": {
                "body": {"data": encoded_body}
            }
        }

        async def mock_get(url, **kwargs):
            if "messages/msg_mongo_1" in url:
                return mock_msg_detail_resp
            return mock_messages_resp

        with patch("httpx.AsyncClient.get", side_effect=mock_get):
            code = await service.fetch_latest_verification_code(company_name="MongoDB")
            assert code == "M0NG0DB1"
            assert len(code) == 8


@pytest.mark.asyncio
async def test_gmail_service_no_matching_email():
    service = GmailVerificationService()

    with patch.object(service, "is_oauth_configured", return_value=True), \
         patch.object(service, "get_valid_access_token", return_value="mock_access_token"):

        mock_messages_resp = MagicMock()
        mock_messages_resp.status_code = 200
        mock_messages_resp.json.return_value = {"messages": []}

        with patch("httpx.AsyncClient.get", return_value=mock_messages_resp):
            code = await service.fetch_latest_verification_code(company_name="MongoDB")
            assert code is None


@pytest.mark.asyncio
async def test_gmail_service_multiple_matching_emails():
    service = GmailVerificationService()

    with patch.object(service, "is_oauth_configured", return_value=True), \
         patch.object(service, "get_valid_access_token", return_value="mock_access_token"):

        # API returns 3 messages, newest first
        mock_messages_resp = MagicMock()
        mock_messages_resp.status_code = 200
        mock_messages_resp.json.return_value = {
            "messages": [
                {"id": "msg_newest"},
                {"id": "msg_older_1"},
                {"id": "msg_older_2"}
            ]
        }

        encoded_body_newest = base64.urlsafe_b64encode(b"Your MongoDB verification code is NEWEST88.").decode("utf-8")
        mock_msg_detail_resp = MagicMock()
        mock_msg_detail_resp.status_code = 200
        mock_msg_detail_resp.json.return_value = {
            "payload": {
                "body": {"data": encoded_body_newest}
            }
        }

        async def mock_get(url, **kwargs):
            if "messages/msg_newest" in url:
                return mock_msg_detail_resp
            return mock_messages_resp

        with patch("httpx.AsyncClient.get", side_effect=mock_get):
            code = await service.fetch_latest_verification_code(company_name="MongoDB")
            assert code == "NEWEST88"


@pytest.mark.asyncio
async def test_gmail_service_expired_oauth_token_refresh(tmp_path):
    client_json = tmp_path / "gmail_oauth_client.json"
    client_json.write_text(json.dumps({
        "installed": {
            "client_id": "test_client_id",
            "client_secret": "test_client_secret"
        }
    }))

    token_json = tmp_path / "gmail_oauth_token.json"
    token_json.write_text(json.dumps({
        "access_token": "expired_access_token",
        "refresh_token": "valid_refresh_token"
    }))

    service = GmailVerificationService(
        client_secrets_path=str(client_json),
        token_path=str(token_json)
    )

    mock_profile_expired_resp = MagicMock()
    mock_profile_expired_resp.status_code = 401

    mock_refresh_success_resp = MagicMock()
    mock_refresh_success_resp.status_code = 200
    mock_refresh_success_resp.json.return_value = {
        "access_token": "newly_refreshed_access_token",
        "expires_in": 3600
    }

    async def mock_get(url, **kwargs):
        return mock_profile_expired_resp

    async def mock_post(url, **kwargs):
        return mock_refresh_success_resp

    with patch("httpx.AsyncClient.get", side_effect=mock_get), \
         patch("httpx.AsyncClient.post", side_effect=mock_post):

        token = await service.get_valid_access_token()
        assert token == "newly_refreshed_access_token"

        with open(token_json, "r", encoding="utf-8") as f:
            updated_data = json.load(f)
            assert updated_data["access_token"] == "newly_refreshed_access_token"


@pytest.mark.asyncio
async def test_detect_security_challenge_types():
    inspector = FormInspector()
    
    # Case A: CAPTCHA
    mock_page_captcha = AsyncMock()
    mock_frame = AsyncMock()
    mock_page_captcha.frames = [mock_frame]
    mock_page_captcha.content = AsyncMock(return_value="<html>recaptcha challenge</html>")
    mock_frame.query_selector.return_value = MagicMock()
    
    challenge_captcha = await inspector.detect_security_challenge(mock_page_captcha)
    assert challenge_captcha == "CAPTCHA"

    # Case B: EMAIL_VERIFICATION_CODE
    mock_page_email = AsyncMock()
    mock_page_email.frames = []
    mock_page_email.content = AsyncMock(return_value="<html>A verification code was sent to candidate@example.com. Enter the 8-character code to confirm.</html>")
    mock_page_email.query_selector = AsyncMock(return_value=MagicMock())
    
    challenge_email = await inspector.detect_security_challenge(mock_page_email)
    assert challenge_email == "EMAIL_VERIFICATION_CODE"

    # Case C: SMS_OTP
    mock_page_sms = AsyncMock()
    mock_page_sms.frames = []
    mock_page_sms.content = AsyncMock(return_value="<html>SMS text message code sent to mobile phone.</html>")
    mock_page_sms.query_selector = AsyncMock(return_value=None)
    
    challenge_sms = await inspector.detect_security_challenge(mock_page_sms)
    assert challenge_sms == "SMS_OTP"

    # Case D: MULTI_SECURITY_CHALLENGE (SMS + EMAIL_VERIFICATION_CODE)
    mock_page_multi = AsyncMock()
    mock_page_multi.frames = []
    mock_page_multi.content = AsyncMock(return_value="<html>SMS text message verification code sent.</html>")
    mock_page_multi.query_selector = AsyncMock(return_value=MagicMock())
    
    challenge_multi = await inspector.detect_security_challenge(mock_page_multi)
    assert challenge_multi == "MULTI_SECURITY_CHALLENGE"

    # Case E: NONE
    mock_page_none = AsyncMock()
    mock_page_none.frames = []
    mock_page_none.content = AsyncMock(return_value="<html>Regular application form.</html>")
    mock_page_none.query_selector = AsyncMock(return_value=None)
    
    challenge_none = await inspector.detect_security_challenge(mock_page_none)
    assert challenge_none == "NONE"


@pytest.mark.asyncio
async def test_live_gmail_verification_service_with_real_token():
    """
    Live integration test against authorized Gmail account (bitrasrinivaspavan@gmail.com).
    Verifies OAuth token presence, profile access, and safe code extraction without logging sensitive data.
    """
    token_path = os.path.abspath("storage/credentials/gmail_oauth_token.json")
    if not os.path.exists(token_path):
        pytest.skip("Real OAuth token file storage/credentials/gmail_oauth_token.json does not exist on disk.")

    service = GmailVerificationService(token_path=token_path)
    assert service.is_oauth_configured() is True

    access_token = await service.get_valid_access_token()
    assert access_token is not None

    # Verify profile email safely
    import httpx
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile",
            headers={"Authorization": f"Bearer {access_token}"},
        )
        assert resp.status_code == 200
        email = resp.json().get("emailAddress")
        assert email.lower() == "bitrasrinivaspavan@gmail.com"

    # Fetch latest MongoDB verification code safely
    code = await service.fetch_latest_verification_code(company_name="MongoDB")
    if code is not None:
        assert len(code) == 8
        assert isinstance(code, str)
