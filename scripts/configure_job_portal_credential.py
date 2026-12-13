#!/usr/bin/env python
"""
Local CLI Tool to securely configure JOB_PORTAL_PASSWORD using Windows DPAPI / OS Vault.
Ensures zero exposure in shell history, logs, outputs, or source code.
"""

import sys
import getpass
from pathlib import Path

# Add project root src/ to sys.path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from career_agent.core.security import JobPortalCredentialStore


def main():
    print("=" * 60)
    print("Job Portal Credential Configuration Tool")
    print("=" * 60)
    print("Configuring local predefined job portal password...\n")

    try:
        pw1 = getpass.getpass("Job portal password: ")
        if not pw1:
            print("Error: Password cannot be empty.")
            sys.exit(1)

        pw2 = getpass.getpass("Confirm password: ")
        if pw1 != pw2:
            print("Error: Passwords do not match.")
            sys.exit(1)

        store = JobPortalCredentialStore()
        store.save_job_portal_password(pw1)

        print("\nCredential configured successfully.")
        print("credential_id = job_portal_default")

    except Exception as e:
        print(f"\nFailed to configure credential: {e}")
        sys.exit(1)


if __name__ == "__main__":
    main()
