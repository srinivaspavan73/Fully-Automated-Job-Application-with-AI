import re
from typing import Dict, Any, List, Optional, Tuple
from sqlalchemy.orm import Session

from career_agent.db.models import Application, JobPosting, CandidateProfile, GeneratedResume
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.services.provenance import ProvenanceVerifier, ProvenanceVerificationResult
from career_agent.services.resume_compiler import ResumeCompiler
from career_agent.core.logging import logger


class ResumeGeneratorService:
    """
    Truthful Resume Generation Pipeline.
    Selects relevant candidate evidence, reorders technical skills based on job requirements,
    enforces 100% claim-level provenance verification, compiles Typst PDF binaries, and links records.
    """

    TECH_REGEX = re.compile(
        r'\b(?:Python|JavaScript|TypeScript|Java|C\+\+|Go|Rust|SQL|FastAPI|Django|Flask|React|Vue|Angular|'
        r'Docker|Kubernetes|AWS|GCP|Azure|PostgreSQL|MySQL|MongoDB|Redis|Git|Linux|REST|GraphQL|Kafka|'
        r'Jenkins|CI/CD|Terraform|Ansible|Spark|Hadoop|PyTorch|TensorFlow|LLM|LLMs|RAG|NLP|GenAI|'
        r'Generative\s+AI|LangChain|LangGraph|Copilot|Machine\s+Learning|Deep\s+Learning|Data\s+Science|'
        r'MLOps|Prompt\s+Engineering|HTML5?|CSS3?|pandas|NumPy|Playwright)\b',
        re.IGNORECASE
    )

    @classmethod
    def select_tailored_content(
        cls,
        profile: CandidateProfileSchema,
        job: JobPosting
    ) -> Dict[str, Any]:
        """
        Extracts relevant job tech keywords and selects candidate bullets with source_refs.
        """
        # Extract target job technologies
        text_to_search = f"{job.title} {job.raw_description or ''}"
        target_job_techs = set(m.group(0).lower() for m in cls.TECH_REGEX.finditer(text_to_search))

        tailored_work = []
        for exp_idx, exp in enumerate(profile.work_experience):
            date_str = f"{exp.start_date} - {exp.end_date if exp.end_date else ('Present' if exp.is_current else '')}"
            selected_bullets = []

            for bullet_idx, bullet in enumerate(exp.bullets):
                # Calculate relevance score for bullet
                bullet_lower = bullet.lower()
                rel_score = 0
                for tech in target_job_techs:
                    if tech in bullet_lower:
                        rel_score += 1

                # Source reference pointing back to Master Candidate Profile
                source_ref = f"work_experience[{exp_idx}].bullets[{bullet_idx}]"
                selected_bullets.append({
                    "text": bullet,
                    "source_refs": [source_ref],
                    "relevance_score": rel_score
                })

            # Sort bullets by relevance score (highest relevance first)
            selected_bullets.sort(key=lambda x: x["relevance_score"], reverse=True)

            tailored_work.append({
                "company": exp.company,
                "title": exp.title,
                "dates": date_str,
                "bullet_points": selected_bullets
            })

        # Reorder Skills Matrix to prioritize target job technologies
        reordered_skills = {}
        matrix = profile.skills_matrix.model_dump()
        for cat_name, skill_list in matrix.items():
            if not isinstance(skill_list, list):
                continue
            matching_skills = [s for s in skill_list if s.lower() in target_job_techs]
            other_skills = [s for s in skill_list if s.lower() not in target_job_techs]
            reordered_skills[cat_name] = matching_skills + other_skills

        return {
            "work_experience": tailored_work,
            "reordered_skills": reordered_skills
        }

    @classmethod
    def generate_for_application(
        cls,
        db: Session,
        application_id: str,
        compiler: Optional[ResumeCompiler] = None
    ) -> GeneratedResume:
        """
        Generates, verifies, compiles, and persists a job-specific resume for an application.
        """
        app = db.query(Application).filter(Application.id == application_id).first()
        if not app:
            raise ValueError(f"Application '{application_id}' not found")

        job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
        if not job:
            raise ValueError(f"Job posting '{app.job_id}' not found")

        candidate_obj = db.query(CandidateProfile).filter(CandidateProfile.id == app.candidate_id).first()
        if not candidate_obj:
            raise ValueError(f"Candidate profile '{app.candidate_id}' not found")

        profile = CandidateProfileSchema(**candidate_obj.profile_json)

        # 1. Generate Tailored Content JSON with source_refs
        resume_content = cls.select_tailored_content(profile, job)

        # 2. Run AST Claim-Level Provenance Verifier
        verifier = ProvenanceVerifier(profile)
        prov_result = verifier.verify_resume_content(resume_content)

        if not prov_result.is_valid:
            logger.error(f"Provenance verification failed for application '{application_id}': {prov_result.hallucinations}")
            raise ValueError(f"Zero-hallucination provenance verification failed: {prov_result.hallucinations}")

        # 3. Compile Typst Markup & PDF Binary
        if compiler is None:
            compiler = ResumeCompiler()

        filename = f"app_{application_id[:8]}_resume.pdf"
        typst_source, pdf_path = compiler.compile_pdf(profile, resume_content, filename=filename)

        # 4. Save GeneratedResume record to DB
        gen_resume = GeneratedResume(
            application_id=app.id,
            resume_content_json=resume_content,
            typst_source=typst_source,
            pdf_blob_path=pdf_path,
            provenance_verified=True
        )
        db.add(gen_resume)
        db.flush()

        # 5. Update Application record state
        app.generated_resume_id = gen_resume.id
        app.status = "RESUME_GENERATED"
        db.commit()
        db.refresh(gen_resume)

        logger.info(f"Successfully generated truthful resume PDF for application '{application_id}' -> {pdf_path}")
        return gen_resume
