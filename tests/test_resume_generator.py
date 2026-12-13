import os
import pytest
from sqlalchemy.orm import Session
from career_agent.db.models import Company, JobPosting, CandidateProfile, Application, GeneratedResume
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.resume_generator import ResumeGeneratorService
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


def test_select_tailored_content():
    profile = CandidateProfileSchema(**SAMPLE_PROFILE_PAYLOAD)
    job = JobPosting(
        title="Senior FastAPI Backend Engineer",
        raw_description="Looking for expertise in FastAPI, Python, and PostgreSQL.",
        job_url="http://a.com",
        apply_url="http://a.com",
        canonical_hash="1"
    )

    tailored = ResumeGeneratorService.select_tailored_content(profile, job)
    assert "work_experience" in tailored
    assert "reordered_skills" in tailored

    bullets = tailored["work_experience"][0]["bullet_points"]
    assert len(bullets) > 0
    assert "source_refs" in bullets[0]
    assert bullets[0]["source_refs"] == ["work_experience[0].bullets[0]"]

    # Reordered skills should prioritize FastAPI / Python
    frameworks = tailored["reordered_skills"]["frameworks"]
    assert "FastAPI" in frameworks


def test_generate_for_application_pipeline(db_session: Session):
    company = Company(name="OpenAI", domain="openai.com", career_page_url="https://openai.com/careers")
    db_session.add(company)
    db_session.commit()

    job = JobPosting(
        company_id=company.id,
        title="Backend Software Engineer",
        normalized_title="backend software engineer",
        raw_description="Python, FastAPI, Docker",
        job_url="https://openai.com/jobs/1",
        apply_url="https://openai.com/jobs/1/apply",
        canonical_hash="hash_openai_1"
    )
    db_session.add(job)

    candidate = CandidateProfile(is_active=True, profile_json=SAMPLE_PROFILE_PAYLOAD)
    db_session.add(candidate)
    db_session.commit()

    app = Application(
        job_id=job.id,
        candidate_id=candidate.id,
        status="MATCHED",
        match_score=0.90
    )
    db_session.add(app)
    db_session.commit()

    # Generate Tailored Resume
    gen_resume = ResumeGeneratorService.generate_for_application(db_session, app.id)

    assert gen_resume.id is not None
    assert gen_resume.application_id == app.id
    assert gen_resume.provenance_verified is True
    assert os.path.exists(gen_resume.pdf_blob_path)
    assert os.path.getsize(gen_resume.pdf_blob_path) > 0

    # Verify Application status updated to RESUME_GENERATED
    db_session.refresh(app)
    assert app.status == "RESUME_GENERATED"
    assert app.generated_resume_id == gen_resume.id
