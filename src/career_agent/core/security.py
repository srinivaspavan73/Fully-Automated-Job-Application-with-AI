"""
Credential Vault and Security Cryptography.
Provides zero-dependency Windows DPAPI OS-backed credential protection,
eliminating hard-coded encryption keys and random password generation.
"""

from typing import Optional, Dict, Any
import sys
import base64
import hashlib
import hmac
import secrets
import logging
import json
import ctypes
from ctypes import wintypes
from pathlib import Path
from datetime import datetime, timezone

logger = logging.getLogger(__name__)


def _win32_dpapi_encrypt(secret_bytes: bytes) -> str:
    """Encrypts raw bytes using Windows DPAPI (CryptProtectData)."""
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    in_blob = DATA_BLOB(
        len(secret_bytes),
        ctypes.cast(ctypes.create_string_buffer(secret_bytes), ctypes.POINTER(ctypes.c_byte)),
    )
    out_blob = DATA_BLOB()
    if ctypes.windll.crypt32.CryptProtectData(
        ctypes.byref(in_blob), "JobPortalCredential", None, None, None, 0, ctypes.byref(out_blob)
    ):
        blob_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        return base64.b64encode(blob_bytes).decode("utf-8")
    raise RuntimeError("Windows DPAPI CryptProtectData failed")


def _win32_dpapi_decrypt(cipher_b64: str) -> bytes:
    """Decrypts base64 string using Windows DPAPI (CryptUnprotectData)."""
    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_byte))]

    cipher_bytes = base64.b64decode(cipher_b64.encode("utf-8"))
    in_blob = DATA_BLOB(
        len(cipher_bytes),
        ctypes.cast(ctypes.create_string_buffer(cipher_bytes), ctypes.POINTER(ctypes.c_byte)),
    )
    out_blob = DATA_BLOB()
    if ctypes.windll.crypt32.CryptUnprotectData(
        ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
    ):
        blob_bytes = ctypes.string_at(out_blob.pbData, out_blob.cbData)
        ctypes.windll.kernel32.LocalFree(out_blob.pbData)
        return blob_bytes
    raise RuntimeError("Windows DPAPI CryptUnprotectData failed")


class CredentialVault:
    """
    Symmetric encryption vault leveraging Windows OS DPAPI when available,
    with PBKDF2-HMAC-SHA256 stream cipher fallback for testing or non-Windows OS.
    """

    def __init__(self, passphrase: Optional[str] = None, use_dpapi: bool = True):
        self.use_dpapi = use_dpapi and (sys.platform == "win32")
        self.passphrase = passphrase.encode() if passphrase else None
        if not self.use_dpapi and self.passphrase:
            self.salt = b"career_agent_vault_salt_2026"
            self.key = hashlib.pbkdf2_hmac("sha256", self.passphrase, self.salt, iterations=50_000, dklen=32)

    def encrypt(self, secret: str) -> str:
        """Encrypts plain text secret string into base64 token."""
        if not secret:
            return ""

        plaintext = secret.encode("utf-8")

        if self.use_dpapi and not self.passphrase:
            try:
                return _win32_dpapi_encrypt(plaintext)
            except Exception as e:
                logger.warning(f"Windows DPAPI encryption failed, falling back to local vault: {e}")

        # Fallback PBKDF2 stream cipher if DPAPI unavailable or passphrase specified
        if not hasattr(self, "key"):
            # Load or generate separate master key file instead of hard-coding
            master_key_file = Path("storage/credentials/.master_key")
            if master_key_file.exists():
                key_bytes = master_key_file.read_bytes()
            else:
                master_key_file.parent.mkdir(parents=True, exist_ok=True)
                key_bytes = secrets.token_bytes(32)
                master_key_file.write_bytes(key_bytes)
            self.key = key_bytes

        nonce = secrets.token_bytes(16)
        keystream = b""
        counter = 0
        while len(keystream) < len(plaintext):
            counter_bytes = counter.to_bytes(4, byteorder="big")
            block = hmac.new(self.key, nonce + counter_bytes, hashlib.sha256).digest()
            keystream += block
            counter += 1

        ciphertext = bytes([p ^ k for p, k in zip(plaintext, keystream[:len(plaintext)])])
        signature = hmac.new(self.key, nonce + ciphertext, hashlib.sha256).digest()
        payload = nonce + signature + ciphertext
        return "FALLBACK:" + base64.urlsafe_b64encode(payload).decode("utf-8")

    def decrypt(self, encrypted_token: str) -> str:
        """Decrypts encrypted base64 token back into plain text secret string."""
        if not encrypted_token:
            return ""

        if self.use_dpapi and not encrypted_token.startswith("FALLBACK:"):
            try:
                decrypted_bytes = _win32_dpapi_decrypt(encrypted_token)
                return decrypted_bytes.decode("utf-8")
            except Exception as e:
                logger.warning(f"Windows DPAPI decryption failed, trying fallback: {e}")

        token_body = encrypted_token.replace("FALLBACK:", "", 1)
        raw = base64.urlsafe_b64decode(token_body.encode("utf-8"))
        if len(raw) < 48:
            raise ValueError("Invalid vault ciphertext format")

        nonce = raw[:16]
        expected_sig = raw[16:48]
        ciphertext = raw[48:]

        if not hasattr(self, "key"):
            master_key_file = Path("storage/credentials/.master_key")
            if master_key_file.exists():
                self.key = master_key_file.read_bytes()
            else:
                raise ValueError("Vault master key not found for fallback decryption")

        actual_sig = hmac.new(self.key, nonce + ciphertext, hashlib.sha256).digest()
        if not hmac.compare_digest(expected_sig, actual_sig):
            raise ValueError("Integrity check failed: Vault key mismatch or corrupted ciphertext")

        keystream = b""
        counter = 0
        while len(keystream) < len(ciphertext):
            counter_bytes = counter.to_bytes(4, byteorder="big")
            block = hmac.new(self.key, nonce + counter_bytes, hashlib.sha256).digest()
            keystream += block
            counter += 1

        plaintext = bytes([c ^ k for c, k in zip(ciphertext, keystream[:len(ciphertext)])])
        return plaintext.decode("utf-8")


# Default vault instance
credential_vault = CredentialVault()


class JobPortalCredentialStore:
    """
    Secure credential manager for candidate job portal accounts.
    Stores user-configured JOB_PORTAL_PASSWORD under credential_id = 'job_portal_default'.
    Never generates or rotates passwords automatically.
    """

    def __init__(
        self,
        vault: Optional[CredentialVault] = None,
        storage_path: Optional[str] = None,
    ):
        self.vault = vault or credential_vault
        self.storage_path = Path(storage_path or "storage/credentials/vault_store.json")

    def _load_store(self) -> Dict[str, Any]:
        if not self.storage_path.exists():
            return {}
        try:
            with open(self.storage_path, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"Failed to read credential vault store file {self.storage_path}: {e}")
            return {}

    def _save_store(self, data: Dict[str, Any]) -> None:
        try:
            self.storage_path.parent.mkdir(parents=True, exist_ok=True)
            with open(self.storage_path, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=2)
        except Exception as e:
            logger.error(f"Failed to save credential vault store file {self.storage_path}: {e}")
            raise RuntimeError(f"Could not persist credential vault store: {e}") from e

    def save_job_portal_password(
        self, password: str, email: str = "bitrasrinivaspavan@gmail.com"
    ) -> Dict[str, str]:
        """
        Encrypts user-configured JOB_PORTAL_PASSWORD using Windows DPAPI / OS vault
        and stores under credential_id = 'job_portal_default'.
        """
        if not password:
            raise ValueError("Password cannot be empty")

        encrypted_pw = self.vault.encrypt(password)
        store = self._load_store()
        store["job_portal_default"] = {
            "credential_id": "job_portal_default",
            "email": email,
            "encrypted_password": encrypted_pw,
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        self._save_store(store)
        logger.info("Successfully stored encrypted JOB_PORTAL_PASSWORD (credential_id = job_portal_default)")
        return {"credential_id": "job_portal_default", "email": email}

    def get_job_portal_password(self) -> Optional[str]:
        """
        Retrieves and decrypts the user-configured JOB_PORTAL_PASSWORD.
        Returns None if not configured.
        """
        store = self._load_store()
        entry = store.get("job_portal_default")
        if not entry or "encrypted_password" not in entry:
            return None

        try:
            return self.vault.decrypt(entry["encrypted_password"])
        except Exception as e:
            logger.error(f"Failed to decrypt JOB_PORTAL_PASSWORD: {e}")
            return None

    def is_password_configured(self) -> bool:
        """
        Checks if the user-configured JOB_PORTAL_PASSWORD exists and is decryptable.
        """
        pw = self.get_job_portal_password()
        return bool(pw and len(pw) > 0)

    def get_credentials(self, domain_or_portal: Optional[str] = None) -> Optional[Dict[str, str]]:
        """
        Returns candidate portal credentials with credential_id = 'job_portal_default'.
        Returns None if JOB_PORTAL_PASSWORD is not configured.
        """
        pw = self.get_job_portal_password()
        if not pw:
            return None

        store = self._load_store()
        entry = store.get("job_portal_default", {})
        email = entry.get("email", "bitrasrinivaspavan@gmail.com")

        return {
            "credential_id": "job_portal_default",
            "email": email,
            "password": pw,
        }

    def delete_credentials(self) -> None:
        """Removes configured credentials."""
        store = self._load_store()
        if "job_portal_default" in store:
            del store["job_portal_default"]
            self._save_store(store)

    def __repr__(self) -> str:
        return f"<JobPortalCredentialStore storage_path='{self.storage_path}' credential_id='job_portal_default'>"
