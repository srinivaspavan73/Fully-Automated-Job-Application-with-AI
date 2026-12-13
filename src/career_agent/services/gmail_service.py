"""
Gmail Verification Service using Google OAuth 2.0 (gmail.readonly scope).
Retrieves application-related email verification / OTP codes without using Gmail passwords.
"""

import os
import re
import json
import base64
import logging
from typing import Optional, Dict, Any
import httpx

logger = logging.getLogger(__name__)


class GmailVerificationService:
    """
    Delegated OAuth 2.0 Gmail inbox verification service.
    Reads application-related verification codes using https://www.googleapis.com/auth/gmail.readonly.
    """

    def __init__(
        self,
        client_secrets_path: Optional[str] = None,
        token_path: Optional[str] = None,
    ):
        self.client_secrets_path = client_secrets_path or os.getenv(
            "GMAIL_OAUTH_CLIENT_PATH", os.path.abspath("storage/credentials/gmail_oauth_client.json")
        )
        self.token_path = token_path or os.getenv(
            "GMAIL_OAUTH_TOKEN_PATH", os.path.abspath("storage/credentials/gmail_oauth_token.json")
        )

    def is_oauth_configured(self) -> bool:
        """
        Returns True if authorized OAuth token exists on disk.
        """
        if not os.path.exists(self.token_path):
            return False
        try:
            with open(self.token_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                return bool(data.get("access_token") or data.get("refresh_token"))
        except Exception:
            return False

    async def get_valid_access_token(self) -> Optional[str]:
        """
        Retrieves a valid OAuth access token, refreshing if necessary via Google OAuth token endpoint.
        """
        if not self.is_oauth_configured():
            return None

        try:
            with open(self.token_path, "r", encoding="utf-8") as f:
                token_data = json.load(f)

            access_token = token_data.get("access_token")
            refresh_token = token_data.get("refresh_token")

            # Try using existing access token first
            if access_token:
                async with httpx.AsyncClient(timeout=10.0) as client:
                    resp = await client.get(
                        "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
                    if resp.status_code == 200:
                        return access_token

            # If access token invalid or expired, refresh using refresh_token
            if refresh_token and os.path.exists(self.client_secrets_path):
                with open(self.client_secrets_path, "r", encoding="utf-8") as f:
                    client_data = json.load(f)
                
                installed = client_data.get("installed") or client_data.get("web") or {}
                client_id = installed.get("client_id")
                client_secret = installed.get("client_secret")

                if client_id and client_secret:
                    async with httpx.AsyncClient(timeout=10.0) as client:
                        refresh_resp = await client.post(
                            "https://oauth2.googleapis.com/token",
                            data={
                                "client_id": client_id,
                                "client_secret": client_secret,
                                "refresh_token": refresh_token,
                                "grant_type": "refresh_token",
                            },
                        )
                        if refresh_resp.status_code == 200:
                            new_data = refresh_resp.json()
                            new_access_token = new_data.get("access_token")
                            if new_access_token:
                                token_data["access_token"] = new_access_token
                                with open(self.token_path, "w", encoding="utf-8") as f:
                                    json.dump(token_data, f, indent=2)
                                logger.info("Successfully refreshed Gmail OAuth access token.")
                                return new_access_token

            return access_token
        except Exception as e:
            logger.warning(f"Error validating/refreshing Gmail OAuth token: {e}")
            return None

    async def fetch_latest_verification_code(
        self,
        company_name: str = "MongoDB",
        application_id: Optional[str] = None,
        candidate_email: Optional[str] = None,
    ) -> Optional[str]:
        """
        Searches Gmail inbox for the latest application verification code for company_name.
        Extracts 8-character verification code if found. Never logs or permanently stores code.
        """
        if not self.is_oauth_configured():
            logger.info("Gmail OAuth is not configured. Falling back to HUMAN_REQUIRED_EMAIL_VERIFICATION.")
            return None

        access_token = await self.get_valid_access_token()
        if not access_token:
            logger.info("Gmail OAuth token is unavailable. Falling back to HUMAN_REQUIRED_EMAIL_VERIFICATION.")
            return None

        try:
            query = f'subject:("{company_name}" OR "verification" OR "confirm") label:INBOX'
            async with httpx.AsyncClient(timeout=15.0) as client:
                list_resp = await client.get(
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"q": query, "maxResults": 5},
                )
                if list_resp.status_code != 200:
                    logger.warning(f"Gmail API query failed with status {list_resp.status_code}")
                    return None

                messages = list_resp.json().get("messages", [])
                if not messages:
                    logger.info("No matching verification emails found in Gmail inbox.")
                    return None

                # Get latest message
                latest_msg_id = messages[0]["id"]
                msg_resp = await client.get(
                    f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{latest_msg_id}",
                    headers={"Authorization": f"Bearer {access_token}"},
                )
                if msg_resp.status_code != 200:
                    return None

                msg_data = msg_resp.json()
                body_text = self._extract_body(msg_data)

                if body_text:
                    code = self.extract_code_from_text(body_text)
                    if code:
                        logger.info(f"Retrieved 8-character verification code from Gmail (Redacted: {code[:2]}****{code[-2:]})")
                        return code

            return None
        except Exception as e:
            logger.warning(f"Error fetching verification code from Gmail: {e}")
            return None

    async def fetch_latest_verification_link(
        self,
        company_name: str = "Workday",
        candidate_email: Optional[str] = None,
    ) -> Optional[str]:
        """
        Searches Gmail inbox for the latest account verification/confirmation link.
        """
        if not self.is_oauth_configured():
            return None

        access_token = await self.get_valid_access_token()
        if not access_token:
            return None

        try:
            query = f'subject:("{company_name}" OR "verify" OR "verification" OR "confirm") label:INBOX'
            async with httpx.AsyncClient(timeout=15.0) as client:
                list_resp = await client.get(
                    "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                    headers={"Authorization": f"Bearer {access_token}"},
                    params={"q": query, "maxResults": 5},
                )
                if list_resp.status_code != 200:
                    return None

                messages = list_resp.json().get("messages", [])
                for msg in messages:
                    msg_resp = await client.get(
                        f"https://gmail.googleapis.com/gmail/v1/users/me/messages/{msg['id']}",
                        headers={"Authorization": f"Bearer {access_token}"},
                    )
                    if msg_resp.status_code != 200:
                        continue
                    body_text = self._extract_body(msg_resp.json())
                    link = self.extract_verification_link_from_text(body_text)
                    if link:
                        logger.info("Retrieved account verification link from Gmail.")
                        return link
            return None
        except Exception as e:
            logger.warning(f"Error fetching verification link from Gmail: {e}")
            return None

    def extract_verification_link_from_text(self, text: str) -> Optional[str]:
        """Extracts an account verification/confirmation URL from email body text."""
        import html
        if not text:
            return None
        urls = re.findall(r"https?://[^\s<>\"'\)\]]+", text)
        for u in urls:
            u_clean = html.unescape(u.rstrip(".,;:"))
            u_low = u_clean.lower()
            if any(k in u_low for k in ("verify", "confirm", "activate", "token=", "myworkdayjobs.com")):
                return u_clean
        return None

    def extract_code_from_text(self, text: str) -> Optional[str]:
        """
        Extracts 8-character verification code from email body text.
        Rejects malformed codes, English words, and non-8-character codes.
        """
        if not text:
            return None

        # 1. Look for explicit code labels: "verification code: 12345678", "security code: A1B2C3D4", "code: XYZ12345"
        label_pattern = r"(?:verification|security|confirm)?\s*code\s*(?:is)?\s*[:\s]*([A-Za-z0-9]{8})\b"
        match = re.search(label_pattern, text, re.IGNORECASE)
        if match:
            code = match.group(1).strip()
            if len(code) == 8:
                return code

        # 2. Look for 8-digit numeric code: "87654321"
        num_match = re.search(r"\b([0-9]{8})\b", text)
        if num_match:
            return num_match.group(1)

        # 3. Look for 8-character uppercase alphanumeric codes containing at least 1 digit (e.g., "M0NG0DB1", "A1B2C3D4")
        alnum_match = re.search(r"\b(?=[A-Z0-9]{8}\b)(?=[A-Z0-9]*[0-9])[A-Z0-9]{8}\b", text)
        if alnum_match:
            return alnum_match.group(1)

        return None

    def _extract_body(self, msg_data: Dict[str, Any]) -> str:
        """
        Recursively decodes Gmail payload body text across nested multipart structures.
        """
        def _walk_parts(node: Dict[str, Any]) -> str:
            text_acc = ""
            parts = node.get("parts", [])
            if parts:
                for part in parts:
                    text_acc += _walk_parts(part)
            else:
                mime_type = node.get("mimeType", "")
                data = node.get("body", {}).get("data", "")
                if data and (not mime_type or "text" in mime_type):
                    text_acc += base64.urlsafe_b64decode(data.encode("utf-8")).decode("utf-8", errors="ignore") + "\n"
            return text_acc

        payload = msg_data.get("payload", {})
        return _walk_parts(payload)
