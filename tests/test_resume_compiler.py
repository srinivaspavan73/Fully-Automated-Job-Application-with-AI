import os
import pytest
from pathlib import Path
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.resume_compiler import ResumeCompiler
from tests.test_candidate_profile import SAMPLE_PROFILE_PAYLOAD


@pytest.fixture
def profile():
    return CandidateProfileSchema(**SAMPLE_PROFILE_PAYLOAD)


def test_resume_compiler_markup_generation(profile: CandidateProfileSchema):
    compiler = ResumeCompiler()
    markup = compiler.generate_typst_markup(profile)

    assert "= Pavan Kumar" in markup
    assert "Tech Corp" in markup
    assert "Software Engineer" in markup
    assert "FastAPI" in markup


def test_resume_compiler_pdf_compilation(profile: CandidateProfileSchema, tmp_path: Path):
    compiler = ResumeCompiler(output_dir=str(tmp_path))
    typst_source, pdf_path = compiler.compile_pdf(profile, filename="test_pavan.pdf")

    assert os.path.exists(pdf_path)
    assert pdf_path.endswith("test_pavan.pdf")
    assert os.path.getsize(pdf_path) > 0
    assert "= Pavan Kumar" in typst_source
