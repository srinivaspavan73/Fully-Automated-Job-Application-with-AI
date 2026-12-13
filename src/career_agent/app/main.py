from fastapi import FastAPI
from career_agent.core.config import settings
from career_agent.core.logging import logger
from career_agent.db.session import engine
from career_agent.db.models import Base
from career_agent.app.api.health import router as health_router
from career_agent.app.api.candidate import router as candidate_router
from career_agent.app.api.company import router as company_router
from career_agent.app.api.job_discovery import router as discovery_router
from career_agent.app.api.matching import router as matching_router
from career_agent.app.api.resume import router as resume_router
from career_agent.app.api.form_agent import router as automation_router
from career_agent.app.api.hitl import router as hitl_router
from career_agent.app.api.applications import router as applications_router


def create_app() -> FastAPI:
    """
    FastAPI Application Factory.
    Initializes database tables (local SQLite dev mode) and registers routes.
    """
    logger.info(f"Initializing {settings.PROJECT_NAME} in [{settings.ENV}] mode...")

    # Auto-create tables in local SQLite development mode
    if settings.DATABASE_URL.startswith("sqlite"):
        logger.info("Local SQLite detected: Ensuring all core tables exist...")
        Base.metadata.create_all(bind=engine)

    app = FastAPI(
        title=settings.PROJECT_NAME,
        description="Autonomous AI Career & Job Application Agent REST API",
        version="0.1.0",
        debug=settings.DEBUG,
    )

    # Register API Routers
    app.include_router(health_router, prefix="/api/v1", tags=["Health"])
    app.include_router(candidate_router, prefix="/api/v1/candidate", tags=["Candidate Profile"])
    app.include_router(company_router, prefix="/api/v1/company", tags=["Company Management"])
    app.include_router(discovery_router, prefix="/api/v1/discovery", tags=["Job Discovery Engine"])
    app.include_router(matching_router, prefix="/api/v1/matching", tags=["Job Matching Engine"])
    app.include_router(resume_router, prefix="/api/v1/resume", tags=["Resume Tailoring Pipeline"])
    app.include_router(automation_router)
    app.include_router(hitl_router)
    app.include_router(applications_router)

    @app.get("/")
    def root():
        return {
            "message": f"Welcome to {settings.PROJECT_NAME}",
            "docs": "/docs",
            "health": "/api/v1/health"
        }

    return app


app = create_app()
