import pytest
from career_agent.services.ats_detector import ATSDetector

def test_detect_greenhouse_patterns():
    res1 = ATSDetector.detect_from_url("https://boards.greenhouse.io/stripe/jobs/123456")
    assert res1.ats_platform == "GREENHOUSE"
    assert res1.extraction_tier == "TIER_1_REST_API"
    assert res1.board_token == "stripe"

    res2 = ATSDetector.detect_from_url("https://greenhouse.io/airbnb")
    assert res2.ats_platform == "GREENHOUSE"
    assert res2.board_token == "airbnb"

def test_detect_lever_pattern():
    res = ATSDetector.detect_from_url("https://jobs.lever.co/netflix")
    assert res.ats_platform == "LEVER"
    assert res.extraction_tier == "TIER_1_REST_API"
    assert res.board_token == "netflix"

def test_detect_ashby_pattern():
    res = ATSDetector.detect_from_url("https://jobs.ashbyhq.com/figma")
    assert res.ats_platform == "ASHBY"
    assert res.extraction_tier == "TIER_1_REST_API"
    assert res.board_token == "figma"

def test_detect_smartrecruiters_pattern():
    res = ATSDetector.detect_from_url("https://jobs.smartrecruiters.com/Square")
    assert res.ats_platform == "SMARTRECRUITERS"
    assert res.extraction_tier == "TIER_1_REST_API"
    assert res.board_token == "Square"

def test_detect_workday_pattern():
    res = ATSDetector.detect_from_url("https://adobe.myworkdayjobs.com/external_careers")
    assert res.ats_platform == "WORKDAY"
    assert res.extraction_tier == "TIER_1_REST_API"
    assert res.board_token == "adobe"


def test_detect_custom_fallback():
    res = ATSDetector.detect_from_url("https://companyx.com/careers")
    assert res.ats_platform == "CUSTOM"
    assert res.extraction_tier == "TIER_3_HTML"
    assert res.board_token is None
