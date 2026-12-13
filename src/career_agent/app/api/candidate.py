from typing import List
from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session
from career_agent.db.session import get_db
from career_agent.schemas.candidate import (
    CandidateProfileCreate, CandidateProfileUpdate, CandidateProfileResponse, CandidateProfileSchema
)
from career_agent.services.profile_service import ProfileService

router = APIRouter()


@router.post("/profile", response_model=CandidateProfileResponse, status_code=status.HTTP_201_CREATED)
def create_candidate_profile(data: CandidateProfileCreate, db: Session = Depends(get_db)):
    """Create a new candidate profile and set active status."""
    db_obj = ProfileService.create_profile(db, data)
    return CandidateProfileResponse(
        id=db_obj.id,
        is_active=db_obj.is_active,
        profile=CandidateProfileSchema(**db_obj.profile_json),
        created_at=db_obj.created_at.isoformat(),
        updated_at=db_obj.updated_at.isoformat()
    )


@router.get("/profile/active", response_model=CandidateProfileResponse)
def get_active_candidate_profile(db: Session = Depends(get_db)):
    """Fetch active candidate master profile."""
    db_obj = ProfileService.get_active_profile(db)
    if not db_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="No active candidate profile found")
    return CandidateProfileResponse(
        id=db_obj.id,
        is_active=db_obj.is_active,
        profile=CandidateProfileSchema(**db_obj.profile_json),
        created_at=db_obj.created_at.isoformat(),
        updated_at=db_obj.updated_at.isoformat()
    )


@router.get("/profile/{profile_id}", response_model=CandidateProfileResponse)
def get_candidate_profile(profile_id: str, db: Session = Depends(get_db)):
    """Fetch profile by ID."""
    db_obj = ProfileService.get_profile_by_id(db, profile_id)
    if not db_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Candidate profile '{profile_id}' not found")
    return CandidateProfileResponse(
        id=db_obj.id,
        is_active=db_obj.is_active,
        profile=CandidateProfileSchema(**db_obj.profile_json),
        created_at=db_obj.created_at.isoformat(),
        updated_at=db_obj.updated_at.isoformat()
    )


@router.put("/profile/{profile_id}", response_model=CandidateProfileResponse)
def update_candidate_profile(profile_id: str, data: CandidateProfileUpdate, db: Session = Depends(get_db)):
    """Update an existing candidate profile."""
    db_obj = ProfileService.update_profile(db, profile_id, data)
    if not db_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Candidate profile '{profile_id}' not found")
    return CandidateProfileResponse(
        id=db_obj.id,
        is_active=db_obj.is_active,
        profile=CandidateProfileSchema(**db_obj.profile_json),
        created_at=db_obj.created_at.isoformat(),
        updated_at=db_obj.updated_at.isoformat()
    )


@router.get("/profiles", response_model=List[CandidateProfileResponse])
def list_candidate_profiles(skip: int = 0, limit: int = 10, db: Session = Depends(get_db)):
    """List all candidate profiles."""
    profiles = ProfileService.list_profiles(db, skip=skip, limit=limit)
    return [
        CandidateProfileResponse(
            id=p.id,
            is_active=p.is_active,
            profile=CandidateProfileSchema(**p.profile_json),
            created_at=p.created_at.isoformat(),
            updated_at=p.updated_at.isoformat()
        )
        for p in profiles
    ]
