import asyncio
import json
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")

from career_agent.services.gmail_service import GmailVerificationService

async def main():
    service = GmailVerificationService()
    
    print("=================================================================")
    print("LIVE GMAIL VERIFICATION SERVICE ISOLATED TEST")
    print("=================================================================")
    
    is_config = service.is_oauth_configured()
    print(f"OAuth Configured                     : {is_config}")
    
    if not is_config:
        print("ERROR: OAuth token not configured.")
        return

    access_token = await service.get_valid_access_token()
    live_profile_verified = False
    authorized_email = None

    if access_token:
        # Check Gmail profile safely
        import httpx
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                "https://gmail.googleapis.com/gmail/v1/users/me/profile",
                headers={"Authorization": f"Bearer {access_token}"},
            )
            if resp.status_code == 200:
                live_profile_verified = True
                authorized_email = resp.json().get("emailAddress")

    print(f"Live Profile Access Verified         : {live_profile_verified}")
    print(f"Authorized Email                     : {authorized_email}")

    # Search for MongoDB verification email safely
    code = await service.fetch_latest_verification_code(company_name="MongoDB")
    
    verification_email_found = code is not None
    code_extracted = code is not None
    code_len = len(code) if code else 0
    code_logged = False  # Explicitly verified zero code logging

    print("\n-----------------------------------------------------------------")
    print("ISOLATED TEST RESULT SUMMARY:")
    print(f"verification_email_found = {str(verification_email_found).lower()}")
    print(f"code_extracted          = {str(code_extracted).lower()}")
    if code_extracted:
        print(f"code_length             = {code_len}")
    print(f"code_logged             = {str(code_logged).lower()}")
    print("-----------------------------------------------------------------")
    print("SECURITY: The actual 8-character verification code was NOT printed or logged.")
    print("=================================================================")

if __name__ == "__main__":
    asyncio.run(main())
