from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.db.models import Company, PortalCapability
from career_agent.services.company_import import CompanyImportService, ImportSummaryResult
from career_agent.services.ats_detector import ATSDetector, ATSDetectionResult

router = APIRouter()


class CompanyResponse(BaseModel):
    id: str
    name: str
    domain: str
    website_url: Optional[str]
    career_page_url: str
    created_at: str
    ats_platform: Optional[str] = None
    extraction_tier: Optional[str] = None
    reliability_score: Optional[float] = None


class DetectATSRequest(BaseModel):
    career_url: str = Field(..., description="Target career page URL")


@router.post("/import-csv", response_model=ImportSummaryResult, status_code=status.HTTP_201_CREATED)
async def import_companies_csv(
    file: Optional[UploadFile] = File(None),
    csv_text: Optional[str] = Form(None),
    db: Session = Depends(get_db)
):
    """
    Import company dataset from CSV file upload or raw CSV text payload.
    Automatically normalizes URLs, extracts domains, resolves duplicates, and seeds Portal Capabilities.
    """
    content = ""
    if file:
        file_bytes = await file.read()
        content = file_bytes.decode("utf-8")
    elif csv_text:
        content = csv_text
    else:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Must provide either a CSV file upload or 'csv_text' form payload"
        )

    summary = CompanyImportService.import_from_csv(db, content)
    return summary


@router.post("/detect-ats", response_model=ATSDetectionResult)
async def detect_ats_platform(payload: DetectATSRequest):
    """
    Run automated ATS platform detection on a career portal URL.
    """
    result = await ATSDetector.detect_from_html(payload.career_url)
    return result


@router.get("/list", response_model=List[CompanyResponse])
def list_companies(
    skip: int = 0,
    limit: int = 50,
    ats_filter: Optional[str] = None,
    db: Session = Depends(get_db)
):
    """
    List monitored companies with ATS platform information.
    """
    query = db.query(Company)
    if ats_filter:
        query = query.join(PortalCapability).filter(PortalCapability.ats_platform == ats_filter.upper())

    companies = query.offset(skip).limit(limit).all()

    response = []
    for co in companies:
        cap = db.query(PortalCapability).filter(PortalCapability.company_id == co.id).first()
        response.append(
            CompanyResponse(
                id=co.id,
                name=co.name,
                domain=co.domain,
                website_url=co.website_url,
                career_page_url=co.career_page_url,
                created_at=co.created_at.isoformat(),
                ats_platform=cap.ats_platform if cap else "UNKNOWN",
                extraction_tier=cap.extraction_tier if cap else "TIER_3_HTML",
                reliability_score=cap.reliability_score if cap else 1.0
            )
        )
    return response


@router.get("/{company_id}", response_model=CompanyResponse)
def get_company_details(company_id: str, db: Session = Depends(get_db)):
    """
    Fetch company details and capability record.
    """
    co = db.query(Company).filter(Company.id == company_id).first()
    if not co:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Company '{company_id}' not found")

    cap = db.query(PortalCapability).filter(PortalCapability.company_id == co.id).first()
    return CompanyResponse(
        id=co.id,
        name=co.name,
        domain=co.domain,
        website_url=co.website_url,
        career_page_url=co.career_page_url,
        created_at=co.created_at.isoformat(),
        ats_platform=cap.ats_platform if cap else "UNKNOWN",
        extraction_tier=cap.extraction_tier if cap else "TIER_3_HTML",
        reliability_score=cap.reliability_score if cap else 1.0
    )
