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


def test_pre_filter_required_country_india():
    india_prefs = JobPreferencesSchema(required_country="India", remote_preference="any")
    de_job = JobPosting(
        title="Software Engineer",
        location="Kronberg",
        job_url="https://accenture.wd103.myworkdayjobs.com/en-US/AccentureCareers/job/Kronberg/SWE_1",
        apply_url="https://accenture.wd103.myworkdayjobs.com/en-US/AccentureCareers/job/Kronberg/SWE_1/apply",
        canonical_hash="de-1",
    )
    hyd_job = JobPosting(
        title="Software Engineer",
        location="Hyderabad",
        job_url="https://example.com/jobs/hyd-1",
        apply_url="https://example.com/jobs/hyd-1/apply",
        canonical_hash="in-1",
    )
    assert PreFilterEvaluator.evaluate(de_job, india_prefs).is_eligible is False
    assert PreFilterEvaluator.evaluate(hyd_job, india_prefs).is_eligible is True

    indiana_job = JobPosting(
        title="Software Engineer",
        location="Indianapolis, IN",
        job_url="https://truist.wd1.myworkdayjobs.com/en-US/Careers/job/Indianapolis-IN/SWE_1/apply",
        apply_url="https://truist.wd1.myworkdayjobs.com/en-US/Careers/job/Indianapolis-IN/SWE_1/apply",
        canonical_hash="us-indiana",
    )
    assert PreFilterEvaluator.evaluate(indiana_job, india_prefs).is_eligible is False


def test_pre_filter_india_codes_trailing_in_and_remote_variants():
    india_prefs = JobPreferencesSchema(required_country="India", remote_preference="any", max_experience_years=2)

    # IATA office city code & ", IN" suffix allowed; US Indiana remains rejected
    blr_job = JobPosting(title="AI Engineer", location="BLR - RMZ", job_url="https://acme.com/j/1", apply_url="https://acme.com/j/1", canonical_hash="blr-1")
    in_suffix = JobPosting(title="AI Engineer", location="Remote, IN", raw_description="Hiring in India (INR salary)", job_url="https://acme.com/j/2", apply_url="https://acme.com/j/2", canonical_hash="in-suf")
    generic_remote = JobPosting(title="AI Engineer", location="Remote", is_remote=True, raw_description="US time zone required", job_url="https://acme.com/j/3", apply_url="https://acme.com/j/3", canonical_hash="rem-us")
    india_remote = JobPosting(title="AI Engineer", location="Remote", is_remote=True, raw_description="Work from home in India; APAC timezone", job_url="https://acme.com/j/4", apply_url="https://acme.com/j/4", canonical_hash="rem-in")

    assert PreFilterEvaluator.evaluate(blr_job, india_prefs).is_eligible is True
    assert PreFilterEvaluator.evaluate(in_suffix, india_prefs).is_eligible is True
    assert PreFilterEvaluator.evaluate(generic_remote, india_prefs).is_eligible is False
    assert PreFilterEvaluator.evaluate(india_remote, india_prefs).is_eligible is True


def test_pre_filter_experience_word_months_and_preferred_clause():
    prefs_2yr = JobPreferencesSchema(required_country="India", remote_preference="any", max_experience_years=2)

    word_3yr = JobPosting(title="Backend Developer", location="Hyderabad, India", raw_description="At least three years of Python experience.", job_url="https://a.com/1", apply_url="https://a.com/1", canonical_hash="exp-w3")
    months_36 = JobPosting(title="Backend Developer", location="Hyderabad, India", raw_description="Requires 36+ months experience in backend.", job_url="https://a.com/2", apply_url="https://a.com/2", canonical_hash="exp-m36")
    pref_5_req_1 = JobPosting(
        title="Backend Developer",
        location="Hyderabad, India",
        raw_description="Required: 0-2 years of software engineering experience. Preferred: 5+ years cloud architecture experience.",
        job_url="https://a.com/3",
        apply_url="https://a.com/3",
        canonical_hash="exp-pref",
    )
    two_plus = JobPosting(title="Backend Developer", location="Hyderabad, India", raw_description="2+ years experience in Python", job_url="https://a.com/4", apply_url="https://a.com/4", canonical_hash="exp-2p")

    assert PreFilterEvaluator.evaluate(word_3yr, prefs_2yr).is_eligible is False
    assert PreFilterEvaluator.evaluate(months_36, prefs_2yr).is_eligible is False
    assert PreFilterEvaluator.evaluate(pref_5_req_1, prefs_2yr).is_eligible is True
    assert PreFilterEvaluator.evaluate(two_plus, prefs_2yr).is_eligible is True

    cohort_2027 = JobPosting(
        title="Software Engineer",
        location="Mumbai, India",
        raw_description="Eligible Final year students from the Class of 2027 ONLY. No work experience, freshers only.",
        job_url="https://careers.bankofamerica.com/en-us/job-detail/26045561",
        apply_url="https://careers.bankofamerica.com/en-us/job-detail/26045561",
        canonical_hash="cohort-2027",
    )
    res_cohort = PreFilterEvaluator.evaluate(cohort_2027, prefs_2yr)
    assert res_cohort.is_eligible is False
    assert "Class of 2027" in (res_cohort.rejection_reason or "")


def test_salesforce_title_only_vs_body_integration():
    from career_agent.services.telegram_job_ingest import default_india_entry_preferences

    prefs = default_india_entry_preferences()
    # Integration mention in body does NOT reject Analytics/Data Engineer
    data_eng = JobPosting(
        title="Analytics Engineer I",
        location="Hyderabad, India",
        raw_description="Build Python & SQL models syncing enterprise SaaS data from Salesforce and Stripe.",
        job_url="https://www.seismic.com/careers/job-detail/?jid=3935",
        apply_url="https://www.seismic.com/careers/job-detail/?jid=3935",
        canonical_hash="sf-body-ok",
    )
    # Explicit Salesforce title role IS rejected
    sf_dev = JobPosting(
        title="Salesforce Developer",
        location="Hyderabad, India",
        raw_description="Apex and Lightning web components development.",
        job_url="https://acme.com/sf-dev",
        apply_url="https://acme.com/sf-dev",
        canonical_hash="sf-title-rej",
    )
    assert PreFilterEvaluator.evaluate(data_eng, prefs).is_eligible is True
    assert PreFilterEvaluator.evaluate(sf_dev, prefs).is_eligible is False
