"""
Platform-Change Detector and Degradation Monitor.
Detects changes in ATS portal HTML structures or DOM element schemas,
updates portal capability health scores, and triggers fallback tiers.
"""

from typing import Dict, Any, Optional
from datetime import datetime, timezone
import logging
from sqlalchemy.orm import Session
from career_agent.db.models.portal import PortalCapability

logger = logging.getLogger(__name__)


class PlatformChangeDetector:
    """
    Monitors extraction health per company portal and manages automatic tier fallback.
    """

    def evaluate_portal_health(
        self,
        session: Session,
        company_id: str,
        mapping_rate: float,
        critical_selectors_missing: bool = False,
    ) -> Dict[str, Any]:
        """
        Evaluates portal health metrics and updates capability reliability scores.
        """
        portal = session.query(PortalCapability).filter(PortalCapability.company_id == company_id).first()
        if not portal:
            logger.warning(f"No PortalCapability record found for company {company_id}")
            return {"status": "UNKNOWN", "reliability_score": 1.0, "fallback_triggered": False}

        previous_score = portal.reliability_score
        fallback_triggered = False

        domain_name = portal.company.domain if portal.company else ""
        if mapping_rate < 0.50 or critical_selectors_missing:
            portal.reliability_score = max(0.0, portal.reliability_score - 0.25)
            logger.warning(
                f"Platform degradation detected for portal {domain_name}. "
                f"Score decreased from {previous_score:.2f} to {portal.reliability_score:.2f}."
            )

            if portal.reliability_score < 0.60:
                # Trigger fallback tier
                fallback_triggered = True
                if portal.extraction_tier in ("TIER_1_REST_API", "TIER_2_JSON_LD"):
                    portal.extraction_tier = "TIER_4_PLAYWRIGHT_DOM"
                elif portal.extraction_tier == "TIER_3_HTML":
                    portal.extraction_tier = "TIER_4_PLAYWRIGHT_DOM"
                else:
                    portal.extraction_tier = "TIER_5_AI_ACCESSIBILITY_TREE"

                logger.info(f"Fallback tier activated for {domain_name}: {portal.extraction_tier}")
        else:
            # Gradually restore health score on successful scans
            portal.reliability_score = min(1.0, portal.reliability_score + 0.05)

        portal.last_scan_at = datetime.now(timezone.utc)
        session.commit()

        return {
            "company_id": company_id,
            "domain": domain_name,
            "reliability_score": portal.reliability_score,
            "extraction_tier": portal.extraction_tier,
            "fallback_triggered": fallback_triggered,
        }
