import pytest
from sqlalchemy.orm import Session

from career_agent.db.models import Company, JobPosting, CandidateProfile, Application
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.services.matching.matching_engine import MatchingEngine
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


@pytest.fixture
def profile():
    return CandidateProfileSchema(**SAMPLE_PROFILE_PAYLOAD)


def test_evaluate_job_high_match(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-100",
        title="Backend Engineer",
        raw_description="Looking for Python developer proficient in FastAPI, Docker, and PostgreSQL.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/100",
        apply_url="https://acme.com/100/apply",
        canonical_hash="hash_100"
    )

    prefs = JobPreferencesSchema(
        target_roles=["Backend Engineer"],
        auto_apply_threshold=0.80
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1", prefs)
    assert res.hard_filter_pass is True
    assert res.match_score >= 0.80
    assert "Python" in res.skill_overlap
    assert "Fastapi" in res.skill_overlap
    assert res.recommendation == "ELIGIBLE_FOR_AUTO_APPLY"


def test_evaluate_job_rejected_pre_filter(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-101",
        title="Sales Associate",
        raw_description="Cold calling and leads",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/101",
        apply_url="https://acme.com/101/apply",
        canonical_hash="hash_101"
    )

    prefs = JobPreferencesSchema(excluded_roles=["Sales"])
    res = MatchingEngine.evaluate_job(job, profile, "cand-1", prefs)
    assert res.hard_filter_pass is False
    assert res.match_score == 0.0
    assert res.recommendation == "REJECTED"


def test_experience_gap_flags_missing_requirement(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-102",
        title="Senior Python Engineer",
        raw_description="Requires 5+ years experience building backend systems in Python and PostgreSQL.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/102",
        apply_url="https://acme.com/102/apply",
        canonical_hash="hash_102"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.experience_score <= 0.50
    assert res.experience_required_years == 5
    assert any("Requires 5+ years experience" in req for req in res.missing_requirements)
    assert res.recommendation != "ELIGIBLE_FOR_AUTO_APPLY"


def test_required_vs_preferred_skills(profile: CandidateProfileSchema):
    job_req = JobPosting(
        id="job-103a",
        title="Python Engineer",
        raw_description="Required: PyTorch and TensorFlow. Plus: MySQL.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/103a",
        apply_url="https://acme.com/103a/apply",
        canonical_hash="hash_103a"
    )
    
    # Candidate profile in SAMPLE_PROFILE_PAYLOAD has Python, FastAPI, MySQL, but lacks PyTorch/TensorFlow in skills_matrix
    res = MatchingEngine.evaluate_job(job_req, profile, "cand-1")
    assert "Pytorch" in res.missing_skills
    assert "Tensorflow" in res.missing_skills
    assert len(res.required_skills_matched) < len(res.missing_skills)


def test_sparse_single_keyword_job_prevented_top_score(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-104",
        title="Database Helper",
        raw_description="MySQL developer wanted.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/104",
        apply_url="https://acme.com/104/apply",
        canonical_hash="hash_104"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.evidence_completeness_score <= 0.60
    assert res.match_score < 0.80


def test_unknown_location_and_relocation_on_hybrid_job(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-105",
        title="Software Engineer - Hybrid SF",
        raw_description="Requires 3 days in the office in San Francisco, CA. Python and React required.",
        location="San Francisco, CA",
        is_remote=False,
        job_url="https://acme.com/105",
        apply_url="https://acme.com/105/apply",
        canonical_hash="hash_105"
    )

    # Profile has location Guntur, India and willing_to_relocate = None (UNKNOWN)
    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.location_score == 0.50
    assert any("location/hybrid presence" in req.lower() for req in res.missing_requirements)


def test_seniority_mismatch(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-106",
        title="Senior Staff Systems Architect",
        raw_description="Lead enterprise architecture teams across distributed cloud platforms.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/106",
        apply_url="https://acme.com/106/apply",
        canonical_hash="hash_106"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.title_score <= 0.50
    assert res.experience_score <= 0.50
    assert any("Senior/Staff level" in req for req in res.missing_requirements)


def test_education_mismatch(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-107",
        title="AI Research Scientist",
        raw_description="Must hold a PhD or Doctorate in Computer Science or Machine Learning.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/107",
        apply_url="https://acme.com/107/apply",
        canonical_hash="hash_107"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.education_score <= 0.50
    assert any("PhD" in req for req in res.missing_requirements)


def test_project_evidence_vs_explicit_skill(profile: CandidateProfileSchema):
    # In profile: Python is in skills_matrix (EXPLICIT_SKILL), Full Stack is inferred/project
    job = JobPosting(
        id="job-108",
        title="Full Stack Python Developer",
        raw_description="Full Stack engineer using Python and React.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/108",
        apply_url="https://acme.com/108/apply",
        canonical_hash="hash_108"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    evidence_dict = {item.skill: item for item in res.skill_evidence}
    assert "python" in evidence_dict
    assert evidence_dict["python"].provenance == "EXPLICIT_SKILL"
    assert evidence_dict["python"].weight == 1.00

    assert "full stack" in evidence_dict
    assert evidence_dict["full stack"].provenance in ["PROJECT_EVIDENCE", "INFERRED_SKILL"]
    assert evidence_dict["full stack"].weight < 1.00


def test_prevent_score_1_00_for_imperfect_match(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-109",
        title="Software Engineer - Hybrid",
        raw_description="Python, PostgreSQL, 5+ years experience required in SF office.",
        location="San Francisco, CA",
        is_remote=False,
        job_url="https://acme.com/109",
        apply_url="https://acme.com/109/apply",
        canonical_hash="hash_109"
    )

    res = MatchingEngine.evaluate_job(job, profile, "cand-1")
    assert res.match_score < 1.00


def test_perfect_match_eligible_for_auto_apply():
    # Build ideal profile matching job exactly
    ideal_payload = dict(SAMPLE_PROFILE_PAYLOAD)
    ideal_payload["personal"] = dict(SAMPLE_PROFILE_PAYLOAD["personal"])
    ideal_payload["personal"]["address"] = {"city": "Remote City", "country": "US"}
    ideal_payload["work_experience"] = [
        {
            "id": "exp-1",
            "company": "Tech Corp",
            "title": "Software Engineer",
            "start_date": "2020-01",
            "end_date": "2024-01",
            "is_current": False,
            "skills": ["Python", "FastAPI", "Docker", "PostgreSQL"],
            "bullets": ["Built Python microservices"]
        }
    ]
    ideal_profile = CandidateProfileSchema(**ideal_payload)

    job = JobPosting(
        id="job-110",
        title="Software Engineer",
        raw_description="Python, FastAPI, Docker, and PostgreSQL developer.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/110",
        apply_url="https://acme.com/110/apply",
        canonical_hash="hash_110"
    )

    prefs = JobPreferencesSchema(target_roles=["Software Engineer"], auto_apply_threshold=0.75)
    res = MatchingEngine.evaluate_job(job, ideal_profile, "cand-ideal", prefs)
    assert res.match_score >= 0.75
    assert len(res.missing_requirements) == 0
    assert res.recommendation == "ELIGIBLE_FOR_AUTO_APPLY"


def test_disables_auto_apply_when_missing_requirements_exist(profile: CandidateProfileSchema):
    job = JobPosting(
        id="job-111",
        title="Python Engineer",
        raw_description="Python, FastAPI, PostgreSQL developer. Requires 5+ years experience.",
        location="Remote",
        is_remote=True,
        job_url="https://acme.com/111",
        apply_url="https://acme.com/111/apply",
        canonical_hash="hash_111"
    )

    prefs = JobPreferencesSchema(auto_apply_threshold=0.50)
    res = MatchingEngine.evaluate_job(job, profile, "cand-1", prefs)
    # Even if final_score >= 0.50, missing_requirements makes recommendation REQUIRES_REVIEW or REJECTED
    assert len(res.missing_requirements) > 0
    assert res.recommendation != "ELIGIBLE_FOR_AUTO_APPLY"


def test_evaluate_and_persist(db_session: Session):
    company = Company(name="Tesla", domain="tesla.com", career_page_url="https://tesla.com/careers")
    db_session.add(company)
    db_session.commit()

    job = JobPosting(
        company_id=company.id,
        title="Python Software Engineer",
        normalized_title="python software engineer",
        raw_description="Python and FastAPI microservices",
        location="Remote",
        is_remote=True,
        job_url="https://tesla.com/jobs/1",
        apply_url="https://tesla.com/jobs/1/apply",
        canonical_hash="hash_tesla_1"
    )
    db_session.add(job)

    candidate = CandidateProfile(is_active=True, profile_json=SAMPLE_PROFILE_PAYLOAD)
    db_session.add(candidate)
    db_session.commit()

    res = MatchingEngine.evaluate_and_persist(db_session, job.id, candidate.id)
    assert res.match_score > 0.50

    app = db_session.query(Application).filter(Application.job_id == job.id).first()
    assert app is not None
    assert app.status == "MATCHED"
    assert app.match_score == res.match_score


def test_matching_current_role_counts_year_and_blocks_non_tech_empty_skills():
    # Profile with current Cognizant AI Developer role (LLM, RAG, Python)
    ai_payload = dict(SAMPLE_PROFILE_PAYLOAD)
    ai_payload["work_experience"] = [
        {
            "id": "exp-cog",
            "company": "Cognizant",
            "title": "AI Developer",
            "start_date": "2026-01",
            "end_date": "Present",
            "is_current": True,
            "skills": ["Python", "LLM", "RAG", "LangChain"],
            "bullets": ["Built multi-agent RAG workflows using LLM prompts."],
        }
    ]
    ai_profile = CandidateProfileSchema(**ai_payload)
    prefs = JobPreferencesSchema(target_roles=["AI Developer", "Software Engineer"], review_threshold=0.60)

    ai_job = JobPosting(
        id="job-ai-1",
        title="GenAI & LLM Developer",
        raw_description="Build RAG and LLM pipelines with Python and LangChain. Requires 1 year experience.",
        location="Hyderabad, India",
        job_url="https://acme.com/ai-1",
        apply_url="https://acme.com/ai-1/apply",
        canonical_hash="hash_ai_1",
    )
    ai_res = MatchingEngine.evaluate_job(ai_job, ai_profile, "cand-ai", prefs)
    assert ai_res.experience_score == 1.0
    assert any(s.lower() in ("llm", "rag", "langchain") for s in ai_res.skill_overlap)

    non_tech_job = JobPosting(
        id="job-wealth-1",
        title="Wealth Advisory Services",
        raw_description="Client portfolio reviews and relationship growth in Hyderabad.",
        location="Hyderabad, India",
        job_url="https://acme.com/wealth-1",
        apply_url="https://acme.com/wealth-1/apply",
        canonical_hash="hash_wealth_1",
    )
    wealth_res = MatchingEngine.evaluate_job(non_tech_job, ai_profile, "cand-ai", prefs)
    assert wealth_res.match_score < 0.60
    assert wealth_res.recommendation == "REJECTED"

    # Hardware / VLSI verification & turbine controls roles do not false-match as AI/Software
    vlsi_job = JobPosting(
        id="job-vlsi-1",
        title="AI ML Engineer",
        raw_description="Hands-on hardware verification using SystemVerilog, Verilog, UVM frameworks, Python scripting.",
        location="Hyderabad, India",
        job_url="https://acme.com/vlsi-1",
        apply_url="https://acme.com/vlsi-1/apply",
        canonical_hash="hash_vlsi_1",
    )
    turbine_job = JobPosting(
        id="job-turb-1",
        title="Controls Gas Turbine Engineer",
        raw_description="Design gas turbine control panels in Hyderabad.",
        location="Hyderabad, India",
        job_url="https://acme.com/turb-1",
        apply_url="https://acme.com/turb-1/apply",
        canonical_hash="hash_turb_1",
    )
    assert MatchingEngine.evaluate_job(vlsi_job, ai_profile, "cand-ai", prefs).match_score < 0.60
    assert MatchingEngine.evaluate_job(turbine_job, ai_profile, "cand-ai", prefs).match_score < 0.60
