import re
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.models import JobPosting, CandidateProfile, Application
from career_agent.schemas.candidate import CandidateProfileSchema
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.services.matching.pre_filter import PreFilterEvaluator, PreFilterResult
from career_agent.core.logging import logger


class SkillEvidenceItem(BaseModel):
    skill: str
    provenance: str = Field(..., description="EXPLICIT_SKILL | EXPERIENCE_EVIDENCE | PROJECT_EVIDENCE | INFERRED_SKILL")
    weight: float = Field(..., description="Weight multiplier 0.0 to 1.0")
    source: str = Field(..., description="Source location of skill in candidate profile")


class MatchEvaluationResult(BaseModel):
    job_id: str
    candidate_id: str
    match_score: float = Field(..., description="Overall match score between 0.0 and 1.0")
    hard_filter_pass: bool
    rejection_reason: Optional[str] = None
    skill_overlap: List[str] = Field(default_factory=list, description="Candidate skills matching job description")
    missing_skills: List[str] = Field(default_factory=list, description="Job skills missing from candidate profile")
    required_skills_matched: List[str] = Field(default_factory=list, description="Required skills matched")
    preferred_skills_matched: List[str] = Field(default_factory=list, description="Preferred/bonus skills matched")
    skill_evidence: List[SkillEvidenceItem] = Field(default_factory=list, description="Evidence provenance for matched skills")
    missing_requirements: List[str] = Field(default_factory=list, description="Missing requirements or experience gaps")
    experience_required_years: Optional[int] = Field(default=None, description="Required years of experience extracted")
    experience_score: float = Field(default=1.0, description="Experience level alignment score 0.0 to 1.0")
    education_score: float = Field(default=1.0, description="Education level alignment score 0.0 to 1.0")
    title_score: float = Field(default=1.0, description="Role & title alignment score 0.0 to 1.0")
    location_score: float = Field(default=1.0, description="Location & work arrangement score 0.0 to 1.0")
    evidence_completeness_score: float = Field(default=1.0, description="Completeness & keyword evidence quality factor")
    job_match_recommendation: str = Field(default="STRONG_MATCH", description="STRONG_MATCH | REQUIRES_REVIEW | REJECTED")
    application_execution_mode: str = Field(default="PREPARE_AND_WAIT", description="AUTO_APPLY | PREPARE_AND_WAIT | BLOCKED")
    recommendation: str = Field(default="STRONG_MATCH", description="Backwards compatibility recommendation string")
    match_rationale: str = Field(..., description="Detailed explanation of match evaluation")


class MatchingEngine:
    """
    Comprehensive Multi-Factor Job Matching Engine.
    Combines hard rule pre-filtering, required vs preferred skill overlap with evidence provenance,
    experience level requirements, education alignment, role title alignment,
    location/work arrangement, and evidence completeness scoring.
    """

    TECH_REGEX = re.compile(
        r'\b(?:Python|JavaScript|TypeScript|Java|C\+\+|Go|Rust|SQL|FastAPI|Django|Flask|React|Vue|Angular|'
        r'Docker|Kubernetes|AWS|GCP|Azure|PostgreSQL|MySQL|MongoDB|Redis|Git|Linux|REST|GraphQL|Kafka|'
        r'Jenkins|CI/CD|Terraform|Ansible|Spark|Hadoop|PyTorch|TensorFlow|OpenCV|Full[-\s]*Stack|Fullstack|'
        r'Backend|Frontend|System[-\s]*Architecture|Distributed[-\s]*Systems|Microservices|'
        r'LLM|LLMs|RAG|NLP|GenAI|Generative\s+AI|LangChain|LangGraph|Copilot|Machine\s+Learning|'
        r'Deep\s+Learning|Data\s+Science|MLOps|Prompt\s+Engineering|HTML5?|CSS3?|pandas|NumPy|'
        r'Scikit[-\s]*learn|Hugging\s*Face|Playwright|Selenium|Vector\s+DB)\b',
        re.IGNORECASE
    )

    TECH_TITLE_HINTS = re.compile(
        r'\b(?:Software|Developer|AI|ML|GenAI|Data|Backend|Frontend|Full[-\s]*Stack|DevOps|'
        r'Cloud|QA|Test|SDET|SRE|Python|Java|Analyst|Programmer|Tech(?:nology)?|Analytics)\b',
        re.IGNORECASE
    )
    NON_SOFTWARE_ENG_REGEX = re.compile(
        r'\b(?:SystemVerilog|Verilog|UVM|OVM|ASIC|RTL\s+Design|Steam\s+Turbine|Gas\s+Turbine|'
        r'HVAC|FileMaker|Machinery\s+Surveillance|Wiper\s+System|SolidWorks|AutoCAD|Creo)\b',
        re.IGNORECASE
    )

    EXP_YEARS_REGEX = re.compile(
        r'(\d+)\+?\s*(?:years|yrs|year|yr)\b[^.\n]{0,60}?\s*experience',
        re.IGNORECASE
    )

    SENIORITY_REGEX = re.compile(
        r'\b(?:Senior|Staff|Principal|Lead|Manager|Director|Head|VP)\b',
        re.IGNORECASE
    )

    @classmethod
    def extract_candidate_skill_evidence(
        cls, candidate_profile: CandidateProfileSchema
    ) -> Dict[str, SkillEvidenceItem]:
        skill_map: Dict[str, SkillEvidenceItem] = {}

        def add_skill(skill_str: str, provenance: str, weight: float, source: str):
            s_clean = skill_str.strip().lower()
            if not s_clean:
                return
            s_norm = s_clean.replace('-', ' ')
            if s_norm not in skill_map or skill_map[s_norm].weight < weight:
                skill_map[s_norm] = SkillEvidenceItem(
                    skill=s_norm,
                    provenance=provenance,
                    weight=weight,
                    source=source
                )
            if s_clean != s_norm and (s_clean not in skill_map or skill_map[s_clean].weight < weight):
                skill_map[s_clean] = SkillEvidenceItem(
                    skill=s_clean,
                    provenance=provenance,
                    weight=weight,
                    source=source
                )

        # 1. Skills Matrix (EXPLICIT_SKILL, weight=1.00)
        matrix = candidate_profile.skills_matrix
        cat_mapping = {
            "languages": matrix.languages,
            "frameworks": matrix.frameworks,
            "databases": matrix.databases,
            "tools": matrix.tools,
            "cloud": matrix.cloud,
            "other": matrix.other,
        }
        for cat_name, cat_list in cat_mapping.items():
            for s in cat_list:
                add_skill(s, "EXPLICIT_SKILL", 1.00, f"skills_matrix.{cat_name}")
                if s.strip().lower().endswith(".js"):
                    base = s.strip().lower()[:-3]
                    add_skill(base, "INFERRED_SKILL", 0.50, f"Inferred from {s}")

        # 2. Work Experience (EXPERIENCE_EVIDENCE, weight=0.90)
        for exp in candidate_profile.work_experience:
            for s in exp.skills:
                add_skill(s, "EXPERIENCE_EVIDENCE", 0.90, f"work_experience skill: {exp.company}")
                if s.strip().lower().endswith(".js"):
                    base = s.strip().lower()[:-3]
                    add_skill(base, "INFERRED_SKILL", 0.50, f"Inferred from {s}")

            exp_text = f"{exp.title} {' '.join(exp.bullets)}"
            for match in cls.TECH_REGEX.finditer(exp_text):
                kw = match.group(0).lower()
                add_skill(kw, "EXPERIENCE_EVIDENCE", 0.90, f"work_experience bullet: {exp.company}")

        # 3. Projects (PROJECT_EVIDENCE, weight=0.75)
        for proj in candidate_profile.projects:
            for s in proj.technologies:
                add_skill(s, "PROJECT_EVIDENCE", 0.75, f"project tech: {proj.name}")
                if s.strip().lower().endswith(".js"):
                    base = s.strip().lower()[:-3]
                    add_skill(base, "INFERRED_SKILL", 0.50, f"Inferred from {s}")

            proj_text = f"{proj.name} {proj.description} {' '.join(proj.bullets)}"
            for match in cls.TECH_REGEX.finditer(proj_text):
                kw = match.group(0).lower()
                add_skill(kw, "PROJECT_EVIDENCE", 0.75, f"project description: {proj.name}")

        # 4. Aliases & Inferred Skills (INFERRED_SKILL, weight=0.50)
        if "postgresql" in skill_map and "postgres" not in skill_map:
            add_skill("postgres", "INFERRED_SKILL", skill_map["postgresql"].weight, "Alias for postgresql")
        elif "postgres" in skill_map and "postgresql" not in skill_map:
            add_skill("postgresql", "INFERRED_SKILL", skill_map["postgres"].weight, "Alias for postgres")

        if any(kw in skill_map for kw in ["python", "node.js", "express.js", "flask", "java", "fastapi"]):
            add_skill("backend", "INFERRED_SKILL", 0.50, "Inferred from backend languages/frameworks")

        if any(kw in skill_map for kw in ["react", "vue", "angular", "html5", "css3"]) and \
           any(kw in skill_map for kw in ["node.js", "express.js", "python", "flask", "java"]):
            add_skill("full stack", "INFERRED_SKILL", 0.50, "Inferred from frontend + backend tech stack")
            add_skill("fullstack", "INFERRED_SKILL", 0.50, "Inferred from frontend + backend tech stack")

        return skill_map

    @classmethod
    def evaluate_job(
        cls,
        job: JobPosting,
        candidate_profile: CandidateProfileSchema,
        candidate_id: str,
        preferences: Optional[JobPreferencesSchema] = None
    ) -> MatchEvaluationResult:
        if preferences is None:
            preferences = JobPreferencesSchema()

        # 1. Hard Rule Pre-Filtering
        pre_result = PreFilterEvaluator.evaluate(job, preferences)
        if not pre_result.is_eligible:
            return MatchEvaluationResult(
                job_id=job.id,
                candidate_id=candidate_id,
                match_score=0.0,
                hard_filter_pass=False,
                rejection_reason=pre_result.rejection_reason,
                job_match_recommendation="REJECTED",
                application_execution_mode="BLOCKED",
                recommendation="REJECTED",
                match_rationale=f"Hard rule filter failed: {pre_result.rejection_reason}"
            )

        # 2. Extract Candidate Skills with Evidence Provenance
        candidate_skill_map = cls.extract_candidate_skill_evidence(candidate_profile)

        # 3. Extract & Categorize Job Requirements (Required vs Preferred Skills)
        raw_desc = job.raw_description or ""
        text_to_search = f"{job.title} {raw_desc}"

        required_text = text_to_search
        preferred_text = ""

        if re.search(r'(?:plus|nice to have|preferred|bonus)', text_to_search, re.IGNORECASE):
            parts = re.split(r'(?:plus|nice to have|preferred|bonus)', text_to_search, flags=re.IGNORECASE)
            required_text = parts[0]
            preferred_text = " ".join(parts[1:])

        required_techs = set(m.group(0).lower().replace('-', ' ') for m in cls.TECH_REGEX.finditer(required_text))
        preferred_techs = set(m.group(0).lower().replace('-', ' ') for m in cls.TECH_REGEX.finditer(preferred_text)) - required_techs

        all_job_techs = required_techs.union(preferred_techs)

        req_matched = []
        req_missing = []
        req_score_sum = 0.0
        skill_evidence_matched: List[SkillEvidenceItem] = []

        for tech in required_techs:
            if tech in candidate_skill_map:
                item = candidate_skill_map[tech]
                req_matched.append(tech.title())
                req_score_sum += item.weight
                if item not in skill_evidence_matched:
                    skill_evidence_matched.append(item)
            else:
                req_missing.append(tech.title())

        pref_matched = []
        pref_score_sum = 0.0
        for tech in preferred_techs:
            if tech in candidate_skill_map:
                item = candidate_skill_map[tech]
                pref_matched.append(tech.title())
                pref_score_sum += item.weight
                if item not in skill_evidence_matched:
                    skill_evidence_matched.append(item)

        skill_overlap = req_matched + pref_matched
        missing_skills = req_missing

        # 4. Skill Overlap & Completeness Score (Weight: 35%)
        if all_job_techs:
            req_score = (req_score_sum / float(len(required_techs))) if required_techs else 1.0
            pref_score = (pref_score_sum / float(len(preferred_techs))) if preferred_techs else 1.0
            raw_skill_score = (req_score * 0.80) + (pref_score * 0.20)

            # Completeness factor caps sparse/single-keyword jobs
            completeness_factor = min(1.0, 0.40 + (len(all_job_techs) * 0.12))
            skill_score = raw_skill_score * completeness_factor
        else:
            if cls.TECH_TITLE_HINTS.search(job.title or ""):
                completeness_factor = 0.35
                skill_score = 0.45
            else:
                completeness_factor = 0.25
                skill_score = 0.15

        # 5. Experience Level Alignment Score (Weight: 30%)
        exp_matches = cls.EXP_YEARS_REGEX.findall(text_to_search)
        required_exp_years = None
        if exp_matches:
            try:
                required_exp_years = max(int(m) for m in exp_matches)
            except Exception:
                required_exp_years = None

        candidate_postgrad_years = 0.0
        for exp in candidate_profile.work_experience:
            if "intern" not in (exp.title or "").lower():
                candidate_postgrad_years += 1.0

        missing_requirements = []
        if cls.NON_SOFTWARE_ENG_REGEX.search(text_to_search):
            completeness_factor = 0.25
            skill_score = min(skill_score, 0.15)
            missing_requirements.append("Domain mismatch: Hardware / Controls / CAD engineering")

        if required_exp_years is not None:
            if candidate_postgrad_years < required_exp_years:
                gap = required_exp_years - candidate_postgrad_years
                if gap >= 5:
                    exp_score = 0.20
                    missing_requirements.append(
                        f"Requires {required_exp_years}+ years experience (candidate has {candidate_postgrad_years:.1f} years post-grad full-time experience)"
                    )
                elif gap >= 3:
                    exp_score = 0.40
                    missing_requirements.append(
                        f"Requires {required_exp_years}+ years experience (candidate has {candidate_postgrad_years:.1f} years experience)"
                    )
                else:
                    exp_score = 0.60
                    missing_requirements.append(
                        f"Requires {required_exp_years}+ years experience (candidate has {candidate_postgrad_years:.1f} years experience)"
                    )
            else:
                exp_score = 1.0
        else:
            title_has_seniority = bool(cls.SENIORITY_REGEX.search(job.title))
            if title_has_seniority and candidate_postgrad_years < 3:
                exp_score = 0.50
                missing_requirements.append(
                    f"Job title '{job.title}' indicates Senior/Staff level; candidate has {candidate_postgrad_years:.1f} years experience"
                )
            else:
                exp_score = 0.85

        # 6. Title Alignment Score (Weight: 15%)
        title_lower = job.title.lower()
        title_score = 0.50
        if preferences and preferences.target_roles:
            for target_role in preferences.target_roles:
                if target_role.lower() in title_lower:
                    title_score = 1.0
                    break
                elif any(word in title_lower for word in target_role.lower().split()):
                    title_score = max(title_score, 0.80)

        seniority_match = cls.SENIORITY_REGEX.search(job.title)
        if seniority_match and candidate_postgrad_years < 2:
            title_score = min(title_score, 0.50)
        if any("Domain mismatch" in r for r in missing_requirements):
            title_score = min(title_score, 0.30)

        # 7. Location & Work Arrangement Score (Weight: 10%)
        loc_score = 0.50
        loc_lower = (job.location or "").lower()
        text_lower = text_to_search.lower()

        is_fully_remote = job.is_remote or ("remote" in loc_lower and "hybrid" not in loc_lower and "office" not in loc_lower)
        is_hybrid_or_onsite = "hybrid" in loc_lower or "hybrid" in text_lower or "in office" in text_lower or "days in the office" in text_lower or (job.location and not job.is_remote)

        cand_city = candidate_profile.personal.address.city.strip() if (candidate_profile.personal and candidate_profile.personal.address and candidate_profile.personal.address.city) else ""
        cand_country = candidate_profile.personal.address.country.strip() if (candidate_profile.personal and candidate_profile.personal.address and candidate_profile.personal.address.country) else ""
        cand_reloc = candidate_profile.standard_answers.willing_to_relocate

        cand_city_known = bool(cand_city and cand_city.upper() != "UNKNOWN")
        cand_country_known = bool(cand_country and cand_country.upper() != "UNKNOWN")
        cand_location_known = cand_city_known or cand_country_known

        pref_locs = [loc.lower() for loc in preferences.preferred_locations] if preferences and preferences.preferred_locations else []

        if is_fully_remote:
            if not cand_location_known:
                loc_score = 0.70
                missing_requirements.append("Job is remote; candidate current location is UNKNOWN")
            elif "us only" in text_lower or "united states" in text_lower or "us remote" in text_lower:
                if cand_country.lower() not in ["us", "usa", "united states"]:
                    loc_score = 0.50
                    missing_requirements.append(f"Job requires US-based remote candidate; candidate location is {cand_country or 'non-US'}")
                else:
                    loc_score = 1.0
            else:
                loc_score = 1.0
        elif is_hybrid_or_onsite:
            job_loc_name = job.location or "Office location"
            if cand_city_known and cand_city.lower() in job_loc_name.lower():
                loc_score = 1.0 if not ("hybrid" in text_lower or "hybrid" in loc_lower) else 0.85
            elif cand_reloc is True or any(pl in job_loc_name.lower() for pl in pref_locs):
                loc_score = 0.85
            elif cand_reloc is False:
                loc_score = 0.00
                cand_loc_str = cand_city if cand_city_known else "UNKNOWN"
                missing_requirements.append(
                    f"Job requires location/hybrid presence in '{job_loc_name}'; candidate location ({cand_loc_str}) does not match and candidate unwilling to relocate"
                )
            else:  # cand_reloc is None / UNKNOWN
                loc_score = 0.50
                cand_loc_str = f"{cand_city}, {cand_country}".strip(", ") if cand_location_known else "UNKNOWN"
                missing_requirements.append(
                    f"Job requires location/hybrid presence in '{job_loc_name}'; candidate current location ({cand_loc_str}) and relocation willingness are UNKNOWN"
                )
        else:
            loc_score = 0.50

        # 8. Education Alignment Score (Weight: 10%)
        edu_score = 1.0
        has_phd_req = bool(re.search(r'\b(?:ph\.?d|doctorate)\b', text_to_search, re.IGNORECASE))
        has_masters_req = bool(re.search(r'\b(?:master\'?s|m\.s\.|m\.tech)\b', text_to_search, re.IGNORECASE))

        cand_degrees = [edu.degree.lower() for edu in candidate_profile.education] if candidate_profile.education else []
        has_phd = any("phd" in d or "doctor" in d for d in cand_degrees)
        has_masters = any("master" in d or "m.s" in d or "m.tech" in d for d in cand_degrees)

        if has_phd_req and not has_phd:
            edu_score = 0.50
            missing_requirements.append("Job requires PhD / Doctorate degree; candidate does not hold a PhD")
        elif has_masters_req and not (has_masters or has_phd):
            edu_score = 0.70
            missing_requirements.append("Job requires Master's degree; candidate holds Bachelor's degree")
        elif not candidate_profile.education:
            edu_score = 0.70

        # 9. Final Multi-Factor Weighted Fit Score
        final_score = round(
            (skill_score * 0.35) +
            (exp_score * 0.30) +
            (title_score * 0.15) +
            (loc_score * 0.10) +
            (edu_score * 0.10),
            2
        )

        auto_apply_thresh = preferences.auto_apply_threshold if preferences else 0.80
        review_thresh = preferences.review_threshold if preferences else 0.60

        if final_score >= auto_apply_thresh and not missing_requirements:
            job_match_rec = "STRONG_MATCH"
            legacy_rec = "ELIGIBLE_FOR_AUTO_APPLY"
        elif final_score >= review_thresh:
            job_match_rec = "REQUIRES_REVIEW"
            legacy_rec = "REQUIRES_REVIEW"
        else:
            job_match_rec = "REJECTED"
            legacy_rec = "REJECTED"

        # application_execution_mode is NEVER AUTO_APPLY purely from match score!
        # AUTO_APPLY requires full safety gate evaluation of form fields, zero HITL items, 100% verified fields, etc.
        app_exec_mode = "BLOCKED" if job_match_rec == "REJECTED" else "PREPARE_AND_WAIT"

        rationale_parts = []
        if req_matched:
            rationale_parts.append(f"Matched required skills: {', '.join(req_matched)}.")
        if pref_matched:
            rationale_parts.append(f"Matched preferred skills: {', '.join(pref_matched)}.")
        if missing_requirements:
            rationale_parts.append(f"Missing requirements: {'; '.join(missing_requirements)}.")
        if missing_skills:
            rationale_parts.append(f"Missing skills: {', '.join(missing_skills)}.")

        rationale_parts.append(
            f"Evaluated scores: Skill={skill_score:.2f} (completeness={completeness_factor:.2f}), "
            f"Exp={exp_score:.2f}, Title={title_score:.2f}, Loc={loc_score:.2f}, Edu={edu_score:.2f} -> Final={final_score:.2f}."
        )

        rationale_text = " ".join(rationale_parts)

        return MatchEvaluationResult(
            job_id=job.id,
            candidate_id=candidate_id,
            match_score=final_score,
            hard_filter_pass=True,
            rejection_reason=None,
            skill_overlap=skill_overlap,
            missing_skills=missing_skills,
            required_skills_matched=req_matched,
            preferred_skills_matched=pref_matched,
            skill_evidence=skill_evidence_matched,
            missing_requirements=missing_requirements,
            experience_required_years=required_exp_years,
            experience_score=exp_score,
            education_score=edu_score,
            title_score=title_score,
            location_score=loc_score,
            evidence_completeness_score=completeness_factor,
            job_match_recommendation=job_match_rec,
            application_execution_mode=app_exec_mode,
            recommendation=legacy_rec,
            match_rationale=rationale_text
        )

    @classmethod
    def evaluate_and_persist(
        cls,
        db: Session,
        job_id: str,
        candidate_id: str,
        preferences: Optional[JobPreferencesSchema] = None
    ) -> MatchEvaluationResult:
        """
        Evaluates a job posting against candidate profile and saves/updates Application state in DB.
        """
        job = db.query(JobPosting).filter(JobPosting.id == job_id).first()
        if not job:
            raise ValueError(f"Job posting '{job_id}' not found")

        candidate_obj = db.query(CandidateProfile).filter(CandidateProfile.id == candidate_id).first()
        if not candidate_obj:
            raise ValueError(f"Candidate profile '{candidate_id}' not found")

        candidate_profile = CandidateProfileSchema(**candidate_obj.profile_json)
        result = cls.evaluate_job(job, candidate_profile, candidate_id, preferences)

        app_status = "MATCHED" if result.hard_filter_pass and result.match_score >= (preferences.review_threshold if preferences else 0.60) else "IGNORED"

        existing_app = db.query(Application).filter(
            Application.job_id == job.id,
            Application.candidate_id == candidate_id
        ).first()

        if existing_app:
            existing_app.status = app_status
            existing_app.match_score = result.match_score
            existing_app.match_rationale = result.model_dump()
        else:
            new_app = Application(
                job_id=job.id,
                candidate_id=candidate_id,
                status=app_status,
                match_score=result.match_score,
                match_rationale=result.model_dump()
            )
            db.add(new_app)

        db.commit()
        return result
