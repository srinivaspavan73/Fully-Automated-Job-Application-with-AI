import pytest
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError
from career_agent.db.models import (
    Company, PortalCapability, JobPosting, CandidateProfile,
    Application, GeneratedResume, HITLIntervention, AuditLog
)

def test_company_and_portal_creation(db_session: Session):
    company = Company(
        name="Acme Corp",
        domain="acme.com",
        website_url="https://acme.com",
        career_page_url="https://acme.com/careers"
    )
    db_session.add(company)
    db_session.commit()
    db_session.refresh(company)

    assert company.id is not None
    assert company.domain == "acme.com"

    portal = PortalCapability(
        company_id=company.id,
        ats_platform="GREENHOUSE",
        extraction_tier="TIER_1_REST_API",
        reliability_score=0.95
    )
    db_session.add(portal)
    db_session.commit()
    db_session.refresh(portal)

    assert portal.id is not None
    assert portal.company_id == company.id
    assert len(company.portal_capabilities) == 1
    assert company.portal_capabilities[0].ats_platform == "GREENHOUSE"

def test_company_unique_domain_constraint(db_session: Session):
    c1 = Company(name="Co 1", domain="duplicate.com", career_page_url="https://dup.com")
    db_session.add(c1)
    db_session.commit()

    c2 = Company(name="Co 2", domain="duplicate.com", career_page_url="https://dup2.com")
    db_session.add(c2)
    with pytest.raises(IntegrityError):
        db_session.commit()
    db_session.rollback()

def test_job_posting_and_canonical_hash(db_session: Session):
    company = Company(name="Beta Inc", domain="betainc.com", career_page_url="https://betainc.com/jobs")
    db_session.add(company)
    db_session.commit()

    job = JobPosting(
        company_id=company.id,
        title="Backend Engineer",
        normalized_title="backend engineer",
        job_url="https://betainc.com/jobs/1",
        apply_url="https://betainc.com/jobs/1/apply",
        location="Hyderabad, India",
        canonical_hash="sha256_hash_test_12345"
    )
    db_session.add(job)
    db_session.commit()
    db_session.refresh(job)

    assert job.id is not None
    assert job.company.name == "Beta Inc"
    assert job.status == "OPEN"

def test_candidate_profile_and_application_flow(db_session: Session):
    company = Company(name="Gamma", domain="gamma.com", career_page_url="https://gamma.com/careers")
    db_session.add(company)
    db_session.commit()

    job = JobPosting(
        company_id=company.id,
        title="Python Engineer",
        normalized_title="python engineer",
        job_url="https://gamma.com/jobs/99",
        apply_url="https://gamma.com/jobs/99/apply",
        canonical_hash="sha256_gamma_99"
    )
    db_session.add(job)

    profile_data = {
        "personal": {"first_name": "Pavan", "last_name": "Kumar", "email": "pavan@example.com"},
        "skills": ["Python", "FastAPI", "PostgreSQL"]
    }
    candidate = CandidateProfile(profile_json=profile_data)
    db_session.add(candidate)
    db_session.commit()

    application = Application(
        job_id=job.id,
        candidate_id=candidate.id,
        status="MATCHED",
        match_score=0.92,
        match_rationale={"rationale": "High Python and FastAPI alignment"}
    )
    db_session.add(application)
    db_session.commit()
    db_session.refresh(application)

    assert application.id is not None
    assert application.job.title == "Python Engineer"
    assert application.candidate.profile_json["personal"]["first_name"] == "Pavan"

    # Test Generated Resume
    resume = GeneratedResume(
        application_id=application.id,
        resume_content_json={"bullets": [{"text": "Built Python microservice", "source_refs": ["skills[0]"]}]},
        typst_source="#set text(font: 'Liberation Sans')\n= Pavan Kumar",
        pdf_blob_path="/storage/resumes/pavan_gamma.pdf",
        provenance_verified=True
    )
    db_session.add(resume)

    # Test HITL Intervention
    hitl = HITLIntervention(
        application_id=application.id,
        reason="UNKNOWN_QUESTION",
        context_json={"question": "Are you eligible to work?"}
    )
    db_session.add(hitl)

    # Test Audit Log
    audit = AuditLog(
        application_id=application.id,
        action="APPLICATION_MATCHED",
        details_json={"score": 0.92}
    )
    db_session.add(audit)
    db_session.commit()

    assert len(application.generated_resumes) == 1
    assert len(application.hitl_interventions) == 1
    assert len(application.audit_logs) == 1

def test_cascade_delete_company(db_session: Session):
    company = Company(name="Delete Me", domain="deleteme.com", career_page_url="https://del.com")
    db_session.add(company)
    db_session.commit()

    portal = PortalCapability(company_id=company.id, ats_platform="LEVER")
    job = JobPosting(
        company_id=company.id,
        title="QA Automation",
        normalized_title="qa automation",
        job_url="https://del.com/1",
        apply_url="https://del.com/1/apply",
        canonical_hash="sha256_del_1"
    )
    db_session.add_all([portal, job])
    db_session.commit()

    # Delete company -> should cascade delete portal and job postings
    db_session.delete(company)
    db_session.commit()

    assert db_session.query(PortalCapability).filter_by(company_id=company.id).first() is None
    assert db_session.query(JobPosting).filter_by(company_id=company.id).first() is None

def test_health_check_endpoint(client):
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()
    assert data["status"] == "healthy"
    assert data["database"] == "ok"
    assert data["project"] == "Autonomous AI Career Agent"
