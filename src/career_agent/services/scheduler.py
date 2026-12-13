from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.interval import IntervalTrigger
from career_agent.core.logging import logger
from career_agent.db.session import SessionLocal
from career_agent.services.job_discovery import JobDiscoveryService

scheduler = AsyncIOScheduler()


async def scheduled_discovery_job():
    """
    Background periodic job triggered by AsyncIOScheduler.
    Executes job discovery across all active company career portals.
    """
    logger.info("Starting scheduled periodic career portal discovery scan...")
    db = SessionLocal()
    try:
        results = await JobDiscoveryService.scan_all_portals(db)
        total_new = sum(r.new_jobs_count for r in results)
        total_scanned = len(results)
        logger.info(f"Scheduled discovery scan completed: Scanned {total_scanned} portals, found {total_new} new jobs.")
    except Exception as e:
        logger.error(f"Error in scheduled discovery scan: {str(e)}")
    finally:
        db.close()


def start_scheduler():
    """Start background scheduler if not already running."""
    if not scheduler.running:
        # Run scan every 12 hours
        scheduler.add_job(
            scheduled_discovery_job,
            trigger=IntervalTrigger(hours=12),
            id="career_portal_discovery",
            name="Periodic Job Discovery Scan",
            replace_existing=True
        )
        scheduler.start()
        logger.info("AsyncIOScheduler started (Scanning every 12 hours)")


def stop_scheduler():
    """Shutdown background scheduler."""
    if scheduler.running:
        scheduler.shutdown(wait=False)
        logger.info("AsyncIOScheduler shut down.")
