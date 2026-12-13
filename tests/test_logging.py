from career_agent.core.logging import SensitiveDataFilter

def test_sensitive_data_redaction():
    filter_inst = SensitiveDataFilter()
    
    # Passwords / Tokens
    assert filter_inst.redact("password=SuperSecret123!") == "password=[REDACTED]"
    assert filter_inst.redact("api_key='secret-key-123'") == "api_key=[REDACTED]"
    assert filter_inst.redact("Authorization: Bearer mytoken123") == "Authorization: Bearer [REDACTED]"
    
    # Emails & Phone numbers
    assert filter_inst.redact("User email is john.doe@example.com") == "User email is [EMAIL_REDACTED]"
    assert filter_inst.redact("Contact number +1-555-123-4567 in record") == "Contact number [PHONE_REDACTED] in record"

def test_non_sensitive_log_unaffected():
    filter_inst = SensitiveDataFilter()
    msg = "Job discovery task completed for company Acme Corp"
    assert filter_inst.redact(msg) == msg
