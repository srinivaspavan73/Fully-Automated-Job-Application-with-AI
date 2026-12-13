"""
Automation REST API Router.
Exposes endpoints for form filling, application status tracking, and HITL intervention resolution.
"""

from typing import Dict, Any, Optional
from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.session import get_db
from career_agent.services.application_automation import ApplicationAutomationService

router = APIRouter(prefix="/api/v1/automation", tags=["Automation"])


class FormAutomationRequest(BaseModel):
    application_id: str = Field(..., description="UUID of application record to automate")
    auto_submit: bool = Field(False, description="Whether to perform autonomous submission if all safety checks pass")


class HITLResolutionRequest(BaseModel):
    user_decision: str = Field(..., description="Human decision (APPROVED, REJECTED, SUBMIT, CANCEL)")
    updated_answers: Optional[Dict[str, Any]] = Field(None, description="Optional updated form answers")


@router.post("/fill", status_code=status.HTTP_200_OK)
async def fill_application_form(
    request: FormAutomationRequest,
    db: Session = Depends(get_db),
):
    """
    Triggers automated form inspection, semantic mapping, auto-filling, and safety policy check.
    """
    service = ApplicationAutomationService()
    try:
        result = await service.automate_application(
            session=db,
            application_id=request.application_id,
            auto_submit=request.auto_submit,
        )
        return result
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Automation failed: {e}")


@router.get("/{application_id}/status")
def get_automation_status(
    application_id: str,
    db: Session = Depends(get_db),
):
    """
    Retrieves current automation status, form answers, and active HITL interventions for an application.
    """
    from career_agent.db.models.application import Application
    from career_agent.db.models.hitl import HITLIntervention

    app = db.query(Application).filter(Application.id == application_id).first()
    if not app:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"Application {application_id} not found")

    interventions = (
        db.query(HITLIntervention)
        .filter(HITLIntervention.application_id == application_id)
        .all()
    )

    return {
        "application_id": app.id,
        "job_id": app.job_id,
        "candidate_id": app.candidate_id,
        "status": app.status,
        "match_score": app.match_score,
        "generated_resume_id": app.generated_resume_id,
        "form_answers": app.form_answers_json,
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
    }


@router.post("/interventions/{intervention_id}/resolve", status_code=status.HTTP_200_OK)
def resolve_hitl_intervention(
    intervention_id: str,
    request: HITLResolutionRequest,
    db: Session = Depends(get_db),
):
    """
    Resolves an active HITL intervention with user feedback and updates application status.
    """
    service = ApplicationAutomationService()
    try:
        result = service.resolve_hitl_intervention(
            session=db,
            intervention_id=intervention_id,
            user_decision=request.user_decision,
            updated_answers=request.updated_answers,
        )
        return result
    except ValueError as ve:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(ve))
    except Exception as e:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=f"Resolution failed: {e}")
