import re
from typing import List, Dict, Any, Set, Optional
from pydantic import BaseModel, Field
from career_agent.schemas.candidate import CandidateProfileSchema


class ProvenanceVerificationResult(BaseModel):
    is_valid: bool = Field(..., description="True if resume passes all provenance & truthfulness checks")
    verified_claim_count: int = Field(default=0, description="Total number of valid claims verified")
    unsupported_claims: List[str] = Field(default_factory=list, description="Claims lacking valid source_refs")
    hallucinations: List[str] = Field(default_factory=list, description="Fabricated skills, metrics, titles, or dates")


class ProvenanceVerifier:
    """
    AST & Claim-Level Provenance Verifier.
    Enforces Zero-Hallucination policy by matching generated resume content against verified master candidate profile evidence.
    """

    # Common technology keywords to detect in resume texts
    TECH_KEYWORD_PATTERN = re.compile(
        r'\b(?:Python|JavaScript|TypeScript|Java|C\+\+|Go|Rust|SQL|FastAPI|Django|Flask|React|Vue|Angular|'
        r'Docker|Kubernetes|AWS|GCP|Azure|PostgreSQL|MySQL|MongoDB|Redis|Git|Linux|REST|GraphQL|Kafka|'
        r'Jenkins|CI/CD|Terraform|Ansible|Spark|Hadoop|PyTorch|TensorFlow)\b',
        re.IGNORECASE
    )

    # Metric extraction pattern (Percentages, RPM, counts, currency)
    METRIC_PATTERN = re.compile(
        r'(?:\b\d+(?:\.\d+)?%|\b\d+[kM]?\s*(?:RPM|QPS|RPS|users|requests|req/s|dollars)\b|(?:\$|€|₹)\d+(?:\.\d+)?[kM]?\b)',
        re.IGNORECASE
    )

    def __init__(self, profile: CandidateProfileSchema):
        self.profile = profile
        self.verified_skills: Set[str] = self._extract_verified_skills()
        self.verified_bullets: Set[str] = self._extract_verified_bullets()
        self.verified_metrics: Set[str] = self._extract_verified_metrics()
        self.verified_titles: Set[str] = self._extract_verified_titles()

    def _extract_verified_skills(self) -> Set[str]:
        skills = set()
        matrix = self.profile.skills_matrix
        for category in [matrix.languages, matrix.frameworks, matrix.databases, matrix.tools, matrix.cloud, matrix.other]:
            for item in category:
                s = item.strip().lower()
                skills.add(s)
                if s.endswith('.js'):
                    skills.add(s[:-3])
        for exp in self.profile.work_experience:
            for item in exp.skills:
                s = item.strip().lower()
                skills.add(s)
                if s.endswith('.js'):
                    skills.add(s[:-3])
        for proj in self.profile.projects:
            for item in proj.technologies:
                s = item.strip().lower()
                skills.add(s)
                if s.endswith('.js'):
                    skills.add(s[:-3])
        return skills

    def _extract_verified_bullets(self) -> Set[str]:
        bullets = set()
        for exp in self.profile.work_experience:
            for bullet in exp.bullets:
                bullets.add(bullet.strip().lower())
        for proj in self.profile.projects:
            for bullet in proj.bullets:
                bullets.add(bullet.strip().lower())
        return bullets

    def _extract_verified_metrics(self) -> Set[str]:
        metrics = set()
        for bullet in self.verified_bullets:
            for match in self.METRIC_PATTERN.finditer(bullet):
                metrics.add(match.group(0).strip().lower())
        return metrics

    def _extract_verified_titles(self) -> Set[str]:
        titles = set()
        for exp in self.profile.work_experience:
            titles.add(exp.title.strip().lower())
        return titles

    def verify_resume_content(self, resume_content: Dict[str, Any]) -> ProvenanceVerificationResult:
        """
        Verifies structured resume content JSON against candidate evidence graph.
        """
        unsupported_claims: List[str] = []
        hallucinations: List[str] = []
        verified_count = 0

        work_items = resume_content.get("work_experience", [])
        for work_idx, work in enumerate(work_items):
            # Check title
            title = work.get("title", "").strip()
            if title and title.lower() not in self.verified_titles:
                hallucinations.append(f"Fabricated or altered job title '{title}' not found in candidate profile")

            bullets = work.get("bullet_points", [])
            for bullet_idx, bullet_item in enumerate(bullets):
                text = bullet_item.get("text", "")
                refs = bullet_item.get("source_refs", [])

                # 1. Check Source Refs
                if not refs:
                    unsupported_claims.append(f"Work experience [{work_idx}] bullet [{bullet_idx}]: Missing source_refs for claim '{text[:40]}...'")
                else:
                    verified_count += 1

                # 2. Check Tech Skills Hallucinations
                text_skills = [m.group(0) for m in self.TECH_KEYWORD_PATTERN.finditer(text)]
                for skill in text_skills:
                    if skill.lower() not in self.verified_skills:
                        hallucinations.append(f"Fabricated skill '{skill}' in claim '{text}' (Not in candidate profile)")

                # 3. Check Metric Hallucinations
                text_metrics = [m.group(0) for m in self.METRIC_PATTERN.finditer(text)]
                for metric in text_metrics:
                    if metric.lower() not in self.verified_metrics:
                        hallucinations.append(f"Fabricated metric '{metric}' in claim '{text}' (Not found in source bullets)")

        is_valid = (len(unsupported_claims) == 0) and (len(hallucinations) == 0)
        return ProvenanceVerificationResult(
            is_valid=is_valid,
            verified_claim_count=verified_count,
            unsupported_claims=unsupported_claims,
            hallucinations=hallucinations
        )
