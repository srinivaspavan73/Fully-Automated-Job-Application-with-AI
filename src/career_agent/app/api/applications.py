"""
Application Tracker REST API Router and Real-time SSE Stream Endpoint.
Exposes endpoints for tracking job applications, viewing detailed audit trails,
and subscribing to real-time event notifications.
"""

from typing import List, Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from sqlalchemy import func

from career_agent.db.session import get_db
from career_agent.db.models.application import Application
from career_agent.db.models.job import JobPosting
from career_agent.db.models.company import Company
from career_agent.db.models.resume import GeneratedResume
from career_agent.db.models.hitl import HITLIntervention
from career_agent.db.models.audit import AuditLog
from career_agent.services.events import event_broadcaster

router = APIRouter(prefix="/api/v1/applications", tags=["Application Tracker"])


@router.get("", status_code=status.HTTP_200_OK)
def list_applications(
    status_filter: Optional[str] = Query(None, alias="status", description="Filter by application status"),
    min_match_score: Optional[float] = Query(None, description="Minimum match score threshold (0.0 - 1.0)"),
    limit: int = Query(50, ge=1, le=500),
    offset: int = Query(0, ge=0),
    db: Session = Depends(get_db),
):
    """
    Lists applications with filtering, pagination, and status summaries for the dashboard.
    """
    query = db.query(Application)

    if status_filter:
        query = query.filter(Application.status == status_filter.upper())
    if min_match_score is not None:
        query = query.filter(Application.match_score >= min_match_score)

    total_count = query.count()
    applications = query.order_by(Application.created_at.desc()).offset(offset).limit(limit).all()

    # Collect status counts
    status_counts_raw = (
        db.query(Application.status, func.count(Application.id))
        .group_by(Application.status)
        .all()
    )
    status_summary = {st: count for st, count in status_counts_raw}

    items = []
    for app in applications:
        job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
        company = db.query(Company).filter(Company.id == job.company_id).first() if job else None

        items.append({
            "id": app.id,
            "job_id": app.job_id,
            "status": app.status,
            "match_score": app.match_score,
            "current_step": app.current_step,
            "generated_resume_id": app.generated_resume_id,
            "submitted_at": app.submitted_at.isoformat() if app.submitted_at else None,
            "created_at": app.created_at.isoformat(),
            "job": {
                "title": job.title if job else None,
                "location": job.location if job else None,
                "is_remote": job.is_remote if job else False,
                "company_name": company.name if company else None,
                "company_domain": company.domain if company else None,
                "apply_url": job.apply_url if job else None,
            } if job else None,
        })

    return {
        "total": total_count,
        "limit": limit,
        "offset": offset,
        "status_summary": status_summary,
        "applications": items,
    }


@router.get("/{application_id}", status_code=status.HTTP_200_OK)
def get_application_detail(application_id: str, db: Session = Depends(get_db)):
    """
    Retrieves full details for a single application including audit history, resume info, and HITL state.
    """
    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Application {application_id} not found")

    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first()
    company = db.query(Company).filter(Company.id == job.company_id).first() if job else None

    # Fetch resume details
    resume = None
    if app.generated_resume_id:
        gen_res = db.query(GeneratedResume).filter(GeneratedResume.id == app.generated_resume_id).first()
        if gen_res:
            resume = {
                "id": gen_res.id,
                "pdf_path": gen_res.pdf_blob_path,
                "provenance_verified": gen_res.provenance_verified,
                "created_at": gen_res.created_at.isoformat(),
            }

    # Fetch HITL interventions
    interventions = (
        db.query(HITLIntervention)
        .filter(HITLIntervention.application_id == application_id)
        .order_by(HITLIntervention.created_at.desc())
        .all()
    )

    # Fetch audit logs
    audit_logs = (
        db.query(AuditLog)
        .filter(AuditLog.application_id == application_id)
        .order_by(AuditLog.timestamp.desc())
        .all()
    )

    return {
        "id": app.id,
        "status": app.status,
        "match_score": app.match_score,
        "match_rationale": app.match_rationale,
        "current_step": app.current_step,
        "form_answers": app.form_answers_json,
        "submitted_at": app.submitted_at.isoformat() if app.submitted_at else None,
        "created_at": app.created_at.isoformat(),
        "job": {
            "id": job.id if job else None,
            "title": job.title if job else None,
            "location": job.location if job else None,
            "is_remote": job.is_remote if job else False,
            "raw_description": job.raw_description if job else None,
            "company_name": company.name if company else None,
            "company_domain": company.domain if company else None,
            "career_page_url": company.career_page_url if company else None,
            "apply_url": job.apply_url if job else None,
        } if job else None,
        "resume": resume,
        "hitl_interventions": [
            {
                "id": i.id,
                "reason": i.reason,
                "context": i.context_json,
                "user_decision": i.user_decision,
                "resolved_at": i.resolved_at.isoformat() if i.resolved_at else None,
                "created_at": i.created_at.isoformat(),
            }
            for i in interventions
        ],
        "audit_logs": [
            {
                "id": log.id,
                "action": log.action,
                "details": log.details_json,
                "timestamp": log.timestamp.isoformat(),
            }
            for log in audit_logs
        ],
    }


@router.get("/stream/events")
async def stream_dashboard_events():
    """
    Server-Sent Events (SSE) stream endpoint for real-time dashboard updates.
    """
    return StreamingResponse(
        event_broadcaster.subscribe(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
