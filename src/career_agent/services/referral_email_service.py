"""Personalized referral/apply email composer and Gmail API Draft/Send outreach service."""

from __future__ import annotations

import base64
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from pathlib import Path
from typing import Any, Optional

import httpx

from career_agent.core.logging import logger
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.gmail_service import GmailVerificationService

DEFAULT_OUTREACH_LOG_PATH = Path("storage/credentials/referral_outreach_log.json")
SEND_SCOPES = (
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/gmail.compose",
)


@dataclass
class ComposedReferralEmail:
    recipient_email: str
    company: str
    role_title: str
    subject: str
    body: str
    attachment_path: Optional[str] = None


def infer_referral_context(post_text: str, recipient_email: str) -> tuple[str, str]:
    """Extract conservative (company_name, role_title) from referral post text or email domain."""
    lines = [ln.strip(" -*•\t") for ln in (post_text or "").splitlines() if ln.strip()]
    company = ""
    role = ""

    for ln in lines[:8]:
        low = ln.lower()
        if not company and low.startswith(("company:", "organization:", "org:")):
            company = ln.split(":", 1)[1].strip()
        elif not role and low.startswith(("role:", "position:", "job:", "title:")):
            role = ln.split(":", 1)[1].strip()

    if not company:
        _, _, domain = recipient_email.lower().partition("@")
        if domain and domain not in ("gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "proton.me"):
            company = domain.split(".")[0].replace("-", " ").title()
        else:
            company = "your team"

    if not role:
        role = lines[0][:90] if lines else "Software Engineer / AI Developer"

    return company[:120], role[:140]


def compose_referral_email(
    profile: CandidateProfileSchema,
    recipient_email: str,
    company: str,
    role_title: str,
    post_text: str = "",
    job_url: Optional[str] = None,
    attachment_path: Optional[str] = None,
    recipient_name: Optional[str] = None,
    recipient_role: Optional[str] = None,
) -> ComposedReferralEmail:
    """Compose a concise, factual personalized referral/application email grounded in CandidateProfile."""
    p = profile.personal
    full_name = f"{p.first_name} {p.last_name}".strip()

    current_exp = next((e for e in profile.work_experience if e.is_current), None)
    if current_exp is None and profile.work_experience:
        current_exp = profile.work_experience[0]

    exp_line = ""
    if current_exp:
        exp_line = f"I am currently working as a {current_exp.title} at {current_exp.company}"
        if current_exp.skills:
            top_skills = ", ".join(current_exp.skills[:5])
            exp_line += f", with hands-on experience in {top_skills}"
        exp_line += "."

    edu_line = ""
    if profile.education:
        edu = profile.education[0]
        edu_line = f" I completed my {edu.degree} in {edu.field_of_study} ({edu.end_date}) from {edu.institution}"
        if edu.gpa:
            edu_line += f" with {edu.gpa}"
        edu_line += "."

    links_lines: list[str] = []
    if p.links:
        if p.links.linkedin:
            links_lines.append(f"LinkedIn: {p.links.linkedin}")
        if p.links.github:
            links_lines.append(f"GitHub: {p.links.github}")
        if p.links.website:
            links_lines.append(f"Portfolio: {p.links.website}")

    job_ref = f" ({job_url})" if job_url else ""
    first_name = recipient_name.strip().split()[0] if recipient_name and recipient_name.strip() else ""
    greeting = f"Hi {first_name}," if first_name else "Hi,"
    subject = f"Referral Request: {role_title} at {company} - {full_name}"
    if company == "your team":
        subject = f"Referral Request: {role_title} - {full_name}"

    intro_line = (
        f"I noticed the {role_title} opening at {company}{job_ref} and saw your work there"
        + (f" ({recipient_role})" if recipient_role else "")
        + ". Would you be open to referring me or sharing my profile with the hiring team?"
        if recipient_name
        else f"I saw the opening shared for {role_title} at {company}{job_ref} and would love to be considered."
    )

    body_parts = [
        greeting,
        "",
        intro_line,
        f"{exp_line}{edu_line}".strip(),
        (
            f"I am based in {p.address.city}, {p.address.country} (notice period: "
            f"{profile.standard_answers.notice_period_days} days) and my updated resume is attached for your review."
        ),
    ]
    if links_lines:
        body_parts.extend(["", *links_lines])
    body_parts.extend(["", "Thank you for your time and consideration!", "", "Best regards,", full_name, p.phone, p.email])

    return ComposedReferralEmail(
        recipient_email=recipient_email,
        company=company,
        role_title=role_title,
        subject=subject[:200],
        body="\n".join(body_parts),
        attachment_path=attachment_path,
    )


def build_mime_message(
    sender_email: str,
    composed: ComposedReferralEmail,
) -> bytes:
    """Build RFC-2822 MIME message with optional PDF resume attachment."""
    msg = MIMEMultipart()
    msg["To"] = composed.recipient_email
    msg["From"] = sender_email
    msg["Subject"] = composed.subject
    msg.attach(MIMEText(composed.body, "plain", "utf-8"))

    if composed.attachment_path:
        pdf_file = Path(composed.attachment_path)
        if pdf_file.exists() and pdf_file.is_file():
            part = MIMEApplication(pdf_file.read_bytes(), _subtype="pdf")
            part.add_header("Content-Disposition", "attachment", filename=pdf_file.name)
            msg.attach(part)

    return msg.as_bytes()


class ReferralEmailService:
    """Handles dedup, daily rate limiting, and Gmail Draft/Send execution for referral outreach."""

    def __init__(
        self,
        gmail_service: Optional[GmailVerificationService] = None,
        log_path: Path = DEFAULT_OUTREACH_LOG_PATH,
        max_daily_emails: int = 15,
    ):
        self.gmail_service = gmail_service or GmailVerificationService()
        self.log_path = log_path
        self.max_daily_emails = max_daily_emails

    def _load_log(self) -> list[dict[str, Any]]:
        if not self.log_path.exists():
            return []
        try:
            data = json.loads(self.log_path.read_text(encoding="utf-8"))
            return data if isinstance(data, list) else []
        except Exception:
            return []

    def _save_log(self, entries: list[dict[str, Any]]) -> None:
        self.log_path.parent.mkdir(parents=True, exist_ok=True)
        self.log_path.write_text(json.dumps(entries, indent=2), encoding="utf-8")

    def _granted_scopes(self) -> set[str]:
        token_file = Path(self.gmail_service.token_path)
        if not token_file.exists():
            return set()
        try:
            data = json.loads(token_file.read_text(encoding="utf-8"))
            return set(str(data.get("scope", "")).split())
        except Exception:
            return set()

    def _already_contacted(self, entries: list[dict[str, Any]], recipient_email: str, role_title: str) -> bool:
        target = recipient_email.strip().lower()
        role_low = role_title.strip().lower()
        return any(
            e.get("recipient_email", "").lower() == target
            and e.get("role_title", "").lower() == role_low
            and e.get("status") in ("SENT", "DRAFTED", "QUEUED_PREVIEW")
            for e in entries
        )

    def _sent_today_count(self, entries: list[dict[str, Any]]) -> int:
        today = datetime.now(timezone.utc).date().isoformat()
        return sum(
            1
            for e in entries
            if e.get("status") in ("SENT", "DRAFTED") and str(e.get("timestamp", "")).startswith(today)
        )

    async def process_outreach(
        self,
        composed: ComposedReferralEmail,
        sender_email: str,
        mode: str = "preview",  # preview | draft | send
    ) -> dict[str, Any]:
        entries = self._load_log()
        if self._already_contacted(entries, composed.recipient_email, composed.role_title):
            return {
                "recipient_email": composed.recipient_email,
                "status": "SKIPPED_DUPLICATE",
                "subject": composed.subject,
            }

        if mode in ("draft", "send") and self._sent_today_count(entries) >= self.max_daily_emails:
            return {
                "recipient_email": composed.recipient_email,
                "status": "SKIPPED_DAILY_CAP",
                "subject": composed.subject,
            }

        now_iso = datetime.now(timezone.utc).isoformat()
        record: dict[str, Any] = {
            "timestamp": now_iso,
            "recipient_email": composed.recipient_email,
            "company": composed.company,
            "role_title": composed.role_title,
            "subject": composed.subject,
            "attachment": composed.attachment_path,
            "status": "QUEUED_PREVIEW",
        }

        if mode == "preview":
            entries.append(record)
            self._save_log(entries)
            return record

        scopes = self._granted_scopes()
        needed_scope = (
            "https://www.googleapis.com/auth/gmail.send"
            if mode == "send"
            else "https://www.googleapis.com/auth/gmail.compose"
        )
        # gmail.send or gmail.compose both allow drafts; sending strictly requires gmail.send
        has_perm = needed_scope in scopes or (
            mode == "draft" and "https://www.googleapis.com/auth/gmail.send" in scopes
        )
        token = await self.gmail_service.get_valid_access_token() if has_perm else None
        if not token or not has_perm:
            record["status"] = "NEEDS_GMAIL_SEND_SCOPE"
            record["hint"] = "Run: .\\.venv\\Scripts\\python.exe scripts\\authorize_gmail.py --with-send"
            entries.append(record)
            self._save_log(entries)
            return record

        raw_bytes = build_mime_message(sender_email, composed)
        raw_b64 = base64.urlsafe_b64encode(raw_bytes).decode("ascii")
        headers = {"Authorization": f"Bearer {token}", "Content-Type": "application/json"}

        try:
            async with httpx.AsyncClient(timeout=20.0) as client:
                if mode == "send":
                    resp = await client.post(
                        "https://gmail.googleapis.com/gmail/v1/users/me/messages/send",
                        headers=headers,
                        json={"raw": raw_b64},
                    )
                    if resp.status_code in (200, 201):
                        payload = resp.json()
                        record["status"] = "SENT"
                        record["gmail_id"] = payload.get("id")
                        record["thread_id"] = payload.get("threadId")
                    else:
                        record["status"] = f"FAILED_HTTP_{resp.status_code}"
                else:
                    resp = await client.post(
                        "https://gmail.googleapis.com/gmail/v1/users/me/drafts",
                        headers=headers,
                        json={"message": {"raw": raw_b64}},
                    )
                    if resp.status_code in (200, 201):
                        payload = resp.json()
                        record["status"] = "DRAFTED"
                        record["gmail_id"] = payload.get("id")
                        msg_obj = payload.get("message") or {}
                        if isinstance(msg_obj, dict) and msg_obj.get("threadId"):
                            record["thread_id"] = msg_obj.get("threadId")
                    else:
                        record["status"] = f"FAILED_HTTP_{resp.status_code}"
        except Exception as exc:
            logger.warning(f"Gmail {mode} error for {composed.recipient_email}: {exc}")
            record["status"] = "FAILED_EXCEPTION"

        entries.append(record)
        self._save_log(entries)
        return record

    async def check_gmail_replies(
        self,
        recipient_emails: list[str],
        since_epoch_sec: Optional[int] = None,
        thread_ids: Optional[list[str]] = None,
        sender_email: Optional[str] = None,
    ) -> set[str]:
        """Return the subset of recipient_emails that have replied in Gmail (via sender search or thread reply inspection)."""
        replied: set[str] = set()
        if not recipient_emails and not thread_ids:
            return replied
        token = await self.gmail_service.get_valid_access_token()
        if not token:
            return replied

        headers = {"Authorization": f"Bearer {token}"}
        log_entries = self._load_log()
        email_to_threads: dict[str, set[str]] = {}
        for entry in log_entries:
            rec_addr = str(entry.get("recipient_email") or "").strip().lower()
            tid = str(entry.get("thread_id") or "").strip()
            if rec_addr and tid:
                email_to_threads.setdefault(rec_addr, set()).add(tid)

        sender_low = (sender_email or "").strip().lower()

        async with httpx.AsyncClient(timeout=15.0) as client:
            # 1. Inspect sent Gmail threads directly so replies from corporate aliases are detected
            target_threads: list[tuple[str, str]] = []
            for addr in {e.strip().lower() for e in recipient_emails if e and "@" in e}:
                for tid in email_to_threads.get(addr, set()):
                    target_threads.append((addr, tid))
            for tid in (thread_ids or []):
                if tid and all(existing_tid != tid for _, existing_tid in target_threads):
                    target_threads.append(("", tid))

            for addr, tid in target_threads:
                try:
                    t_resp = await client.get(
                        f"https://gmail.googleapis.com/gmail/v1/users/me/threads/{tid}",
                        headers=headers,
                        params={"format": "metadata", "metadataHeaders": ["From"]},
                    )
                    if t_resp.status_code == 200:
                        msgs = t_resp.json().get("messages") or []
                        for m in msgs:
                            label_ids = m.get("labelIds") or []
                            if "SENT" in label_ids or "DRAFT" in label_ids:
                                continue
                            hdrs = (m.get("payload") or {}).get("headers") or []
                            from_val = next((h.get("value", "") for h in hdrs if str(h.get("name", "")).lower() == "from"), "").lower()
                            if from_val and (not sender_low or sender_low not in from_val):
                                if addr:
                                    replied.add(addr)
                                matched_em = EMAIL_REGEX.findall(from_val)
                                for em in matched_em:
                                    replied.add(em.lower())
                except Exception as exc:
                    logger.debug(f"Gmail thread check failed for {tid}: {exc}")

            # 2. Fallback sender query per recipient email
            for addr in {e.strip().lower() for e in recipient_emails if e and "@" in e}:
                if addr in replied:
                    continue
                q = f"from:{addr}"
                if since_epoch_sec:
                    q += f" after:{int(since_epoch_sec)}"
                try:
                    resp = await client.get(
                        "https://gmail.googleapis.com/gmail/v1/users/me/messages",
                        headers=headers,
                        params={"q": q, "maxResults": 1},
                    )
                    if resp.status_code == 200 and resp.json().get("messages"):
                        replied.add(addr)
                except Exception as exc:
                    logger.debug(f"Gmail reply check failed for {addr}: {exc}")
        return replied
