"""
Unit tests for Platform-Change Detector and FSM Session Recovery Engine.
"""

import pytest
from career_agent.db.models.company import Company
from career_agent.db.models.portal import PortalCapability
from career_agent.db.models.job import JobPosting
from career_agent.db.models.application import Application
from career_agent.services.platform_detector import PlatformChangeDetector
from career_agent.services.fsm_recovery import FSMRecoveryEngine


@pytest.fixture
def recovery_test_data(db_session):
    company = Company(
        id="comp-rec-1",
        name="RecoverCorp",
        domain="recovercorp.com",
        career_page_url="https://recovercorp.com/careers",
    )
    portal = PortalCapability(
        id="port-rec-1",
        company_id=company.id,
        ats_platform="GREENHOUSE",
        extraction_tier="TIER_1_REST_API",
        reliability_score=1.0,
    )
    job = JobPosting(
        id="job-rec-1",
        company_id=company.id,
        title="Site Reliability Engineer",
        normalized_title="site reliability engineer",
        job_url="https://recovercorp.com/jobs/1",
        apply_url="https://recovercorp.com/jobs/1/apply",
        canonical_hash="hash-rec-1",
    )
    app = Application(
        id="app-rec-1",
        job_id=job.id,
        candidate_id="cand-dummy",
        status="FORM_FILLING",
        match_score=0.89,
    )

    db_session.add_all([company, portal, job, app])
    db_session.commit()
    return db_session, company, portal, app


def test_platform_detector_degradation_and_fallback(recovery_test_data):
    db, company, portal, app = recovery_test_data
    detector = PlatformChangeDetector()

    # High mapping rate -> healthy
    res1 = detector.evaluate_portal_health(db, company.id, mapping_rate=0.95)
    assert not res1["fallback_triggered"]
    assert res1["reliability_score"] == 1.0

    # Low mapping rate multiple times -> degradation and fallback trigger
    detector.evaluate_portal_health(db, company.id, mapping_rate=0.20)
    detector.evaluate_portal_health(db, company.id, mapping_rate=0.20)
    res2 = detector.evaluate_portal_health(db, company.id, mapping_rate=0.20)

    assert res2["fallback_triggered"]
    assert res2["reliability_score"] < 0.60
    assert res2["extraction_tier"] in ("TIER_4_PLAYWRIGHT_DOM", "TIER_5_AI_ACCESSIBILITY_TREE")


def test_fsm_recovery_interrupted_session(recovery_test_data):
    db, company, portal, app = recovery_test_data
    engine = FSMRecoveryEngine()

    result = engine.recover_interrupted_session(db, app.id)
    assert result["status"] == "RECOVERED"
    assert result["previous_status"] == "FORM_FILLING"
    assert result["current_status"] == "FORM_PREPARING"

    updated_app = db.query(Application).filter(Application.id == app.id).first()
    assert updated_app.status == "FORM_PREPARING"


def test_fsm_recovery_replay_guard_confirmation_banner(recovery_test_data):
    db, company, portal, app = recovery_test_data
    engine = FSMRecoveryEngine()

    page_html = "<html><body><h1>Thank you for applying!</h1><p>Application received.</p></body></html>"
    replay_res = engine.check_submission_replay_guard(db, app.id, page_content=page_html)

    assert not replay_res["can_proceed"]
    assert replay_res["reason"] == "CONFIRMATION_BANNER_DETECTED_ON_PAGE"

    updated_app = db.query(Application).filter(Application.id == app.id).first()
    assert updated_app.status == "SUBMITTED"
