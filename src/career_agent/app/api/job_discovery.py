from typing import List, Optional, Dict, Any
from fastapi import APIRouter, Depends, HTTPException, Query, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.db.models import JobPosting, Company
from career_agent.services.job_discovery import JobDiscoveryService, ScanSummaryResult

router = APIRouter()


class JobPostingResponse(BaseModel):
    id: str
    company_id: str
    company_name: str
    ats_job_id: Optional[str] = None
    title: str
    normalized_title: str
    job_url: str
    apply_url: str
    location: Optional[str] = None
    is_remote: bool
    status: str
    first_seen_at: str
    last_seen_at: str
    raw_description: Optional[str] = None


@router.post("/scan-company/{company_id}", response_model=ScanSummaryResult)
async def scan_company_portal(company_id: str, db: Session = Depends(get_db)):
    """
    Trigger on-demand 5-Tier Job Discovery scan for a single company portal.
    """
    result = await JobDiscoveryService.scan_company_portal(db, company_id)
    if "Company not found" in result.errors:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Company '{company_id}' not found")
    return result


@router.post("/scan-all", response_model=List[ScanSummaryResult])
async def scan_all_portals(db: Session = Depends(get_db)):
    """
    Trigger on-demand discovery scan across all active target company portals.
    """
    results = await JobDiscoveryService.scan_all_portals(db)
    return results


@router.get("/jobs", response_model=List[JobPostingResponse])
def list_discovered_jobs(
    company_id: Optional[str] = Query(None, description="Filter by company ID"),
    status: Optional[str] = Query(None, description="OPEN | CLOSED | UPDATED"),
    is_remote: Optional[bool] = Query(None, description="Filter remote positions"),
    skip: int = 0,
    limit: int = 50,
    db: Session = Depends(get_db)
):
    """
    Query discovered job postings with company, remote, and status filters.
    """
    query = db.query(JobPosting)

    if company_id:
        query = query.filter(JobPosting.company_id == company_id)
    if status:
        query = query.filter(JobPosting.status == status.upper())
    if is_remote is not None:
        query = query.filter(JobPosting.is_remote == is_remote)

    jobs = query.order_by(JobPosting.first_seen_at.desc()).offset(skip).limit(limit).all()

    response = []
    for job in jobs:
        co = db.query(Company).filter(Company.id == job.company_id).first()
        response.append(
            JobPostingResponse(
                id=job.id,
                company_id=job.company_id,
                company_name=co.name if co else "Unknown",
                ats_job_id=job.ats_job_id,
                title=job.title,
                normalized_title=job.normalized_title,
                job_url=job.job_url,
                apply_url=job.apply_url,
                location=job.location,
                is_remote=job.is_remote,
                status=job.status,
                first_seen_at=job.first_seen_at.isoformat(),
                last_seen_at=job.last_seen_at.isoformat(),
                raw_description=job.raw_description
            )
        )
    return response


@router.get("/jobs/{job_id}", response_model=JobPostingResponse)
def get_job_details(job_id: str, db: Session = Depends(get_db)):
    """
    Retrieve specific job posting details.
    """
    job = db.query(JobPosting).filter(JobPosting.id == job_id).first()
    if not job:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Job posting '{job_id}' not found")

    co = db.query(Company).filter(Company.id == job.company_id).first()
    return JobPostingResponse(
        id=job.id,
        company_id=job.company_id,
        company_name=co.name if co else "Unknown",
        ats_job_id=job.ats_job_id,
        title=job.title,
        normalized_title=job.normalized_title,
        job_url=job.job_url,
        apply_url=job.apply_url,
        location=job.location,
        is_remote=job.is_remote,
        status=job.status,
        first_seen_at=job.first_seen_at.isoformat(),
        last_seen_at=job.last_seen_at.isoformat(),
        raw_description=job.raw_description
    )
