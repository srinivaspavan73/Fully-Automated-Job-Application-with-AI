#!/usr/bin/env python
"""
Fetch job links and referral emails posted within the last 24 hours from whitelisted
Telegram channels/groups and FrontlinesMedia (frontlinesmedia.in), unwrap 'Apply Now'
links/buttons to official career pages, use BrowserManager (headless Playwright) for
JS-only pages, reject 3+ yrs / internships, cross-check 0-2 yrs requirements,
and compose/draft/send personalized referral emails.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT_DIR / "src"))

import httpx
from telethon import TelegramClient

from career_agent.browser.manager import BrowserManager
from career_agent.core.config import settings
from career_agent.db.models import CandidateProfile, GeneratedResume
from career_agent.db.session import SessionLocal
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.matching.pre_filter import PreFilterEvaluator
from career_agent.services.referral_email_service import (
    ReferralEmailService,
    compose_referral_email,
    infer_referral_context,
)
from career_agent.services.resume_compiler import ResumeCompiler
from career_agent.services.telegram_job_ingest import (
    TelegramIngestCandidate,
    TelegramIngestSummary,
    canonicalize_job_url,
    extract_message_emails,
    extract_message_urls,
    fetch_recent_frontlines_urls,
    fetch_rendered_page_with_playwright,
    get_active_candidate_id,
    is_ignored_url,
    load_telegram_state,
    persist_and_evaluate_candidate,
    resolve_candidate_links,
    resolve_unverified_with_browser,
    save_telegram_state,
    should_skip_post_before_opening,
)

STATE_PATH = ROOT_DIR / "storage" / "credentials" / "telegram_state.json"


def _get_default_resume_pdf(db, candidate_profile: CandidateProfileSchema) -> str:
    compiler = ResumeCompiler()
    general_pdf = Path(compiler.output_dir) / "candidate_general_resume.pdf"
    if general_pdf.exists():
        return str(general_pdf)
    _, pdf_path = compiler.compile_pdf(candidate_profile, filename="candidate_general_resume.pdf")
    return pdf_path


def _referral_post_matches_india(text: str) -> bool:
    low = (text or "").lower()
    if any(m in low for m in PreFilterEvaluator.INDIA_LOCATION_MARKERS):
        return True
    # Allow posts without explicit country only when they don't specify a non-India country
    non_india = ("united states", "usa", "us only", "uk only", "london", "canada", "germany", "singapore", "dubai")
    return not any(m in low for m in non_india)


def _record_final_candidate(
    item: TelegramIngestCandidate,
    db,
    candidate_id: str,
    summary: TelegramIngestSummary,
    dry_run: bool,
    tag_prefix: str = "",
) -> None:
    if item.verification_status == "REJECTED":
        summary.rejected_after_open += 1
        if dry_run:
            print(f"[REJECT-OPENED{tag_prefix}] {item.company_name} | {item.title} -> {item.rejection_reason}")
        return
    if item.verification_status == "UNVERIFIED_PAGE":
        summary.unverified_pages += 1
        if dry_run:
            print(f"[UNVERIFIED-PAGE{tag_prefix}] {item.company_name} | {item.title} | {item.resolved_url}")
        return

    if dry_run:
        print(
            f"[VERIFIED{tag_prefix}] {item.company_name} | {item.title} | {item.location} | "
            f"Exp={item.exp_summary} | ATS={item.is_ats} | {item.resolved_url}"
        )
        return

    matched = persist_and_evaluate_candidate(db, item, candidate_id)
    summary.jobs_ingested += 1
    if matched:
        summary.india_matches.append(matched)


async def _process_resolved_url(
    raw_url: str,
    text: str,
    channel_name: str,
    msg_id: int,
    http_client: httpx.AsyncClient,
    db,
    candidate_id: str,
    summary: TelegramIngestSummary,
    unverified_queue: list[tuple[TelegramIngestCandidate, str]],
    seen_urls: set[str],
    use_browser_fallback: bool,
    max_exp: int,
    max_age_hours: int,
    now_utc: datetime,
    dry_run: bool,
) -> None:
    norm_raw = canonicalize_job_url(raw_url)
    if norm_raw in seen_urls:
        return
    seen_urls.add(norm_raw)

    resolved_items = await resolve_candidate_links(
        raw_url=raw_url,
        message_text=text,
        channel_name=channel_name,
        message_id=msg_id,
        http_client=http_client,
        max_exp=max_exp,
        max_age_hours=max_age_hours,
        now_utc=now_utc,
    )
    for item in resolved_items:
        norm_resolved = canonicalize_job_url(item.resolved_url)
        if item.verification_status == "UNVERIFIED_PAGE" and use_browser_fallback:
            if norm_resolved not in seen_urls or norm_resolved == norm_raw:
                seen_urls.add(norm_resolved)
                unverified_queue.append((item, text))
            continue
        _record_final_candidate(item, db, candidate_id, summary, dry_run)


async def run_ingest(
    groups: list[str],
    limit: int,
    dry_run: bool,
    reset_cursor: bool,
    max_exp: int,
    max_age_hours: int,
    include_frontlines: bool,
    use_browser_fallback: bool,
    email_mode: str = "preview",
) -> TelegramIngestSummary:
    if not settings.TELEGRAM_API_ID or not settings.TELEGRAM_API_HASH:
        raise RuntimeError(
            "TELEGRAM_API_ID and TELEGRAM_API_HASH are not configured. "
            "Run: .\\.venv\\Scripts\\python.exe scripts\\configure_telegram.py"
        )
    if not groups and not include_frontlines:
        raise RuntimeError("No Telegram groups configured. Pass --group or set TELEGRAM_GROUPS in .env.")

    session_path = Path(settings.TELEGRAM_SESSION_PATH)
    if not session_path.is_absolute():
        session_path = ROOT_DIR / session_path

    state = {} if reset_cursor else load_telegram_state(STATE_PATH)
    summary = TelegramIngestSummary()
    now_utc = datetime.now(timezone.utc)
    cutoff_utc = now_utc - timedelta(hours=max_age_hours)
    unverified_queue: list[tuple[TelegramIngestCandidate, str]] = []
    seen_urls: set[str] = set()
    email_service = ReferralEmailService()

    client = TelegramClient(str(session_path), int(settings.TELEGRAM_API_ID), settings.TELEGRAM_API_HASH)
    await client.connect()
    if not await client.is_user_authorized():
        await client.disconnect()
        raise RuntimeError(
            "Telegram session is not authorized yet. "
            "Run: .\\.venv\\Scripts\\python.exe scripts\\configure_telegram.py"
        )

    db = SessionLocal()
    try:
        candidate_id = get_active_candidate_id(db)
        cand_row = db.query(CandidateProfile).filter(CandidateProfile.id == candidate_id).first()
        candidate_schema = CandidateProfileSchema(**cand_row.profile_json)
        resume_pdf_path = _get_default_resume_pdf(db, candidate_schema)

        async with httpx.AsyncClient(
            timeout=15.0,
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
        ) as http_client:
            for grp in groups:
                try:
                    entity = await client.get_entity(int(grp) if grp.lstrip("-").isdigit() else grp)
                except Exception as exc:
                    summary.skipped.append(f"{grp}: {exc}")
                    continue

                summary.groups_scanned += 1
                state_key = str(getattr(entity, "id", grp))
                min_id = state.get(state_key, 0)
                max_seen = min_id
                channel_title = getattr(entity, "title", None) or getattr(entity, "username", None) or grp

                async for msg in client.iter_messages(entity, limit=limit, min_id=min_id):
                    msg_dt = msg.date if msg.date.tzinfo else msg.date.replace(tzinfo=timezone.utc)
                    if msg_dt < cutoff_utc:
                        summary.skipped_older_than_window += 1
                        break

                    if msg.id > max_seen:
                        max_seen = msg.id
                    text = msg.raw_text or ""
                    urls = [u for u in extract_message_urls(text, msg.entities) if not is_ignored_url(u)]
                    emails = extract_message_emails(text, exclude_emails=[candidate_schema.personal.email])
                    if not urls and not emails:
                        continue

                    summary.messages_scanned += 1
                    pre_skip_reason = should_skip_post_before_opening(text, max_exp=max_exp)
                    if pre_skip_reason:
                        summary.skipped_pre_open += len(urls) + len(emails)
                        if dry_run:
                            first_line = text.splitlines()[0][:70] if text else ""
                            print(f"[PRE-SKIP] {pre_skip_reason} :: {first_line}")
                        continue

                    if emails and _referral_post_matches_india(text):
                        summary.referral_emails_found += len(emails)
                        for rec_email in emails:
                            company_name, role_title = infer_referral_context(text, rec_email)
                            composed = compose_referral_email(
                                profile=candidate_schema,
                                recipient_email=rec_email,
                                company=company_name,
                                role_title=role_title,
                                post_text=text,
                                job_url=urls[0] if urls else None,
                                attachment_path=resume_pdf_path,
                            )
                            if dry_run:
                                print(
                                    f"[REFERRAL-EMAIL DRY-RUN] To={rec_email} | {company_name} :: "
                                    f"{role_title} | Subject={composed.subject}"
                                )
                            else:
                                outreach_res = await email_service.process_outreach(
                                    composed=composed,
                                    sender_email=candidate_schema.personal.email,
                                    mode=email_mode,
                                )
                                summary.referral_outreach_results.append(outreach_res)

                    summary.urls_found += len(urls)
                    for raw_url in urls:
                        await _process_resolved_url(
                            raw_url=raw_url,
                            text=text,
                            channel_name=str(channel_title),
                            msg_id=msg.id,
                            http_client=http_client,
                            db=db,
                            candidate_id=candidate_id,
                            summary=summary,
                            unverified_queue=unverified_queue,
                            seen_urls=seen_urls,
                            use_browser_fallback=use_browser_fallback,
                            max_exp=max_exp,
                            max_age_hours=max_age_hours,
                            now_utc=now_utc,
                            dry_run=dry_run,
                        )

                if not dry_run and max_seen > min_id:
                    state[state_key] = max_seen
                    save_telegram_state(STATE_PATH, state)

            if include_frontlines:
                flm_posts = await fetch_recent_frontlines_urls(http_client)
                for idx, post_url in enumerate(flm_posts, start=1):
                    summary.urls_found += 1
                    await _process_resolved_url(
                        raw_url=post_url,
                        text="",
                        channel_name="FrontlinesMedia Web",
                        msg_id=idx,
                        http_client=http_client,
                        db=db,
                        candidate_id=candidate_id,
                        summary=summary,
                        unverified_queue=unverified_queue,
                        seen_urls=seen_urls,
                        use_browser_fallback=use_browser_fallback,
                        max_exp=max_exp,
                        max_age_hours=max_age_hours,
                        now_utc=now_utc,
                        dry_run=dry_run,
                    )

            if unverified_queue and use_browser_fallback:
                browser_mgr = BrowserManager(headless=True)
                await browser_mgr.start()
                try:
                    async def _render(target_url: str):
                        return await fetch_rendered_page_with_playwright(target_url, browser_mgr)

                    for js_cand, orig_text in unverified_queue:
                        rendered_items = await resolve_unverified_with_browser(
                            candidate=js_cand,
                            message_text=orig_text,
                            http_client=http_client,
                            render_fn=_render,
                            max_exp=max_exp,
                            max_age_hours=max_age_hours,
                            now_utc=now_utc,
                        )
                        for final_item in rendered_items:
                            _record_final_candidate(
                                final_item, db, candidate_id, summary, dry_run, tag_prefix=" JS"
                            )
                finally:
                    await browser_mgr.stop()

        if not dry_run:
            save_telegram_state(STATE_PATH, state)
    finally:
        db.close()
        await client.disconnect()

    return summary


def main() -> None:
    parser = argparse.ArgumentParser(description="Ingest & verify last-24h 0-2 yr India job links and referral emails")
    parser.add_argument("--group", action="append", help="Telegram @username, ID, or group name (repeatable)")
    parser.add_argument("--limit", type=int, default=25, help="Max recent messages per group")
    parser.add_argument("--max-exp", type=int, default=2, help="Max allowed minimum years experience (default: 2)")
    parser.add_argument("--hours", type=int, default=24, help="Only check Telegram/aggregator posts from last N hours (default: 24)")
    parser.add_argument(
        "--email-mode",
        choices=["preview", "draft", "send"],
        default="preview",
        help="How to handle Telegram referral emails: preview (log), draft (Gmail Draft), send (Gmail Send)",
    )
    parser.add_argument("--no-frontlines", action="store_true", help="Skip scanning frontlinesmedia.in directly")
    parser.add_argument("--no-browser", action="store_true", help="Disable Playwright JS fallback for UNVERIFIED_PAGE links")
    parser.add_argument("--dry-run", action="store_true", help="Cross-check links without saving to DB or sending emails")
    parser.add_argument("--reset-cursor", action="store_true", help="Ignore saved last_message_id cursor")
    args = parser.parse_args()

    groups = args.group or [g.strip() for g in (settings.TELEGRAM_GROUPS or "").split(",") if g.strip()]
    summary = asyncio.run(
        run_ingest(
            groups=groups,
            limit=args.limit,
            dry_run=args.dry_run,
            reset_cursor=args.reset_cursor,
            max_exp=args.max_exp,
            max_age_hours=args.hours,
            include_frontlines=not args.no_frontlines,
            use_browser_fallback=not args.no_browser,
            email_mode=args.email_mode,
        )
    )

    print(f"\n=== Telegram & FLM Verification Summary (Last {args.hours}h) ===")
    print(f"Groups scanned:            {summary.groups_scanned}")
    print(f"Messages within {args.hours}h window: {summary.messages_scanned}")
    print(f"Stopped at >{args.hours}h cutoff:   {summary.skipped_older_than_window}")
    print(f"Skipped before opening:    {summary.skipped_pre_open}")
    print(f"Unique URLs opened:        {summary.urls_found}")
    print(f"Rejected after opening:    {summary.rejected_after_open}")
    print(f"Remaining unverified JS:   {summary.unverified_pages}")
    print(f"Referral emails detected:  {summary.referral_emails_found}")
    for out in summary.referral_outreach_results:
        print(f"  - [REFERRAL {out.get('status')}] {out.get('recipient_email')} :: {out.get('subject')}")
    print(f"Verified jobs ingested:    {summary.jobs_ingested}")
    print(f"Verified India matches:    {len(summary.india_matches)}")
    for m in sorted(summary.india_matches, key=lambda x: x["score"], reverse=True):
        print(
            f"  - [{m['score']:.2f}] {m['company']} :: {m['title']} ({m['location']}) "
            f"[{m['exp_summary']}] -> {m['apply_url']}"
        )
    if summary.skipped:
        print("Skipped groups:", summary.skipped)


if __name__ == "__main__":
    main()
