import os
from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import FileResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.db.models import GeneratedResume, Application
from career_agent.services.resume_generator import ResumeGeneratorService

router = APIRouter()


class ResumeResponse(BaseModel):
    id: str
    application_id: str
    provenance_verified: bool
    pdf_blob_path: str
    typst_source: str
    resume_content_json: Dict[str, Any]
    created_at: str


@router.post("/generate/{application_id}", response_model=ResumeResponse, status_code=status.HTTP_201_CREATED)
def generate_application_resume(application_id: str, db: Session = Depends(get_db)):
    """
    Generate a tailored job-specific resume PDF with 100% claim-level provenance verification.
    """
    try:
        db_obj = ResumeGeneratorService.generate_for_application(db, application_id)
        return ResumeResponse(
            id=db_obj.id,
            application_id=db_obj.application_id,
            provenance_verified=db_obj.provenance_verified,
            pdf_blob_path=db_obj.pdf_blob_path,
            typst_source=db_obj.typst_source,
            resume_content_json=db_obj.resume_content_json,
            created_at=db_obj.created_at.isoformat()
        )
    except ValueError as e:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(e))


@router.get("/{resume_id}", response_model=ResumeResponse)
def get_resume_metadata(resume_id: str, db: Session = Depends(get_db)):
    """
    Retrieve generated resume metadata, provenance status, and Typst source.
    """
    db_obj = db.query(GeneratedResume).filter(GeneratedResume.id == resume_id).first()
    if not db_obj:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Generated resume '{resume_id}' not found")

    return ResumeResponse(
        id=db_obj.id,
        application_id=db_obj.application_id,
        provenance_verified=db_obj.provenance_verified,
        pdf_blob_path=db_obj.pdf_blob_path,
        typst_source=db_obj.typst_source,
        resume_content_json=db_obj.resume_content_json,
        created_at=db_obj.created_at.isoformat()
    )


@router.get("/{resume_id}/pdf")
def download_resume_pdf(resume_id: str, db: Session = Depends(get_db)):
    """
    Download or view the compiled PDF binary file for a generated resume.
    """
    db_obj = db.query(GeneratedResume).filter(GeneratedResume.id == resume_id).first()
    if not db_obj or not os.path.exists(db_obj.pdf_blob_path):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Resume PDF file for '{resume_id}' not found on disk")

    filename = os.path.basename(db_obj.pdf_blob_path)
    return FileResponse(
        path=db_obj.pdf_blob_path,
        media_type="application/pdf",
        filename=filename
    )
