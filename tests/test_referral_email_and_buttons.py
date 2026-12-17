import json
from email import policy
from email.parser import BytesParser
from pathlib import Path

import pytest

from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.gmail_service import GmailVerificationService
from career_agent.services.referral_email_service import (
    ReferralEmailService,
    build_mime_message,
    compose_referral_email,
    infer_referral_context,
)
from career_agent.services.telegram_job_ingest import (
    extract_message_emails,
    extract_outbound_apply_links,
)


def _sample_profile() -> CandidateProfileSchema:
    return CandidateProfileSchema(
        personal={
            "first_name": "Bitra",
            "last_name": "Pavan Kumar",
            "legal_name": "Bitra Pavan Kumar",
            "email": "bitrasrinivaspavan@gmail.com",
            "phone": "+91 8555866173",
            "address": {
                "street_address": "Madhapur",
                "city": "Hyderabad",
                "state": "Telangana",
                "postal_code": "500081",
                "country": "India",
            },
            "links": {
                "linkedin": "https://linkedin.com/in/bitrapavankumar",
                "github": "https://github.com/srinivaspavan73",
            },
        },
        education=[
            {
                "id": "edu-1",
                "institution": "KKR and KSR Institute of Technology and Sciences",
                "degree": "Bachelor of Technology",
                "field_of_study": "Computer Science and Data Science",
                "start_date": "2021",
                "end_date": "2025",
                "gpa": "8.00 CGPA",
            }
        ],
        work_experience=[
            {
                "id": "exp-0",
                "company": "Cognizant",
                "title": "AI Developer",
                "location": "Hyderabad, India",
                "start_date": "2026-01",
                "is_current": True,
                "skills": ["Python", "LLM", "RAG", "SQL"],
                "bullets": ["Engineered 4 LLM-powered agent workflows"],
            }
        ],
        projects=[],
        skills_matrix={"languages": ["Python"], "frameworks": [], "databases": [], "tools": [], "cloud": []},
        standard_answers={
            "work_authorization_us": True,
            "work_authorization_india": True,
            "sponsorship_required": True,
            "notice_period_days": 15,
            "willing_to_relocate": True,
            "preferred_work_arrangement": "any",
            "previously_worked_for_company": False,
            "previously_worked_companies": ["Cognizant"],
        },
    )


def test_extract_emails_and_broad_apply_links():
    text = (
        "Company: Razorpay\nRole: Software Engineer\n"
        "Send resume to referrals@razorpay.com or noreply@razorpay.com "
        "and CC bitrasrinivaspavan@gmail.com."
    )
    emails = extract_message_emails(text, exclude_emails=["bitrasrinivaspavan@gmail.com"])
    assert emails == ["referrals@razorpay.com"]

    company, role = infer_referral_context(text, emails[0])
    assert company == "Razorpay"
    assert role == "Software Engineer"

    html = (
        "<html><body>"
        "<a href='https://careers.razorpay.com/jobs/123'>Official Company Website</a>"
        "<a href='https://other.example/form'>Registration Link</a>"
        "<a href='https://instagram.com/page'>Official Company Website</a>"
        "</body></html>"
    )
    links = extract_outbound_apply_links("https://frontlinesmedia.in/post-1", html)
    assert links == [
        "https://careers.razorpay.com/jobs/123",
        "https://other.example/form",
    ]


def test_compose_referral_email_and_mime_attachment(tmp_path: Path):
    pdf = tmp_path / "resume.pdf"
    pdf.write_bytes(b"%PDF-1.4 dummy pdf")
    composed = compose_referral_email(
        profile=_sample_profile(),
        recipient_email="referrals@razorpay.com",
        company="Razorpay",
        role_title="Software Engineer",
        attachment_path=str(pdf),
    )
    assert "Cognizant" in composed.body
    assert "AI Developer" in composed.body
    assert "8.00 CGPA" in composed.body
    raw_bytes = build_mime_message("bitrasrinivaspavan@gmail.com", composed)
    parsed = BytesParser(policy=policy.default).parsebytes(raw_bytes)
    assert parsed["To"] == "referrals@razorpay.com"
    attachments = [part.get_filename() for part in parsed.iter_attachments()]
    assert attachments == ["resume.pdf"]


@pytest.mark.asyncio
async def test_referral_email_service_preview_dedup_and_scope_check(tmp_path: Path):
    token_path = tmp_path / "token.json"
    token_path.write_text(json.dumps({"access_token": "tok", "scope": "https://www.googleapis.com/auth/gmail.readonly"}))
    log_path = tmp_path / "outreach_log.json"

    gmail = GmailVerificationService(token_path=str(token_path))
    svc = ReferralEmailService(gmail_service=gmail, log_path=log_path, max_daily_emails=10)
    composed = compose_referral_email(
        profile=_sample_profile(),
        recipient_email="refer@acme.com",
        company="Acme",
        role_title="AI Developer",
    )

    res1 = await svc.process_outreach(composed, "bitrasrinivaspavan@gmail.com", mode="preview")
    assert res1["status"] == "QUEUED_PREVIEW"

    res_dup = await svc.process_outreach(composed, "bitrasrinivaspavan@gmail.com", mode="preview")
    assert res_dup["status"] == "SKIPPED_DUPLICATE"

    composed2 = compose_referral_email(
        profile=_sample_profile(),
        recipient_email="refer2@acme.com",
        company="Acme",
        role_title="Backend Engineer",
    )
    res_scope = await svc.process_outreach(composed2, "bitrasrinivaspavan@gmail.com", mode="send")
    assert res_scope["status"] == "NEEDS_GMAIL_SEND_SCOPE"


@pytest.mark.asyncio
async def test_referral_email_thread_id_and_alias_reply_detection(tmp_path, httpx_mock):
    token_path = tmp_path / "gmail_token.json"
    token_path.write_text(
        json.dumps({
            "access_token": "tok-live",
            "expires_at": "2099-01-01T00:00:00+00:00",
            "scope": "https://www.googleapis.com/auth/gmail.readonly https://www.googleapis.com/auth/gmail.send",
        })
    )
    log_path = tmp_path / "outreach_log.json"
    gmail = GmailVerificationService(token_path=str(token_path))
    svc = ReferralEmailService(gmail_service=gmail, log_path=log_path)

    httpx_mock.add_response(
        method="GET",
        url="https://gmail.googleapis.com/gmail/v1/users/me/profile",
        json={"emailAddress": "bitrasrinivaspavan@gmail.com"},
        status_code=200,
    )
    httpx_mock.add_response(
        method="POST",
        url="https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
        json={"id": "msg-101", "threadId": "thr-9001"},
        status_code=200,
    )
    composed = compose_referral_email(
        profile=_sample_profile(),
        recipient_email="alice@company.com",
        company="CompanyX",
        role_title="Software Engineer",
    )
    sent = await svc.process_outreach(composed, "bitrasrinivaspavan@gmail.com", mode="send")
    assert sent["status"] == "SENT"
    assert sent["thread_id"] == "thr-9001"

    # Reply comes from an alternate corporate alias in the same Gmail thread
    httpx_mock.add_response(
        method="GET",
        url="https://gmail.googleapis.com/gmail/v1/users/me/profile",
        json={"emailAddress": "bitrasrinivaspavan@gmail.com"},
        status_code=200,
    )
    httpx_mock.add_response(
        method="GET",
        url="https://gmail.googleapis.com/gmail/v1/users/me/threads/thr-9001?format=metadata&metadataHeaders=From",
        json={
            "messages": [
                {"id": "m1", "labelIds": ["SENT"], "payload": {"headers": [{"name": "From", "value": "bitrasrinivaspavan@gmail.com"}]}},
                {"id": "m2", "labelIds": ["INBOX"], "payload": {"headers": [{"name": "From", "value": "Alice Alias <alice.work@company-corp.com>"}]}},
            ]
        },
        status_code=200,
    )
    replied = await svc.check_gmail_replies(["alice@company.com"], sender_email="bitrasrinivaspavan@gmail.com")
    assert "alice@company.com" in replied
