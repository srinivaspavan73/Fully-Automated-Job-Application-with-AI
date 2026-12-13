"""
HITL (Human-In-The-Loop) Management REST API Router.
Exposes endpoints for listing pending interventions, viewing details, and responding to paused application forms.
"""

from typing import List, Dict, Any, Optional
from datetime import datetime, timezone
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.db.models.hitl import HITLIntervention
from career_agent.db.models.application import Application
from career_agent.db.models.job import JobPosting
from career_agent.db.models.company import Company
from career_agent.db.models.audit import AuditLog
from career_agent.services.events import event_broadcaster

router = APIRouter(prefix="/api/v1/hitl", tags=["Human In The Loop"])


class HITLResponsePayload(BaseModel):
    user_decision: str = Field(..., description="Decision: APPROVED, REJECTED, SUBMIT, CANCEL")
    updated_answers: Optional[Dict[str, Any]] = Field(None, description="Optional overrides for form answers")
    notes: Optional[str] = Field(None, description="Optional user notes")


@router.get("/pending", status_code=status.HTTP_200_OK)
def list_pending_hitl_interventions(db: Session = Depends(get_db)):
    """
    Lists all pending (unresolved) HITL interventions awaiting user decision.
    """
    interventions = (
        db.query(HITLIntervention)
        .filter(HITLIntervention.resolved_at.is_(None))
        .order_by(HITLIntervention.created_at.desc())
        .all()
    )

    results = []
    for item in interventions:
        app = db.query(Application).filter(Application.id == item.application_id).first()
        job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first() if app else None
        company = db.query(Company).filter(Company.id == job.company_id).first() if job else None

        results.append({
            "intervention_id": item.id,
            "application_id": item.application_id,
            "reason": item.reason,
            "context": item.context_json,
            "created_at": item.created_at.isoformat(),
            "job": {
                "id": job.id if job else None,
                "title": job.title if job else None,
                "company_name": company.name if company else None,
                "location": job.location if job else None,
                "apply_url": job.apply_url if job else None,
            } if job else None,
        })

    return {"count": len(results), "interventions": results}


@router.get("/{intervention_id}", status_code=status.HTTP_200_OK)
def get_hitl_intervention_detail(intervention_id: str, db: Session = Depends(get_db)):
    """
    Retrieves complete detail of a specific HITL intervention record.
    """
    item = db.query(HITLIntervention).filter(HITLIntervention.id == intervention_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"HITL intervention {intervention_id} not found")

    app = db.query(Application).filter(Application.id == item.application_id).first()
    job = db.query(JobPosting).filter(JobPosting.id == app.job_id).first() if app else None
    company = db.query(Company).filter(Company.id == job.company_id).first() if job else None

    return {
        "intervention_id": item.id,
        "application_id": item.application_id,
        "reason": item.reason,
        "context": item.context_json,
        "user_decision": item.user_decision,
        "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        "created_at": item.created_at.isoformat(),
        "job_details": {
            "title": job.title if job else None,
            "company": company.name if company else None,
            "apply_url": job.apply_url if job else None,
        } if job else None,
        "application_status": app.status if app else None,
    }


@router.post("/{intervention_id}/respond", status_code=status.HTTP_200_OK)
async def respond_to_hitl_intervention(
    intervention_id: str,
    payload: HITLResponsePayload,
    db: Session = Depends(get_db),
):
    """
    Submits user resolution decision for a pending HITL intervention and resumes application state machine.
    """
    item = db.query(HITLIntervention).filter(HITLIntervention.id == intervention_id).first()
    if not item:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"HITL intervention {intervention_id} not found")

    if item.resolved_at is not None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Intervention has already been resolved")

    app = db.query(Application).filter(Application.id == item.application_id).first()
    if not app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Associated application not found")

    # Update intervention state
    item.user_decision = payload.user_decision
    item.resolved_at = datetime.now(timezone.utc)

    # Apply updated answers if provided
    if payload.updated_answers:
        answers = dict(app.form_answers_json) if app.form_answers_json else {}
        answers["human_override_answers"] = payload.updated_answers
        app.form_answers_json = answers

    # Transition application status based on user decision
    decision_upper = payload.user_decision.upper()
    if decision_upper in ("APPROVED", "SUBMIT"):
        app.status = "READY_TO_SUBMIT"
    elif decision_upper in ("REJECTED", "CANCEL"):
        app.status = "CANCELLED"
    else:
        app.status = "READY_TO_SUBMIT"

    # Add audit log
    audit = AuditLog(
        application_id=app.id,
        action="HITL_DECISION_SUBMITTED",
        details_json={
            "intervention_id": item.id,
            "decision": payload.user_decision,
            "notes": payload.notes,
            "new_status": app.status,
        },
    )
    db.add(audit)
    db.commit()

    # Broadcast real-time SSE event
    await event_broadcaster.broadcast(
        event_type="hitl_resolved",
        payload={
            "intervention_id": item.id,
            "application_id": app.id,
            "user_decision": payload.user_decision,
            "new_status": app.status,
            "resolved_at": item.resolved_at.isoformat(),
        },
    )

    return {
        "intervention_id": item.id,
        "application_id": app.id,
        "user_decision": payload.user_decision,
        "application_status": app.status,
        "resolved_at": item.resolved_at.isoformat(),
    }
