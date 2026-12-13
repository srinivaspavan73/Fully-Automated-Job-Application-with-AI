import pytest
from career_agent.db.models import JobPosting
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.services.matching.pre_filter import PreFilterEvaluator

@pytest.fixture
def prefs():
    return JobPreferencesSchema(
        target_roles=["Backend Engineer", "Software Engineer"],
        excluded_roles=["Intern", "Sales", "Frontend Specialist"],
        excluded_keywords=["PHP", "COBOL"],
        excluded_locations=["Texas"],
        remote_preference="remote_only"
    )

def test_pre_filter_excluded_role(prefs: JobPreferencesSchema):
    job = JobPosting(title="Sales Executive", job_url="http://a.com", apply_url="http://a.com", canonical_hash="1")
    res = PreFilterEvaluator.evaluate(job, prefs)
    assert res.is_eligible is False
    assert "matches excluded role" in res.rejection_reason

def test_pre_filter_excluded_keyword(prefs: JobPreferencesSchema):
    job = JobPosting(title="Backend Engineer", raw_description="Must know PHP and MySQL", job_url="http://a.com", apply_url="http://a.com", canonical_hash="2")
    res = PreFilterEvaluator.evaluate(job, prefs)
    assert res.is_eligible is False
    assert "excluded keyword 'PHP'" in res.rejection_reason

def test_pre_filter_remote_preference(prefs: JobPreferencesSchema):
    job = JobPosting(title="Backend Engineer", location="New York, NY", is_remote=False, job_url="http://a.com", apply_url="http://a.com", canonical_hash="3")
    res = PreFilterEvaluator.evaluate(job, prefs)
    assert res.is_eligible is False
    assert "remote_only" in res.rejection_reason

def test_pre_filter_eligible_job(prefs: JobPreferencesSchema):
    job = JobPosting(title="Senior Backend Engineer", location="Remote", is_remote=True, raw_description="Python, FastAPI, Docker", job_url="http://a.com", apply_url="http://a.com", canonical_hash="4")
    res = PreFilterEvaluator.evaluate(job, prefs)
    assert res.is_eligible is True
