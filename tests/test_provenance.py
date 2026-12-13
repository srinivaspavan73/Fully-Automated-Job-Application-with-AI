import pytest
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.provenance import ProvenanceVerifier
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


@pytest.fixture
def profile():
    return CandidateProfileSchema(**SAMPLE_PROFILE_PAYLOAD)


def test_provenance_verifier_valid_claims(profile: CandidateProfileSchema):
    verifier = ProvenanceVerifier(profile)

    resume_content = {
        "work_experience": [
            {
                "title": "Software Engineer",
                "company": "Tech Corp",
                "bullet_points": [
                    {
                        "text": "Architected microservices handling 10k RPM using FastAPI.",
                        "source_refs": ["exp-1.bullets[0]"]
                    }
                ]
            }
        ]
    }

    result = verifier.verify_resume_content(resume_content)
    assert result.is_valid is True
    assert result.verified_claim_count == 1
    assert len(result.unsupported_claims) == 0
    assert len(result.hallucinations) == 0


def test_provenance_verifier_missing_source_refs(profile: CandidateProfileSchema):
    verifier = ProvenanceVerifier(profile)

    resume_content = {
        "work_experience": [
            {
                "title": "Software Engineer",
                "company": "Tech Corp",
                "bullet_points": [
                    {
                        "text": "Architected microservices handling 10k RPM using FastAPI.",
                        "source_refs": []  # Missing refs!
                    }
                ]
            }
        ]
    }

    result = verifier.verify_resume_content(resume_content)
    assert result.is_valid is False
    assert len(result.unsupported_claims) == 1
    assert "Missing source_refs" in result.unsupported_claims[0]


def test_provenance_verifier_unsupported_skill_hallucination(profile: CandidateProfileSchema):
    verifier = ProvenanceVerifier(profile)

    resume_content = {
        "work_experience": [
            {
                "title": "Software Engineer",
                "company": "Tech Corp",
                "bullet_points": [
                    {
                        "text": "Managed Kubernetes clusters in production.",  # Kubernetes NOT in candidate profile!
                        "source_refs": ["exp-1.bullets[0]"]
                    }
                ]
            }
        ]
    }

    result = verifier.verify_resume_content(resume_content)
    assert result.is_valid is False
    assert len(result.hallucinations) > 0
    assert "Fabricated skill 'Kubernetes'" in result.hallucinations[0]


def test_provenance_verifier_unsupported_metric_hallucination(profile: CandidateProfileSchema):
    verifier = ProvenanceVerifier(profile)

    resume_content = {
        "work_experience": [
            {
                "title": "Software Engineer",
                "company": "Tech Corp",
                "bullet_points": [
                    {
                        "text": "Improved system throughput by 99.9% across microservices.",  # 99.9% NOT in profile!
                        "source_refs": ["exp-1.bullets[0]"]
                    }
                ]
            }
        ]
    }

    result = verifier.verify_resume_content(resume_content)
    assert result.is_valid is False
    assert len(result.hallucinations) > 0
    assert "Fabricated metric '99.9%'" in result.hallucinations[0]
