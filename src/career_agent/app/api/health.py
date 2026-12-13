from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session
from sqlalchemy import text
from career_agent.db.session import get_db
from career_agent.core.config import settings

router = APIRouter()


@router.get("/health", status_code=200)
def health_check(db: Session = Depends(get_db)):
    """
    Application & Database Health Check Endpoint.
    Verifies that the API server is responsive and SQLite database connectivity is healthy.
    """
    db_status = "ok"
    try:
        db.execute(text("SELECT 1"))
    except Exception as e:
        db_status = f"unhealthy: {str(e)}"

    return {
        "status": "healthy" if db_status == "ok" else "degraded",
        "project": settings.PROJECT_NAME,
        "environment": settings.ENV,
        "database": db_status
    }
