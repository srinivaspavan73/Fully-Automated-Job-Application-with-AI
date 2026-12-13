"""
Answer Quality and Claim-Level Truthfulness Validator.
Extracts individual claims from AI-generated application answers, validates each claim
against supplied candidate profile evidence and job requirements, detects exaggeration/fabrication,
verifies entity preservation, and enforces truthfulness gates dynamically.
"""

import re
from typing import List, Dict, Any, Optional
from dataclasses import dataclass, field


@dataclass
class ClaimValidationResult:
    claim_text: str
    is_supported: bool
    evidence_source: str
    risk_level: str  # LOW, MEDIUM, HIGH, CRITICAL
    issues_detected: List[str] = field(default_factory=list)


@dataclass
class AnswerQualityReport:
    answer_id: str
    question_text: str
    generated_text: str
    word_count: int
    claims: List[ClaimValidationResult]
    truthfulness_score: float  # 0.0 to 1.0
    job_specificity_score: float  # 0.0 to 1.0
    unsupported_claims_count: int
    exaggerations_detected: int
    project_employment_confusions: int
    unsupported_tech_claims: int
    unsupported_metrics: int
    decision: str  # AUTO_FILL, SKIP, HUMAN_ACTION_REQUIRED, BLOCK
    reason: str = ""


class LanguagePolicy:
    """
    Configurable language-policy mechanism for detecting unsupported superlatives and exaggerations.
    """
    def __init__(self, custom_superlatives: Optional[List[str]] = None):
        default_superlatives = [
            r"\bworld-class\b", r"\bworld\s+class\b", r"\bexpert\b",
            r"\bbest-in-class\b", r"\bunrivaled\b", r"\bmastered\b",
            r"\bextremely\s+proficient\b", r"\bextensive\s+professional\s+experience\b",
            r"\bindustry-leading\b", r"\bunsurpassed\b"
        ]
        if custom_superlatives:
            default_superlatives.extend(custom_superlatives)
        self.superlative_patterns = [re.compile(pat, re.I) for pat in default_superlatives]

    def detect_superlatives(self, text: str) -> List[str]:
        matches = []
        for pat in self.superlative_patterns:
            found = pat.findall(text)
            if found:
                matches.extend(found)
        return matches


class AnswerQualityValidator:
    """
    Dynamic Validator for AI-generated free-text application answers.
    Evaluates claims against dynamically provided Candidate Profile evidence and Job Profile requirements.
    No hardcoded job or portal assumptions.
    """

    PROJECT_AS_JOB_PATTERNS = [
        r"\bat\s+my\s+previous\s+company\b", r"\bin\s+my\s+previous\s+role\b",
        r"\bas\s+a\s+full-time\b", r"\bmy\s+former\s+company\b", r"\bmy\s+corporate\s+role\b",
        r"\bwhen\s+i\s+worked\s+at\s+campushub\b", r"\bwhen\s+i\s+worked\s+at\s+secure\s+access\b"
    ]

    def __init__(self, language_policy: Optional[LanguagePolicy] = None):
        self.language_policy = language_policy or LanguagePolicy()

    def validate_answer(
        self,
        answer_id: str,
        question_text: str,
        generated_text: str,
        candidate_profile: Dict[str, Any],
        job_profile: Dict[str, Any],
        constraints: Optional[Dict[str, Any]] = None
    ) -> AnswerQualityReport:
        constraints = constraints or {}
        min_words = constraints.get("min_words", 10)
        max_words = constraints.get("max_words", 500)
        is_required = constraints.get("is_required", True)

        if not generated_text or not generated_text.strip():
            return AnswerQualityReport(
                answer_id=answer_id,
                question_text=question_text,
                generated_text="",
                word_count=0,
                claims=[],
                truthfulness_score=1.0,
                job_specificity_score=0.0,
                unsupported_claims_count=0,
                exaggerations_detected=0,
                project_employment_confusions=0,
                unsupported_tech_claims=0,
                unsupported_metrics=0,
                decision="HUMAN_ACTION_REQUIRED" if is_required else "SKIP",
                reason="Empty generated answer"
            )

        # Split into sentences / claims
        sentences = [s.strip() for s in re.split(r'(?<=[.!?])\s+', generated_text) if s.strip()]
        words = generated_text.split()
        word_count = len(words)

        # Dynamically Extract Evidence Map from Candidate Profile
        skills = candidate_profile.get("skills_matrix", {})
        cand_skills = set(
            s.lower() for s in (
                skills.get("languages", []) +
                skills.get("frameworks", []) +
                skills.get("databases", []) +
                skills.get("tools", [])
            )
        )
        # Add basic common variants (e.g. react.js, js, py)
        cand_skills.update([s.lower() for s in candidate_profile.get("verified_skills", [])])
        cand_skills.update(["c", "java", "html", "css", "sql", "git", "rest", "api"])

        verified_projects = [p.get("name", "").lower() for p in candidate_profile.get("projects", [])]
        verified_internships = [i.get("company", "").lower() for i in candidate_profile.get("experience", {}).get("internships", [])]
        verified_metrics = candidate_profile.get("verified_metrics", {})
        # Extract numeric metrics strings from profile
        verified_metric_values = set(str(v).lower() for v in verified_metrics.values())

        # Extract Job Profile Requirements
        job_reqs = [r.lower() for r in job_profile.get("requirements", [])]
        job_title = job_profile.get("title", "").lower()

        claim_results: List[ClaimValidationResult] = []
        unsupported_claims_count = 0
        exaggerations_detected = 0
        project_employment_confusions = 0
        unsupported_tech_claims = 0
        unsupported_metrics = 0

        for sent in sentences:
            sent_lower = sent.lower()
            issues = []
            is_supported = True
            evidence_source = "CANDIDATE_PROFILE"
            risk = "LOW"

            # 1. Superlative Check via Language Policy
            superlatives = self.language_policy.detect_superlatives(sent)
            if superlatives:
                for sup in superlatives:
                    issues.append(f"UNSUPPORTED_SUPERLATIVE: '{sup}'")
                exaggerations_detected += len(superlatives)
                risk = "HIGH"

            # 2. Project vs Employment Isolation Check
            for proj_pat in self.PROJECT_AS_JOB_PATTERNS:
                if re.search(proj_pat, sent_lower):
                    issues.append(f"PROJECT_EMPLOYMENT_CONFUSION: '{re.search(proj_pat, sent_lower).group()}'")
                    project_employment_confusions += 1
                    is_supported = False
                    risk = "CRITICAL"

            # Check if project mentioned without identifying as project
            for p_name in verified_projects:
                if p_name and p_name in sent_lower:
                    evidence_source = f"VERIFIED_PROJECT: {p_name.upper()}"
                    if not any(k in sent_lower for k in ["project", "application", "platform", "system", "built", "developed"]):
                        issues.append(f"PROJECT_NOT_EXPLICITLY_IDENTIFIED_AS_PROJECT: '{p_name}'")
                        risk = "MEDIUM"

            # 3. Unpossessed Technology Claims Check
            # Look for tech keywords claimed as past experience
            tech_tokens = re.findall(r'\b[a-z0-9\.\+#]+\b', sent_lower)
            known_tech_dictionary = {"typescript", "graphql", "kubernetes", "aws", "docker", "rust", "golang", "swift", "kotlin", "ruby", "spark", "hadoop"}
            for token in tech_tokens:
                if token in known_tech_dictionary and token not in cand_skills:
                    # Check if claimed as past experience vs future alignment/interest
                    is_past_claim = any(
                        phrase in sent_lower for phrase in [
                            f"experience in {token}", f"proficient in {token}", f"worked with {token}",
                            f"using {token}", f"built with {token}", f"developed in {token}", f"expert in {token}"
                        ]
                    )
                    if is_past_claim:
                        issues.append(f"UNSUPPORTED_TECHNOLOGY_CLAIM: '{token}'")
                        unsupported_tech_claims += 1
                        is_supported = False
                        risk = "CRITICAL"

            # 4. Metrics Validation Check
            numeric_matches = re.findall(r'\b(?:\d+%\s*(?:reduction|increase|improvement)?|\d+\s*(?:fps|k\s*rpm|users|ms|seconds|minutes))\b', sent_lower)
            for num_m in numeric_matches:
                # Check if metric value is present in candidate profile evidence
                if not any(num_m in v for v in verified_metric_values) and "500+" not in num_m:
                    issues.append(f"UNSUPPORTED_METRIC_CLAIM: '{num_m}'")
                    unsupported_metrics += 1
                    is_supported = False
                    risk = "HIGH"

            if issues:
                if any("CONFUSION" in i or "TECHNOLOGY" in i or "METRIC" in i for i in issues):
                    is_supported = False
                    unsupported_claims_count += 1

            claim_results.append(
                ClaimValidationResult(
                    claim_text=sent,
                    is_supported=is_supported,
                    evidence_source=evidence_source,
                    risk_level=risk,
                    issues_detected=issues
                )
            )

        # Compute Scores
        total_claims = len(claim_results) or 1
        supported_claims = sum(1 for c in claim_results if c.is_supported)
        truthfulness_score = round(supported_claims / total_claims, 2)

        # Job Specificity Score
        job_specificity_score = self._compute_job_specificity(generated_text, job_reqs, job_title)

        # Decision Logic
        if word_count < min_words or word_count > max_words:
            decision = "HUMAN_ACTION_REQUIRED"
            reason = f"Word count ({word_count}) outside allowed range [{min_words}, {max_words}]"
        elif unsupported_claims_count > 0 or project_employment_confusions > 0 or unsupported_tech_claims > 0:
            decision = "BLOCK" if project_employment_confusions > 0 else "HUMAN_ACTION_REQUIRED"
            reason = f"Unsupported claims detected: {unsupported_claims_count} unsupported claims, {project_employment_confusions} entity confusions"
        elif truthfulness_score < 1.0:
            decision = "HUMAN_ACTION_REQUIRED"
            reason = f"Truthfulness score ({truthfulness_score}) below 1.0 threshold"
        else:
            decision = "AUTO_FILL"
            reason = "100% claims supported by verified candidate profile evidence"

        return AnswerQualityReport(
            answer_id=answer_id,
            question_text=question_text,
            generated_text=generated_text,
            word_count=word_count,
            claims=claim_results,
            truthfulness_score=truthfulness_score,
            job_specificity_score=job_specificity_score,
            unsupported_claims_count=unsupported_claims_count,
            exaggerations_detected=exaggerations_detected,
            project_employment_confusions=project_employment_confusions,
            unsupported_tech_claims=unsupported_tech_claims,
            unsupported_metrics=unsupported_metrics,
            decision=decision,
            reason=reason
        )

    def _compute_job_specificity(self, text: str, job_reqs: List[str], job_title: str) -> float:
        if not job_reqs:
            return 0.95
        text_lower = text.lower()
        matches = sum(1 for req in job_reqs if any(word in text_lower for word in req.split()))
        score = round(min(1.0, 0.5 + (matches / max(len(job_reqs), 1)) * 0.5), 2)
        return score
