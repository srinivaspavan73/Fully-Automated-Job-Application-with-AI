from typing import Optional, List
from sqlalchemy.orm import Session
from career_agent.db.models import CandidateProfile
from career_agent.schemas.candidate import CandidateProfileCreate, CandidateProfileUpdate, CandidateProfileSchema


class ProfileService:
    """
    CRUD Service for Master Candidate Profiles.
    """

    @staticmethod
    def get_active_profile(db: Session) -> Optional[CandidateProfile]:
        """Fetch active candidate profile."""
        return db.query(CandidateProfile).filter(CandidateProfile.is_active == True).first()

    @staticmethod
    def get_profile_by_id(db: Session, profile_id: str) -> Optional[CandidateProfile]:
        """Fetch candidate profile by ID."""
        return db.query(CandidateProfile).filter(CandidateProfile.id == profile_id).first()

    @staticmethod
    def create_profile(db: Session, profile_data: CandidateProfileCreate) -> CandidateProfile:
        """Create a new candidate profile and set active status."""
        if profile_data.is_active:
            # Deactivate existing active profiles
            db.query(CandidateProfile).update({CandidateProfile.is_active: False})

        new_profile = CandidateProfile(
            is_active=profile_data.is_active,
            profile_json=profile_data.profile.model_dump()
        )
        db.add(new_profile)
        db.commit()
        db.refresh(new_profile)
        return new_profile

    @staticmethod
    def update_profile(db: Session, profile_id: str, update_data: CandidateProfileUpdate) -> Optional[CandidateProfile]:
        """Update an existing candidate profile."""
        profile = db.query(CandidateProfile).filter(CandidateProfile.id == profile_id).first()
        if not profile:
            return None

        if update_data.is_active is not None:
            if update_data.is_active:
                db.query(CandidateProfile).update({CandidateProfile.is_active: False})
            profile.is_active = update_data.is_active

        if update_data.profile is not None:
            profile.profile_json = update_data.profile.model_dump()

        db.commit()
        db.refresh(profile)
        return profile

    @staticmethod
    def list_profiles(db: Session, skip: int = 0, limit: int = 10) -> List[CandidateProfile]:
        """List all candidate profiles."""
        return db.query(CandidateProfile).offset(skip).limit(limit).all()
