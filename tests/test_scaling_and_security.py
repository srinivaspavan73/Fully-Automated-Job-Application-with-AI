"""
Unit tests for AdaptiveRateLimiter, CircuitBreaker, BatchWorkerPool, CredentialVault, and TextSanitizer.
"""

import pytest
import asyncio
from dataclasses import dataclass
from career_agent.services.rate_limiter import AdaptiveRateLimiter, DomainCircuitBreaker
from career_agent.services.worker_pool import BatchWorkerPool
from career_agent.core.security import CredentialVault
from career_agent.core.sanitizer import TextSanitizer


@dataclass
class MockCompanyItem:
    domain: str


@pytest.mark.asyncio
async def test_adaptive_rate_limiter_and_circuit_breaker():
    limiter = AdaptiveRateLimiter(default_min_delay=0.01, default_max_delay=0.02)
    domain = "testdomain.com"

    # Acquire clearance
    cleared = await limiter.acquire(domain)
    assert cleared

    # Report 5 consecutive failures to open circuit breaker
    for _ in range(5):
        limiter.report_result(domain, 429)

    # Next acquire should be rejected due to OPEN circuit breaker
    cleared_after_failures = await limiter.acquire(domain)
    assert not cleared_after_failures


@pytest.mark.asyncio
async def test_batch_worker_pool():
    pool = BatchWorkerPool(max_concurrent_workers=3)
    items = [MockCompanyItem(domain=f"company{i}.com") for i in range(5)]

    async def mock_task(item):
        return {"domain": item.domain, "status": "SUCCESS", "jobs_found": 2}

    results = await pool.execute_batch(items, mock_task)
    assert len(results) == 5
    assert all(r["status"] == "SUCCESS" for r in results)


def test_credential_vault_encrypt_decrypt():
    vault = CredentialVault(passphrase="test_secret_passphrase_123")
    secret = "SuperSecretPassword123!"

    encrypted = vault.encrypt(secret)
    assert encrypted != secret
    assert len(encrypted) > 0

    decrypted = vault.decrypt(encrypted)
    assert decrypted == secret


def test_text_sanitizer_redacts_credentials():
    raw_log = "Error connecting with api_key='sk_live_12345' and Bearer eyJhbGciOiJIUzI1NiIsIn"
    sanitized = TextSanitizer.sanitize(raw_log)

    assert "sk_live_12345" not in sanitized
    assert "[REDACTED_API_KEY]" in sanitized
    assert "[REDACTED_TOKEN]" in sanitized
