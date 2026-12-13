from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.db.models import JobPosting, CandidateProfile, Application, Company
from career_agent.schemas.preferences import JobPreferencesSchema
from career_agent.services.profile_service import ProfileService
from career_agent.services.matching.matching_engine import MatchingEngine, MatchEvaluationResult

router = APIRouter()

# In-memory preferences store for local MVP (can be saved to CandidateProfile JSON in future)
_current_preferences = JobPreferencesSchema()


class ApplicationSummaryResponse(BaseModel):
    application_id: str
    job_id: str
    job_title: str
    company_name: str
    location: Optional[str] = None
    is_remote: bool
    status: str
    match_score: float
    recommendation: Optional[str] = None
    match_rationale: Optional[str] = None
    created_at: str


@router.get("/preferences", response_model=JobPreferencesSchema)
def get_job_preferences():
    """Retrieve current job preferences and matching thresholds."""
    return _current_preferences


@router.put("/preferences", response_model=JobPreferencesSchema)
def update_job_preferences(prefs: JobPreferencesSchema):
    """Update user job preferences and matching thresholds."""
    global _current_preferences
    _current_preferences = prefs
    return _current_preferences


@router.post("/evaluate-job/{job_id}", response_model=MatchEvaluationResult)
def evaluate_single_job(job_id: str, db: Session = Depends(get_db)):
    """
    Evaluate a specific job posting against the active candidate master profile and preferences.
    Saves/updates the Application record in the database.
    """
    active_profile = ProfileService.get_active_profile(db)
    if not active_profile:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active candidate profile found. Please create an active candidate profile first."
        )

    effective_prefs = _current_preferences
    if not effective_prefs.required_country and isinstance(active_profile.profile_json, dict):
        prof_prefs = active_profile.profile_json.get("job_preferences", {})
        if isinstance(prof_prefs, dict) and prof_prefs.get("required_country"):
            effective_prefs = _current_preferences.model_copy(
                update={
                    "required_country": prof_prefs.get("required_country"),
                    "remote_preference": prof_prefs.get("remote_preference", _current_preferences.remote_preference),
                }
            )

    try:
        result = MatchingEngine.evaluate_and_persist(
            db=db,
            job_id=job_id,
            candidate_id=active_profile.id,
            preferences=effective_prefs
        )
        return result
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(e))


@router.post("/evaluate-all", response_model=List[MatchEvaluationResult])
def evaluate_all_jobs(db: Session = Depends(get_db)):
    """
    Evaluates all open job postings in the database against the active candidate profile.
    """
    active_profile = ProfileService.get_active_profile(db)
    if not active_profile:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No active candidate profile found. Please create an active candidate profile first."
        )

    effective_prefs = _current_preferences
    if not effective_prefs.required_country and isinstance(active_profile.profile_json, dict):
        prof_prefs = active_profile.profile_json.get("job_preferences", {})
        if isinstance(prof_prefs, dict) and prof_prefs.get("required_country"):
            effective_prefs = _current_preferences.model_copy(
                update={
                    "required_country": prof_prefs.get("required_country"),
                    "remote_preference": prof_prefs.get("remote_preference", _current_preferences.remote_preference),
                }
            )

    open_jobs = db.query(JobPosting).filter(JobPosting.status == "OPEN").all()
    results = []
    for job in open_jobs:
        res = MatchingEngine.evaluate_and_persist(
            db=db,
            job_id=job.id,
            candidate_id=active_profile.id,
            preferences=effective_prefs
        )
        results.append(res)

    return results


@router.get("/applications", response_model=List[ApplicationSummaryResponse])
def list_applications(
    status_filter: Optional[str] = Query(None, description="MATCHED | IGNORED | PREPARING | SUBMITTED"),
    min_score: Optional[float] = Query(None, description="Minimum match score (0.0 - 1.0)"),
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """
    List candidate applications with match rationale and company details.
    """
    query = db.query(Application)

    if status_filter:
        query = query.filter(Application.status == status_filter.upper())
    if min_score is not None:
        query = query.filter(Application.match_score >= min_score)

    apps = query.order_by(Application.match_score.desc()).offset(skip).limit(limit).all()

    response = []
    for app in apps:
        job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
        co = db.query(Company).filter(Company.id == job.company_id).first() if job else None

        rationale_dict = app.match_rationale if isinstance(app.match_rationale, dict) else {}
        response.append(
            ApplicationSummaryResponse(
                application_id=app.id,
                job_id=app.job_id,
                job_title=job.title if job else "Unknown",
                company_name=co.name if co else "Unknown",
                location=job.location if job else None,
                is_remote=job.is_remote if job else False,
                status=app.status,
                match_score=app.match_score,
                recommendation=rationale_dict.get("recommendation"),
                match_rationale=rationale_dict.get("match_rationale"),
                created_at=app.created_at.isoformat()
            )
        )
    return response
