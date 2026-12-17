import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from career_agent.services.linkedin_referral_service import (
    CompanyCatalogResolver,
    CompanyConnectionGroup,
    export_referral_tracker_xlsx,
    is_past_wait_window,
    load_eligible_connections_by_company,
    normalize_company_name,
    verify_job_still_open,
)
from career_agent.services.xlsx_io import read_xlsx_sheets, write_xlsx_atomic


def test_load_connections_filters_exp_skips_cognizant_and_merges(tmp_path: Path):
    src = tmp_path / "conn.xlsx"
    write_xlsx_atomic(
        src,
        [
            {
                "name": "Connections",
                "headers": [
                    "Profile URL",
                    "Full Name",
                    "Headline",
                    "Current Company",
                    "Current Designation",
                    "Current Company Tenure (Years)",
                    "Previous Companies & Roles",
                    "Total Experience (Years)",
                    "Location",
                    "Email",
                    "Phone",
                    "Top Skills / Tech Stack",
                    "Role Category",
                    "Scrape Status",
                    "Last Scraped Date",
                    "Match Score",
                    "Matched Target Role",
                    "Outreach Status",
                ],
                "widths": [20] * 18,
                "rows": [
                    ["https://li/1", "Alice Rao", "SWE", "Infosys", "Senior Engineer", "2", "", "4.5", "Hyderabad", "alice@infosys.com", "999", "", "Tech", "Completed", "", "", "", ""],
                    ["https://li/2", "Bob Verma", "SSE", "Infosys, India", "Tech Lead", "3", "", "5.0", "Bengaluru", "", "888", "", "Tech", "Completed", "", "", "", ""],
                    ["https://li/3", "Junior Dev", "SE", "Infosys", "Associate", "1", "", "1.0", "Hyderabad", "jr@infosys.com", "", "", "Tech", "Completed", "", "", "", ""],
                    ["https://li/4", "Cog Peer", "AI Dev", "Cognizant", "AI Developer", "3", "", "4.0", "Hyderabad", "cog@cognizant.com", "", "", "Tech", "Completed", "", "", "", ""],
                    ["https://li/5", "Bad Row", "", "2 yrs 3 mos", "", "", "", "3.0", "", "", "", "", "", "Completed", "", "", "", ""],
                ],
            }
        ],
    )

    groups = load_eligible_connections_by_company(src, min_exp_years=2.0)
    assert list(groups.keys()) == ["infosys"]
    grp = groups["infosys"]
    assert len(grp.connections) == 2
    assert [c.email for c in grp.email_contacts] == ["alice@infosys.com"]


def test_catalog_resolver_uses_3092_csv_and_live_csv(tmp_path: Path):
    hyd = tmp_path / "hyd.csv"
    hyd.write_text(
        "ID,Company Name,Domain,Locality,Tech Park,Sector Category,Sub Sectors,Website,Pincode,Latitude,Longitude,Source\n"
        "1,Acme Test Systems,acmetest.example,,,,,,500081,,,Test\n",
        encoding="utf-8",
    )
    live = tmp_path / "live.csv"
    live.write_text(
        "Company Name,Company ID,Careers URL,Domain,Discovery Status,Jobs Discovered,Jobs Persisted,Source/ATS Detected,Final Discovery URL,Error / Reason\n"
        "Beta Live Corp,1,https://careers.betalive.example,betalive.example,OK,10,2,Workday,https://careers.betalive.example,\n",
        encoding="utf-8",
    )

    src = tmp_path / "conn.xlsx"
    write_xlsx_atomic(
        src,
        [
            {
                "name": "Connections",
                "headers": ["Profile URL", "Full Name", "Current Company", "Current Designation", "Total Experience (Years)", "Email", "Phone", "Location", "Outreach Status"],
                "widths": [20] * 9,
                "rows": [
                    ["https://li/a", "Ref 1", "Acme Test Systems", "Engineer", "3.0", "a@acmetest.example", "", "Chennai", ""],
                    ["https://li/b", "Ref 2", "Beta Live Corp", "Staff SWE", "6.0", "b@betalive.example", "", "Hyderabad", ""],
                ],
            }
        ],
    )

    groups = load_eligible_connections_by_company(src, min_exp_years=2.0)
    resolver = CompanyCatalogResolver(db=None, hyd_csv_path=hyd, live_csv_path=live)
    for g in groups.values():
        resolver.resolve(g)

    assert groups[normalize_company_name("Acme Test Systems")].website_url == "https://acmetest.example"
    assert groups[normalize_company_name("Beta Live Corp")].career_url == "https://careers.betalive.example"


@pytest.mark.asyncio
async def test_wait_window_and_verify_job_still_open():
    now = datetime(2026, 12, 14, 12, 0, tzinfo=timezone.utc)
    assert is_past_wait_window((now - timedelta(hours=49)).isoformat(), wait_hours=48, now_utc=now) is True
    assert is_past_wait_window((now - timedelta(hours=12)).isoformat(), wait_hours=48, now_utc=now) is False

    def handler(req: httpx.Request) -> httpx.Response:
        if "closed" in str(req.url):
            return httpx.Response(200, text="<html>Sorry, this job is no longer accepting applications.</html>")
        if "gone" in str(req.url):
            return httpx.Response(404, text="Not found")
        return httpx.Response(200, text="<html>Apply for Software Engineer in Hyderabad</html>")

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        ok, reason_ok = await verify_job_still_open("https://jobs.example/open", client)
        assert ok is True and reason_ok == "Open"
        closed, _ = await verify_job_still_open("https://jobs.example/closed", client)
        assert closed is False
        gone, _ = await verify_job_still_open("https://jobs.example/gone", client)
        assert gone is False


def test_export_referral_tracker_preserves_linkedin_agent_columns(tmp_path: Path):
    src = tmp_path / "conn.xlsx"
    write_xlsx_atomic(
        src,
        [
            {
                "name": "Connections",
                "headers": ["Profile URL", "Full Name", "Current Company", "Current Designation", "Total Experience (Years)", "Email", "Phone", "Location", "Outreach Status"],
                "widths": [20] * 9,
                "rows": [
                    ["https://li/1", "Alice", "Infosys", "SE", "3.0", "alice@infosys.com", "999", "Hyderabad", ""],
                    ["https://li/2", "Bob", "Infosys", "SSE", "4.0", "bob@infosys.com", "888", "Bengaluru", ""],
                ],
            }
        ],
    )
    groups = load_eligible_connections_by_company(src, min_exp_years=2.0)
    tracker = tmp_path / "referral_tracker.xlsx"
    campaigns = {
        "infosys::https://infosys.example/job/1": {
            "company_key": "infosys",
            "company_name": "Infosys",
            "job_title": "AI Developer",
            "job_url": "https://infosys.example/job/1",
            "emailed_to": ["alice@infosys.com", "bob@infosys.com"],
            "email_sent_at": "2026-12-12T00:00:00+00:00",
            "eligible_after": "2026-12-14T00:00:00+00:00",
            "gmail_reply": "No",
            "job_still_open": "Open",
            "direct_apply_status": "Waiting 48h Referral Window",
        }
    }

    export_referral_tracker_xlsx(tracker, groups, campaigns)
    # Simulate the external LinkedIn agent writing LinkedIn DM columns
    data = read_xlsx_sheets(tracker)
    assert data["Referrals_By_Company"][0]["Referral Email Sent To"] == "alice@infosys.com, bob@infosys.com"
    assert len(data["Eligible_Contacts_Flat"]) == 2


def test_ensure_company_in_db_no_shared_ats_domain_collision(tmp_path):
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    from career_agent.db.models import Base

    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    resolver = CompanyCatalogResolver(hyd_csv_path=tmp_path / "none1.csv", live_csv_path=tmp_path / "none2.csv", db=db)
    grp_a = CompanyConnectionGroup(
        company_key="alpha ai",
        display_name="Alpha AI",
        career_url="https://jobs.lever.co/alpha-ai",
        website_url="",
    )
    grp_b = CompanyConnectionGroup(
        company_key="beta data",
        display_name="Beta Data",
        career_url="https://jobs.lever.co/beta-data",
        website_url="",
    )
    co_a = resolver.ensure_company_in_db(db, grp_a)
    co_b = resolver.ensure_company_in_db(db, grp_b)
    assert co_a is not None and co_b is not None
    assert co_a.id != co_b.id
    assert co_a.domain != co_b.domain

    # scan_statuses replaces misleading "(Pending portal scan)" on scanned 0-match & unresolved companies
    tracker2 = tmp_path / "tracker_status.xlsx"
    groups_st = {
        "santander": CompanyConnectionGroup(company_key="santander", display_name="Santander", career_url="https://santander.example/jobs"),
        "zinq": CompanyConnectionGroup(company_key="zinq", display_name="ZINQ", career_url=""),
    }
    statuses = {
        "santander": ("Scanned (44 open, 0 India 0-2 yr matches)", "Scanned WORKDAY (0 Matches)"),
        "zinq": ("(No Career URL)", "Unresolved (Needs Career URL)"),
    }
    export_referral_tracker_xlsx(tracker2, groups_st, {}, scan_statuses=statuses)
    rows = read_xlsx_sheets(tracker2)["Referrals_By_Company"]
    by_name = {r["Company"]: r for r in rows}
    assert by_name["Santander"]["Matched Job Title"] == "Scanned (44 open, 0 India 0-2 yr matches)"
    assert by_name["ZINQ"]["Matched Job Title"] == "(No Career URL)"
    db.close()
