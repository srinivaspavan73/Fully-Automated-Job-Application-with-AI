import types
from datetime import datetime, timezone
from pathlib import Path

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from career_agent.db.base import Base
from career_agent.db.models import CandidateProfile
from career_agent.services.telegram_job_ingest import (
    TelegramIngestCandidate,
    canonicalize_job_url,
    default_india_entry_preferences,
    extract_message_urls,
    extract_published_datetime,
    infer_job_metadata,
    is_ats_url,
    is_ignored_url,
    load_telegram_state,
    persist_and_evaluate_candidate,
    resolve_candidate_links,
    resolve_unverified_with_browser,
    save_telegram_state,
    should_skip_post_before_opening,
)


def test_pre_screen_skips_3_plus_and_intern_before_opening():
    assert should_skip_post_before_opening("Hiring DevOps Engineer, 4-5 years experience, Mumbai") is not None
    assert should_skip_post_before_opening("Minimum 3+ yrs Python experience required") is not None
    assert should_skip_post_before_opening("Summer Internship 2027 - Apply Now") is not None
    assert should_skip_post_before_opening("FirstSource Walk-In AR Caller Interview") is not None
    # Claims like 'Fresher / 0-2 yrs' must NOT be skipped pre-open; must cross-check link!
    assert should_skip_post_before_opening("Fresher / 0-2 years Software Engineer Hiring in Bengaluru!") is None
    assert should_skip_post_before_opening("1-2 yrs AI Developer in Hyderabad") is None


def test_extract_message_urls_and_filter():
    text = (
        "Hiring Software Engineer in Bengaluru! Apply here and join https://t.me/somegroup "
        "or direct link https://boards.greenhouse.io/acme/jobs/12345)."
    )
    ent = types.SimpleNamespace(url="https://bit.ly/acme-swe")
    urls = extract_message_urls(text, [ent])
    assert "https://bit.ly/acme-swe" in urls
    assert "https://boards.greenhouse.io/acme/jobs/12345" in urls
    assert is_ignored_url("https://t.me/somegroup") is True
    assert is_ignored_url("https://zoom.us/webinar/1") is True
    assert is_ats_url("https://boards.greenhouse.io/acme/jobs/12345") is True


def test_infer_job_metadata_and_state(tmp_path: Path):
    msg = "Company: Stripe\nRole: Software Engineer\nLocation: Bengaluru, India\nApply now!"
    title, company, location = infer_job_metadata(msg, "https://stripe.com/jobs/1")
    assert title == "Software Engineer"
    assert company == "Stripe"
    assert "Bengaluru" in location

    state_file = tmp_path / "tg_state.json"
    save_telegram_state(state_file, {"12345": 99})
    assert load_telegram_state(state_file) == {"12345": 99}


@pytest.mark.asyncio
async def test_resolve_candidate_links_cross_checks_opened_page():
    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "fake-fresher.example" in url:
            html = (
                "<html><head><title>Software Engineer - Bengaluru</title></head>"
                "<body><h1>Software Engineer</h1>"
                "<p>We are building distributed financial APIs in Python and FastAPI for India. "
                "Candidates must have 4+ years experience building production backend services and "
                "leading microservices migrations.</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "real-entry.example" in url:
            html = (
                "<html><head><title>AI Developer - Hyderabad</title></head>"
                "<body><h1>AI Developer</h1>"
                "<p>Work on Python, LLM agent orchestration, RAG pipelines, and REST APIs in Hyderabad, India. "
                "Requirements: 0-2 years of experience building software or AI applications, SQL and Python skills.</p>"
                "</body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "intern-page.example" in url:
            html = (
                "<html><head><title>Software Engineer Intern - Bengaluru</title></head>"
                "<body><p>6-month engineering internship for graduating students in Python and SQL.</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "empty-js.example" in url:
            return httpx.Response(200, text="<html><head><title>Careers</title></head><body><div id='root'></div></body></html>", headers={"content-type": "text/html"})
        return httpx.Response(404, text="Not Found")

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        # Telegram claimed 'Fresher / 0-1 yrs', but opened page requires 4+ years -> REJECTED!
        fake = await resolve_candidate_links(
            "https://fake-fresher.example/job",
            "Fresher / 0-1 yrs Software Engineer in Bengaluru!",
            "TechJobs",
            1,
            client,
            max_exp=2,
        )
        assert len(fake) == 1
        assert fake[0].verification_status == "REJECTED"
        assert "4+" in (fake[0].rejection_reason or "")

        # Opened page confirms 0-2 years in Hyderabad -> VERIFIED!
        real = await resolve_candidate_links(
            "https://real-entry.example/job",
            "0-2 years AI Developer in Hyderabad",
            "TechJobs",
            2,
            client,
            max_exp=2,
        )
        assert len(real) == 1
        assert real[0].verification_status == "VERIFIED"
        assert real[0].exp_summary == "0-2 yrs"

        # Internship on opened page -> REJECTED!
        intern = await resolve_candidate_links(
            "https://intern-page.example/job",
            "Software hiring Bengaluru",
            "TechJobs",
            3,
            client,
            max_exp=2,
        )
        assert len(intern) == 1
        assert intern[0].verification_status == "REJECTED"

        # JS shell with no readable JD -> UNVERIFIED_PAGE (never guessed as 0-2 yrs!)
        empty = await resolve_candidate_links(
            "https://empty-js.example/job",
            "0-1 yrs fresher role Hyderabad",
            "TechJobs",
            4,
            client,
            max_exp=2,
        )
        assert len(empty) == 1
        assert empty[0].verification_status == "UNVERIFIED_PAGE"


@pytest.mark.asyncio
async def test_frontlines_apply_now_unwrap_and_24h_cutoff():
    now_utc = datetime(2026, 12, 13, 20, 0, 0, tzinfo=timezone.utc)

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        if "frontlinesmedia.in/fresh-post" in url:
            html = (
                "<html><head>"
                "<meta property='article:published_time' content='2026-12-13T12:00:00+00:00'/>"
                "<title>EY & Acme Hiring - FLM</title></head><body>"
                "<a href='https://careers.ey.com/job/hyderabad-analyst'>Apply Now</a>"
                "<a href='https://careers.acme.example/job/senior-lead'>Apply Now</a>"
                "<a href='https://www.instagram.com/flm'>Instagram</a>"
                "</body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "frontlinesmedia.in/stale-post" in url:
            html = (
                "<html><head>"
                "<meta property='article:published_time' content='2026-12-12T09:00:00+00:00'/>"
                "<title>Old Post - FLM</title></head>"
                "<body><a href='https://careers.ey.com/job/old'>Apply Now</a></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "careers.ey.com" in url:
            html = (
                "<html><head><title>Technology Analyst - Hyderabad, India</title>"
                "<meta property='article:published_time' content='2026-12-01T12:00:00+00:00'/></head>"
                "<body><p>Technology Analyst in Hyderabad, India working with Python, SQL, and cloud APIs. "
                "Requires 0-2 years experience in software engineering and data workflows.</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        if "careers.acme.example" in url:
            html = (
                "<html><head><title>Principal Architect - Bengaluru, India</title></head>"
                "<body><p>Requires 8+ years experience leading architecture across India teams.</p></body></html>"
            )
            return httpx.Response(200, text=html, headers={"content-type": "text/html"})
        return httpx.Response(404)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as client:
        fresh = await resolve_candidate_links(
            "https://frontlinesmedia.in/fresh-post",
            "",
            "FrontlinesMedia Web",
            1,
            client,
            max_exp=2,
            max_age_hours=24,
            now_utc=now_utc,
        )
        assert len(fresh) == 2
        statuses = {c.company_name: c.verification_status for c in fresh}
        assert statuses["Ey"] == "VERIFIED"
        assert statuses["Acme"] == "REJECTED"

        stale = await resolve_candidate_links(
            "https://frontlinesmedia.in/stale-post",
            "",
            "FrontlinesMedia Web",
            2,
            client,
            max_exp=2,
            max_age_hours=24,
            now_utc=now_utc,
        )
        assert len(stale) == 1
        assert stale[0].verification_status == "REJECTED"
        assert "24h" in (stale[0].rejection_reason or "")
        assert extract_published_datetime("<meta property='article:published_time' content='2026-12-13T12:00:00+00:00'/>") is not None


@pytest.mark.asyncio
async def test_resolve_unverified_with_browser_fallback():
    async def mock_render(url: str):
        if "micro1-ok" in url:
            html = "<html><head><title>Backend Engineer - India</title></head><body></body></html>"
            text = (
                "Backend Engineer - Hyderabad, India\n"
                "Requirements: 0-2 years of experience building Python and FastAPI APIs, "
                "cloud deployments, and distributed databases."
            )
            return url, html, text
        if "micro1-senior" in url:
            html = "<html><head><title>Backend Engineer - India</title></head><body></body></html>"
            text = (
                "Backend Engineer - Bengaluru, India\n"
                "Requirements: Minimum 5 years of production experience designing distributed backends."
            )
            return url, html, text
        return url, "", ""

    async with httpx.AsyncClient(transport=httpx.MockTransport(lambda req: httpx.Response(200))) as client:
        c_ok = TelegramIngestCandidate(
            channel="Telegram",
            message_id=1,
            raw_url="https://jobs.micro1.ai/post/micro1-ok",
            resolved_url="https://jobs.micro1.ai/post/micro1-ok",
            title="Apply on Job",
            company_name="Micro1",
            location="",
            description="",
            is_ats=False,
            page_verified=False,
            verification_status="UNVERIFIED_PAGE",
        )
        res_ok = await resolve_unverified_with_browser(c_ok, "Hiring Backend Engineer India", client, mock_render, max_exp=2)
        assert res_ok[0].verification_status == "VERIFIED"
        assert res_ok[0].exp_summary == "0-2 yrs"

        c_sr = TelegramIngestCandidate(
            channel="Telegram",
            message_id=2,
            raw_url="https://jobs.micro1.ai/post/micro1-senior",
            resolved_url="https://jobs.micro1.ai/post/micro1-senior",
            title="Apply on Job",
            company_name="Micro1",
            location="",
            description="",
            is_ats=False,
            page_verified=False,
            verification_status="UNVERIFIED_PAGE",
        )
        res_sr = await resolve_unverified_with_browser(c_sr, "Fresher Backend Engineer India", client, mock_render, max_exp=2)
        assert res_sr[0].verification_status == "REJECTED"
        assert "5+" in (res_sr[0].rejection_reason or "")

        c_blocked = TelegramIngestCandidate(
            channel="Telegram",
            message_id=3,
            raw_url="https://blocked.example/post",
            resolved_url="https://blocked.example/post",
            title="Blocked",
            company_name="Blocked",
            location="India",
            description="",
            is_ats=False,
            page_verified=False,
            verification_status="UNVERIFIED_PAGE",
        )
        res_blk = await resolve_unverified_with_browser(c_blocked, "", client, mock_render, max_exp=2)
        assert res_blk[0].verification_status == "UNVERIFIED_PAGE"


def test_persist_and_evaluate_candidate_india_filter():
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    Session = sessionmaker(bind=engine)
    db = Session()

    cand = CandidateProfile(
        id="cand-test",
        is_active=True,
        profile_json={
            "personal": {
                "first_name": "Bitra",
                "last_name": "Pavan Kumar",
                "legal_name": "Bitra Pavan Kumar",
                "email": "test@example.com",
                "phone": "+91 9999999999",
                "address": {
                    "street_address": "Madhapur",
                    "city": "Hyderabad",
                    "state": "Telangana",
                    "postal_code": "500081",
                    "country": "India",
                },
                "links": {},
            },
            "education": [
                {
                    "id": "edu-1",
                    "institution": "KKR",
                    "degree": "Bachelor of Technology",
                    "field_of_study": "Computer Science",
                    "start_date": "2021",
                    "end_date": "2025",
                }
            ],
            "work_experience": [
                {
                    "id": "exp-0",
                    "company": "Cognizant",
                    "title": "AI Developer",
                    "location": "Hyderabad",
                    "start_date": "2026-01",
                    "is_current": True,
                    "skills": ["Python", "RAG", "LLM"],
                    "bullets": ["Built LLM pipelines in Python"],
                }
            ],
            "projects": [],
            "skills_matrix": {"languages": ["Python"], "frameworks": [], "databases": [], "tools": [], "cloud": []},
            "standard_answers": {
                "work_authorization_us": True,
                "work_authorization_india": True,
                "sponsorship_required": True,
                "notice_period_days": 15,
                "willing_to_relocate": True,
                "preferred_work_arrangement": "any",
                "previously_worked_for_company": False,
                "previously_worked_companies": ["Cognizant"],
            },
        },
    )
    db.add(cand)
    db.commit()

    in_india = TelegramIngestCandidate(
        channel="IndiaJobs",
        message_id=101,
        raw_url="https://jobs.lever.co/acme/101",
        resolved_url="https://jobs.lever.co/acme/101",
        title="Software Engineer - Python",
        company_name="Acme",
        location="Hyderabad, India",
        description="Hiring Software Engineer with Python and 0-2 years experience in Hyderabad, India",
        is_ats=True,
        page_verified=True,
        exp_summary="0-2 yrs",
        verification_status="VERIFIED",
    )
    res_in = persist_and_evaluate_candidate(db, in_india, "cand-test", default_india_entry_preferences())
    assert res_in is not None
    assert res_in["company"] == "Acme"

    # Tracking query params / fragments resolve to the same canonical job without duplicate JobPosting rows
    assert canonicalize_job_url("https://jobs.lever.co/acme/101?utm_source=telegram&rsid=abc#app") == "https://jobs.lever.co/acme/101"
    dup_item = TelegramIngestCandidate(
        channel="Telegram2",
        message_id=102,
        raw_url="https://jobs.lever.co/acme/101?utm_source=telegram&ref=123#top",
        resolved_url="https://jobs.lever.co/acme/101?utm_source=telegram&ref=123#top",
        title="Software Engineer - Python",
        company_name="Acme",
        location="Hyderabad, India",
        description="Hiring Software Engineer with Python and 0-2 years experience in Hyderabad, India",
        is_ats=True,
        page_verified=True,
        exp_summary="0-2 yrs",
        verification_status="VERIFIED",
    )
    persist_and_evaluate_candidate(db, dup_item, "cand-test", default_india_entry_preferences())
    from career_agent.db.models import JobPosting
    assert db.query(JobPosting).count() == 1
    db.close()


def test_extract_message_urls_utf16_emoji_offsets():
    from types import SimpleNamespace

    # Surrogate-pair emoji takes 2 UTF-16 code units while Python str len is 1
    text = "🔥 Apply: https://jobs.lever.co/acme/123 now!"
    prefix_utf16 = len("🔥 Apply: ".encode("utf-16-le")) // 2
    url_utf16 = len("https://jobs.lever.co/acme/123".encode("utf-16-le")) // 2
    ent = SimpleNamespace(offset=prefix_utf16, length=url_utf16)

    urls = extract_message_urls(text, entities=[ent])
    assert urls == ["https://jobs.lever.co/acme/123"]
