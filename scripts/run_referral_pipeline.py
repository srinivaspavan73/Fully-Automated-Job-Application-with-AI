#!/usr/bin/env python
"""
LinkedIn Connections -> Targeted Channel 1 Portal Scan -> Personalized Referral Emails ->
2-Day Reply Check & Direct Apply Fallback -> Shared Company-Merged Excel Tracker (referral_tracker.xlsx).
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

from career_agent.db.models import Application, CandidateProfile, GeneratedResume, JobPosting, PortalCapability
from career_agent.db.session import SessionLocal
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.application_automation import ApplicationAutomationService
from career_agent.services.job_discovery import JobDiscoveryService
from career_agent.services.linkedin_referral_service import (
    DEFAULT_CAMPAIGNS_PATH,
    DEFAULT_CONNECTIONS_XLSX,
    DEFAULT_REFERRAL_XLSX,
    CompanyCatalogResolver,
    export_referral_tracker_xlsx,
    is_past_wait_window,
    load_campaigns,
    load_eligible_connections_by_company,
    save_campaigns,
    verify_job_still_open,
)
from career_agent.services.matching.matching_engine import MatchingEngine
from career_agent.services.referral_email_service import ReferralEmailService, compose_referral_email
from career_agent.services.resume_compiler import ResumeCompiler
from career_agent.services.resume_generator import ResumeGeneratorService
from career_agent.services.telegram_job_ingest import (
    canonicalize_job_url,
    default_india_entry_preferences,
    get_active_candidate_id,
)
from career_agent.services.xlsx_io import read_xlsx_sheets


def _get_resume_pdf(db, profile: CandidateProfileSchema) -> str:
    latest = (
        db.query(GeneratedResume)
        .filter(GeneratedResume.provenance_verified == True)  # noqa: E712
        .order_by(GeneratedResume.created_at.desc())
        .first()
    )
    if latest and latest.pdf_blob_path and Path(latest.pdf_blob_path).exists():
        return latest.pdf_blob_path
    _, pdf_path = ResumeCompiler().compile_pdf(profile, filename="candidate_general_resume.pdf")
    return pdf_path


async def run_pipeline(
    connections_xlsx: Path,
    tracker_xlsx: Path,
    scan_portals: bool,
    send_referrals: bool,
    check_due: bool,
    auto_apply: bool,
    email_mode: str,
    wait_hours: int,
    max_companies: int,
) -> None:
    groups = load_eligible_connections_by_company(connections_xlsx, min_exp_years=2.0)
    campaigns = load_campaigns(DEFAULT_CAMPAIGNS_PATH)
    email_svc = ReferralEmailService()

    db = SessionLocal()
    try:
        candidate_id = get_active_candidate_id(db)
        cand_row = db.query(CandidateProfile).filter(CandidateProfile.id == candidate_id).first()
        profile = CandidateProfileSchema(**cand_row.profile_json)
        resume_pdf = _get_resume_pdf(db, profile)

        resolver = CompanyCatalogResolver(db=db)
        for grp in groups.values():
            resolver.resolve(grp)

        prefs = default_india_entry_preferences()
        matched_jobs_by_company: dict[str, list[JobPosting]] = {}

        # 1. Scan resolved LinkedIn companies via Channel 1 (JobDiscoveryService + MatchingEngine)
        if scan_portals:
            targets = [g for g in groups.values() if g.career_url or g.website_url][:max_companies]
            print(f"Scanning {len(targets)} resolved LinkedIn connection companies via Channel 1...", flush=True)
            for grp in targets:
                comp = resolver.ensure_company_in_db(db, grp)
                if not comp:
                    continue
                print(f"  -> Scanning {grp.display_name} ({comp.career_page_url})...", flush=True)
                try:
                    await JobDiscoveryService.scan_company_portal(db, comp.id)
                except Exception as exc:
                    db.rollback()
                    print(f"  [SCAN ERROR] {grp.display_name}: {exc}", flush=True)
                    continue

                jobs = db.query(JobPosting).filter(JobPosting.company_id == comp.id, JobPosting.status == "OPEN").all()
                for job in jobs:
                    canon_url = canonicalize_job_url(job.apply_url or job.job_url)
                    camp_key = f"{grp.company_key}::{canon_url}"
                    res = MatchingEngine.evaluate_and_persist(db, job.id, candidate_id, prefs)
                    if res.hard_filter_pass and res.match_score >= prefs.review_threshold:
                        matched_jobs_by_company.setdefault(grp.company_key, []).append(job)
                        if camp_key not in campaigns:
                            campaigns[camp_key] = {
                                "company_key": grp.company_key,
                                "company_name": grp.display_name,
                                "job_id": job.id,
                                "job_title": job.title,
                                "job_url": canon_url,
                                "emailed_to": [],
                                "email_sent_at": "",
                                "eligible_after": "",
                                "gmail_reply": "No",
                                "job_still_open": "Open",
                                "direct_apply_status": f"Discovered (Match {res.match_score:.2f}) - Ready for Referral",
                            }
                        print(
                            f"     [MATCH {res.match_score:.2f}] {grp.display_name} :: {job.title} ({job.location or 'India'}) -> {canon_url}",
                            flush=True,
                        )
                    elif camp_key in campaigns and not campaigns[camp_key].get("email_sent_at"):
                        # Prune stale un-emailed campaigns that fail updated filters/scores
                        del campaigns[camp_key]

        # 2. Send personalized referral emails to ALL eligible email contacts at matched companies
        if send_referrals:
            now_utc = datetime.now(timezone.utc)
            eligible_after = (now_utc + timedelta(hours=wait_hours)).isoformat()
            for comp_key, jobs in matched_jobs_by_company.items():
                grp = groups[comp_key]
                for job in jobs:
                    canon_url = canonicalize_job_url(job.apply_url or job.job_url)
                    camp_key = f"{comp_key}::{canon_url}"
                    if camp_key in campaigns and campaigns[camp_key].get("email_sent_at"):
                        continue

                    emailed_addrs: list[str] = []
                    thread_ids: list[str] = []
                    for contact in grp.email_contacts:
                        composed = compose_referral_email(
                            profile=profile,
                            recipient_email=contact.email,
                            company=grp.display_name,
                            role_title=job.title,
                            job_url=canon_url,
                            attachment_path=resume_pdf,
                            recipient_name=contact.full_name,
                            recipient_role=contact.role,
                        )
                        out = await email_svc.process_outreach(
                            composed=composed,
                            sender_email=profile.personal.email,
                            mode=email_mode,
                        )
                        if out.get("status") in ("SENT", "DRAFTED", "QUEUED_PREVIEW"):
                            emailed_addrs.append(contact.email)
                            if out.get("thread_id"):
                                thread_ids.append(out["thread_id"])

                    campaigns[camp_key] = {
                        "company_key": comp_key,
                        "company_name": grp.display_name,
                        "job_id": job.id,
                        "job_title": job.title,
                        "job_url": canon_url,
                        "emailed_to": emailed_addrs,
                        "thread_ids": thread_ids,
                        "email_sent_at": now_utc.isoformat() if emailed_addrs else "",
                        "eligible_after": eligible_after if emailed_addrs else "",
                        "gmail_reply": "No",
                        "job_still_open": "Open",
                        "direct_apply_status": (
                            f"Waiting {wait_hours}h Referral Window" if emailed_addrs else "No Referrer Email (DM / Direct)"
                        ),
                    }

        # 3. 2-Day Reply Check + Open-Posting Verification + Direct Apply Fallback
        if check_due and campaigns:
            all_emailed = [e for c in campaigns.values() for e in (c.get("emailed_to") or [])]
            all_threads = [t for c in campaigns.values() for t in (c.get("thread_ids") or [])]
            replied_addrs = await email_svc.check_gmail_replies(
                all_emailed,
                thread_ids=all_threads,
                sender_email=profile.personal.email,
            )

            li_sheet_replies: dict[str, str] = {}
            if tracker_xlsx.exists():
                for row in read_xlsx_sheets(tracker_xlsx).get("Referrals_By_Company", []):
                    k = f"{row.get('Company', '').strip().lower()}::{(row.get('Job URL') or '').strip()}"
                    li_sheet_replies[k] = (row.get("LinkedIn Reply?") or "").strip().lower()

            async with httpx.AsyncClient(
                timeout=15.0,
                headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"},
            ) as http_client:
                for camp_key, camp in campaigns.items():
                    emailed = camp.get("emailed_to") or []
                    if any(addr.lower() in replied_addrs for addr in emailed):
                        camp["gmail_reply"] = "Yes"
                        camp["direct_apply_status"] = "Skipped - Gmail Referral Reply Received"
                        continue

                    comp_key = camp.get("company_key", "")
                    row_lookup = f"{camp.get('company_name', '').strip().lower()}::{camp.get('job_url', '').strip()}"
                    if li_sheet_replies.get(row_lookup) == "yes" or (
                        comp_key in groups and any(c.linkedin_replied for c in groups[comp_key].connections)
                    ):
                        camp["direct_apply_status"] = "Skipped - LinkedIn Referral Reply Received"
                        continue

                    if not is_past_wait_window(camp.get("email_sent_at"), wait_hours=wait_hours):
                        continue

                    is_open, reason = await verify_job_still_open(camp.get("job_url", ""), http_client)
                    camp["job_still_open"] = reason
                    if not is_open:
                        camp["direct_apply_status"] = f"Closed/Expired ({reason})"
                        continue

                    camp["direct_apply_status"] = "READY_FOR_DIRECT_APPLY (48h Elapsed, Still Open)"
                    if auto_apply and camp.get("job_id"):
                        app = db.query(Application).filter(
                            Application.job_id == camp["job_id"],
                            Application.candidate_id == candidate_id,
                        ).first()
                        if app and app.status not in ("SUBMITTED", "WAITING_FOR_HUMAN"):
                            try:
                                ResumeGeneratorService.generate_for_application(db, app.id)
                                auto_svc = ApplicationAutomationService()
                                res = await auto_svc.fill_and_submit(db, app.id, auto_submit=True)
                                st = res.get("status")
                                if st == "WAITING_FOR_HUMAN":
                                    camp["direct_apply_status"] = "Paused - Waiting for Human (Login / Verification)"
                                else:
                                    camp["direct_apply_status"] = f"Direct Apply Result: {st}"
                            except Exception as exc:
                                camp["direct_apply_status"] = f"Direct Apply Error: {exc}"

        scan_statuses: dict[str, tuple[str, str]] = {}
        for comp_key, grp in groups.items():
            if not (grp.career_url or grp.website_url):
                scan_statuses[comp_key] = ("(No Career URL)", "Unresolved (Needs Career URL)")
                continue
            comp = resolver.ensure_company_in_db(db, grp) if (scan_portals or resolver.catalog.get(comp_key)) else None
            if not comp:
                # Look up existing Company without committing new rows if just exporting
                from career_agent.services.linkedin_referral_service import normalize_company_name
                all_cos = resolver._load_db_companies(db) if hasattr(resolver, "_load_db_companies") else []
                scan_statuses[comp_key] = ("(Pending portal scan)", "Pending Company Portal Scan")
                continue
            cap = db.query(PortalCapability).filter(PortalCapability.company_id == comp.id).first()
            open_cnt = db.query(JobPosting).filter(JobPosting.company_id == comp.id, JobPosting.status == "OPEN").count()
            if cap and cap.last_scan_at is not None:
                if open_cnt > 0:
                    scan_statuses[comp_key] = (
                        f"Scanned ({open_cnt} open, 0 India 0-2 yr matches)",
                        f"Scanned {cap.ats_platform} (0 Matches)",
                    )
                else:
                    scan_statuses[comp_key] = (
                        "Scanned (0 open jobs listed)",
                        f"Scanned {cap.ats_platform} (0 Openings Found)",
                    )
            else:
                scan_statuses[comp_key] = ("(Pending portal scan)", "Pending Company Portal Scan")

        save_campaigns(campaigns, DEFAULT_CAMPAIGNS_PATH)
        try:
            out_xlsx = export_referral_tracker_xlsx(tracker_xlsx, groups, campaigns, scan_statuses=scan_statuses)
        except PermissionError:
            fallback_xlsx = tracker_xlsx.with_name(f"{tracker_xlsx.stem}_updated{tracker_xlsx.suffix}")
            out_xlsx = export_referral_tracker_xlsx(fallback_xlsx, groups, campaigns, scan_statuses=scan_statuses)
            print(f"[EXCEL LOCKED] '{tracker_xlsx.name}' is open in Excel; wrote update to {out_xlsx}", flush=True)

        resolved_cnt = sum(1 for g in groups.values() if g.career_url or g.website_url)
        print("\n=== LinkedIn Connections Referral Summary ===")
        print(f"Eligible 2+ yr contacts (excl. Cognizant): {sum(len(g.connections) for g in groups.values())}")
        print(f"Eligible contacts with email:              {sum(len(g.email_contacts) for g in groups.values())}")
        print(f"Unique target companies:                   {len(groups)}")
        print(f"Resolved in catalog/DB/3,092 CSV:          {resolved_cnt}")
        print(f"Shared Excel tracker written:              {out_xlsx}")
    finally:
        db.close()


def main() -> None:
    parser = argparse.ArgumentParser(description="Connections referral pipeline + shared company-merged Excel tracker")
    parser.add_argument("--connections-xlsx", type=Path, default=DEFAULT_CONNECTIONS_XLSX)
    parser.add_argument("--tracker-xlsx", type=Path, default=ROOT_DIR / DEFAULT_REFERRAL_XLSX)
    parser.add_argument("--scan-portals", action="store_true", help="Scan resolved referrer companies via Channel 1")
    parser.add_argument("--send-referrals", action="store_true", help="Compose/draft/send referral emails for matches")
    parser.add_argument("--check-due", action="store_true", help="Check 48h replies & re-verify open postings")
    parser.add_argument("--auto-apply", action="store_true", help="Automatically trigger Channel 1 direct apply when 48h elapsed & still open")
    parser.add_argument("--email-mode", choices=["preview", "draft", "send"], default="preview")
    parser.add_argument("--wait-hours", type=int, default=48)
    parser.add_argument("--max-companies", type=int, default=45)
    args = parser.parse_args()

    asyncio.run(
        run_pipeline(
            connections_xlsx=args.connections_xlsx,
            tracker_xlsx=args.tracker_xlsx,
            scan_portals=args.scan_portals,
            send_referrals=args.send_referrals,
            check_due=args.check_due,
            auto_apply=args.auto_apply,
            email_mode=args.email_mode,
            wait_hours=args.wait_hours,
            max_companies=args.max_companies,
        )
    )


if __name__ == "__main__":
    main()
