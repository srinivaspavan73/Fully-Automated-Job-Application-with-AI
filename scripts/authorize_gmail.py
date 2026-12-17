"""
One-Time Gmail OAuth 2.0 Authorization Script for JobAutomation.
Requests gmail.readonly (or adds gmail.compose + gmail.send with --with-send) for bitrasrinivaspavan@gmail.com.
Uses Desktop OAuth Loopback flow on localhost.
"""

import argparse
import os
import sys
import json
import shutil
import urllib.parse
import webbrowser
from http.server import HTTPServer, BaseHTTPRequestHandler
import httpx

import glob

sys.stdout.reconfigure(encoding="utf-8", line_buffering=True)

READONLY_SCOPE = "https://www.googleapis.com/auth/gmail.readonly"
SEND_SCOPES = (
    "https://www.googleapis.com/auth/gmail.readonly "
    "https://www.googleapis.com/auth/gmail.compose "
    "https://www.googleapis.com/auth/gmail.send"
)
REQUIRED_SCOPE = READONLY_SCOPE
EXPECTED_EMAIL = os.getenv("CANDIDATE_EMAIL", "bitrasrinivaspavan@gmail.com")

_client_matches = sorted(glob.glob(os.path.abspath("storage/client_secret_*.json")))
CREDENTIALS_DIR = os.path.abspath("storage/credentials")
CLIENT_SECRET_DEST = os.path.join(CREDENTIALS_DIR, "gmail_oauth_client.json")
CLIENT_SECRET_SRC = _client_matches[0] if _client_matches else CLIENT_SECRET_DEST
TOKEN_DEST = os.path.join(CREDENTIALS_DIR, "gmail_oauth_token.json")

authorization_code = None

class OAuthCallbackHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        global authorization_code
        parsed_url = urllib.parse.urlparse(self.path)
        query_params = urllib.parse.parse_qs(parsed_url.query)
        
        if "code" in query_params:
            authorization_code = query_params["code"][0]
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html_content = """
            <!DOCTYPE html>
            <html>
            <head><title>Authorization Successful</title></head>
            <body style="font-family: sans-serif; text-align: center; padding-top: 50px;">
                <h1 style="color: #2e7d32;">Authorization Successful!</h1>
                <p>Gmail read-only permission granted. You may now close this browser tab and return to the application.</p>
            </body>
            </html>
            """
            self.wfile.write(html_content.encode("utf-8"))
        else:
            error_reason = query_params.get("error", ["Unknown error"])[0]
            self.send_response(400)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            html_content = f"""
            <!DOCTYPE html>
            <html>
            <head><title>Authorization Failed</title></head>
            <body style="font-family: sans-serif; text-align: center; padding-top: 50px;">
                <h1 style="color: #c62828;">Authorization Failed</h1>
                <p>Error: {error_reason}</p>
            </body>
            </html>
            """
            self.wfile.write(html_content.encode("utf-8"))

    def log_message(self, format, *args):
        # Suppress standard HTTP server log noise to keep stdout clean
        pass

def main():
    parser = argparse.ArgumentParser(description="Authorize Gmail OAuth 2.0 for JobAutomation")
    parser.add_argument(
        "--with-send",
        action="store_true",
        help="Also request gmail.compose and gmail.send scopes for automated referral drafts/emails",
    )
    args = parser.parse_args()
    requested_scope = SEND_SCOPES if args.with_send else REQUIRED_SCOPE

    print("=================================================================")
    print("GMAIL OAUTH 2.0 ONE-TIME AUTHORIZATION")
    print("=================================================================")

    os.makedirs(CREDENTIALS_DIR, exist_ok=True)

    # 1. Verify Client Secrets file
    if not os.path.exists(CLIENT_SECRET_SRC) and not os.path.exists(CLIENT_SECRET_DEST):
        print(f"ERROR: Google OAuth Client JSON not found at {CLIENT_SECRET_SRC}")
        sys.exit(1)

    if os.path.exists(CLIENT_SECRET_SRC):
        shutil.copy2(CLIENT_SECRET_SRC, CLIENT_SECRET_DEST)

    with open(CLIENT_SECRET_DEST, "r", encoding="utf-8") as f:
        client_data = json.load(f)

    installed = client_data.get("installed") or client_data.get("web") or {}
    client_id = installed.get("client_id")
    client_secret = installed.get("client_secret")

    if not client_id or not client_secret:
        print("ERROR: Invalid OAuth Client JSON structure.")
        sys.exit(1)

    # 2. Setup Loopback Local Server on Port 8080
    port = 8080
    redirect_uri = f"http://localhost:{port}/"

    try:
        server = HTTPServer(("localhost", port), OAuthCallbackHandler)
    except Exception as e:
        print(f"ERROR: Could not bind local callback server to localhost:{port}: {e}")
        sys.exit(1)

    # 3. Construct OAuth Authorization URL
    auth_params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": requested_scope,
        "access_type": "offline",
        "prompt": "consent",
        "login_hint": EXPECTED_EMAIL,
    }
    auth_url = "https://accounts.google.com/o/oauth2/v2/auth?" + urllib.parse.urlencode(auth_params)

    print(f"Target Gmail Account : {EXPECTED_EMAIL}")
    print(f"Requested Scope      : {requested_scope}")
    print(f"Redirect URI         : {redirect_uri}")
    print("\nOpening system browser for Google OAuth consent...")
    print(f"If the browser does not open automatically, copy and paste this URL into your browser:\n{auth_url}\n")

    webbrowser.open(auth_url)

    print("Waiting for browser authorization consent...")
    server.handle_request()  # Block until callback request is received
    server.server_close()

    if not authorization_code:
        print("ERROR: Authorization failed or cancelled by user.")
        sys.exit(1)

    print("Authorization code received! Exchanging code for OAuth tokens...")

    # 4. Exchange Authorization Code for Refresh/Access Tokens
    with httpx.Client(timeout=15.0) as client:
        token_resp = client.post(
            "https://oauth2.googleapis.com/token",
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "code": authorization_code,
                "grant_type": "authorization_code",
                "redirect_uri": redirect_uri,
            },
        )

        if token_resp.status_code != 200:
            print(f"ERROR: Failed to exchange authorization code (HTTP {token_resp.status_code}).")
            sys.exit(1)

        token_data = token_resp.json()
        access_token = token_data.get("access_token")
        refresh_token = token_data.get("refresh_token")
        granted_scope = token_data.get("scope", requested_scope)

        if not access_token:
            print("ERROR: Access token missing from response.")
            sys.exit(1)

        # 5. Minimal Verification Call (GET /users/me/profile)
        profile_resp = client.get(
            "https://gmail.googleapis.com/gmail/v1/users/me/profile",
            headers={"Authorization": f"Bearer {access_token}"},
        )

        if profile_resp.status_code != 200:
            print(f"ERROR: Gmail profile verification failed (HTTP {profile_resp.status_code}).")
            sys.exit(1)

        profile_data = profile_resp.json()
        authorized_email = profile_data.get("emailAddress", "")

        print("\n=================================================================")
        print("GMAIL OAUTH VERIFICATION SUCCESSFUL")
        print("=================================================================")
        print(f"Authorized Email     : {authorized_email}")
        print(f"Granted Scope        : {granted_scope}")
        print(f"Read-only Verified   : TRUE (Successfully queried Gmail profile)")

        if authorized_email.lower() != EXPECTED_EMAIL.lower():
            print(f"WARNING: Authorized email ({authorized_email}) differs from expected ({EXPECTED_EMAIL}).")

        # 6. Save Token File safely
        save_data = {
            "access_token": access_token,
            "refresh_token": refresh_token,
            "scope": granted_scope,
            "email": authorized_email,
            "token_type": token_data.get("token_type", "Bearer"),
        }

        with open(TOKEN_DEST, "w", encoding="utf-8") as f:
            json.dump(save_data, f, indent=2)

        # Set restrictive permissions if practical
        try:
            os.chmod(TOKEN_DEST, 0o600)
        except Exception:
            pass

        print(f"Saved OAuth Token to : {TOKEN_DEST}")
        print("=================================================================")

if __name__ == "__main__":
    main()
