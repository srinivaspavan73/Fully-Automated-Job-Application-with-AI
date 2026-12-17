import re
from typing import Dict, Any, Optional
import httpx
from pydantic import BaseModel, Field


class ATSDetectionResult(BaseModel):
    ats_platform: str = Field(..., description="GREENHOUSE | LEVER | ASHBY | SMARTRECRUITERS | WORKDAY | TALEO | WORKABLE | CUSTOM")
    extraction_tier: str = Field(..., description="TIER_1_REST_API | TIER_2_JSONLD | TIER_3_HTML | TIER_4_BROWSER")
    board_token: Optional[str] = Field(None, description="Extracted board token or identifier for direct API queries")
    confidence: float = Field(default=1.0, description="Detection confidence score (0.0 - 1.0)")


class ATSDetector:
    """
    Automatic ATS Platform Classifier & Extraction Router.
    Identifies ATS technology from career URLs and HTML signatures.
    """

    # URL Pattern Rules for instant Tier 1 / Tier 2 classification
    PATTERNS = [
        # Greenhouse
        (re.compile(r'boards\.greenhouse\.io/([^/?#]+)', re.IGNORECASE), "GREENHOUSE", "TIER_1_REST_API", 1),
        (re.compile(r'greenhouse\.io/([^/?#]+)', re.IGNORECASE), "GREENHOUSE", "TIER_1_REST_API", 1),
        # Lever
        (re.compile(r'jobs\.lever\.co/([^/?#]+)', re.IGNORECASE), "LEVER", "TIER_1_REST_API", 1),
        # Ashby
        (re.compile(r'jobs\.ashbyhq\.com/([^/?#]+)', re.IGNORECASE), "ASHBY", "TIER_1_REST_API", 1),
        # SmartRecruiters (path OR company subdomain)
        (re.compile(r'jobs\.smartrecruiters\.com/([^/?#]+)', re.IGNORECASE), "SMARTRECRUITERS", "TIER_1_REST_API", 1),
        (re.compile(r'([a-zA-Z0-9\-]+)\.smartrecruiters\.com', re.IGNORECASE), "SMARTRECRUITERS", "TIER_1_REST_API", 1),
        # Eightfold AI
        (re.compile(r'([a-zA-Z0-9\-]+)\.eightfold\.ai', re.IGNORECASE), "EIGHTFOLD", "TIER_1_REST_API", 1),
        # iCIMS
        (re.compile(r'([a-zA-Z0-9\-]+)\.icims\.com', re.IGNORECASE), "ICIMS", "TIER_1_REST_API", 1),
        # Bank of America JobsSearchServlet
        (re.compile(r'(careers\.bankofamerica\.com)', re.IGNORECASE), "JOBS_SERVLET", "TIER_1_REST_API", 1),
        # Workday
        (re.compile(r'([a-zA-Z0-9\-]+)\.myworkdayjobs\.com', re.IGNORECASE), "WORKDAY", "TIER_1_REST_API", 1),
        # Workable

        (re.compile(r'apply\.workable\.com/([^/?#]+)', re.IGNORECASE), "WORKABLE", "TIER_3_HTML", 1),
    ]

    @classmethod
    def detect_from_url(cls, url: str) -> ATSDetectionResult:
        """
        Classifies ATS platform based on URL pattern matching.
        """
        clean_url = url.strip()
        for pattern, platform, tier, token_group in cls.PATTERNS:
            match = pattern.search(clean_url)
            if match:
                token = match.group(token_group) if token_group <= len(match.groups()) else None
                return ATSDetectionResult(
                    ats_platform=platform,
                    extraction_tier=tier,
                    board_token=token,
                    confidence=0.98
                )

        return ATSDetectionResult(
            ats_platform="CUSTOM",
            extraction_tier="TIER_3_HTML",
            board_token=None,
            confidence=0.50
        )

    @classmethod
    async def detect_from_html(cls, url: str, client: Optional[httpx.AsyncClient] = None) -> ATSDetectionResult:
        """
        Fetches page HTML and performs deep signature analysis if URL detection is CUSTOM.
        """
        # First check URL pattern
        url_result = cls.detect_from_url(url)
        if url_result.ats_platform != "CUSTOM":
            return url_result

        # Fetch HTML if CUSTOM
        should_close = False
        if client is None:
            client = httpx.AsyncClient(timeout=10.0, follow_redirects=True, headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"
            })
            should_close = True

        try:
            response = await client.get(url)
            html = response.text.lower()

            # Check DOM Signatures
            if "grnhse_app" in html or "greenhouse.io" in html or "grnhse_iframe" in html:
                # Try to extract greenhouse board token from iframe or script
                gh_match = re.search(r'boards\.greenhouse\.io/embed/job_board\?for=([a-zA-Z0-9_\-]+)', html)
                token = gh_match.group(1) if gh_match else None
                return ATSDetectionResult(
                    ats_platform="GREENHOUSE",
                    extraction_tier="TIER_1_REST_API" if token else "TIER_3_HTML",
                    board_token=token,
                    confidence=0.90
                )

            if "lever.co" in html or "lever-jobs-container" in html:
                return ATSDetectionResult(ats_platform="LEVER", extraction_tier="TIER_3_HTML", confidence=0.85)

            if "ashbyhq.com" in html:
                return ATSDetectionResult(ats_platform="ASHBY", extraction_tier="TIER_3_HTML", confidence=0.85)

            if "eightfold.ai" in html or "/api/pcsx/" in html or "pcsx-" in html:
                return ATSDetectionResult(ats_platform="EIGHTFOLD", extraction_tier="TIER_1_REST_API", confidence=0.90)

            if "phapp.ddo" in html or "phenompeople" in html:
                return ATSDetectionResult(ats_platform="PHENOM", extraction_tier="TIER_1_REST_API", confidence=0.90)

            if "icims.com" in html:
                return ATSDetectionResult(ats_platform="ICIMS", extraction_tier="TIER_1_REST_API", confidence=0.90)

            if "getalljobs" in html and "bankofamerica" in html:
                return ATSDetectionResult(ats_platform="JOBS_SERVLET", extraction_tier="TIER_1_REST_API", confidence=0.90)

            if "myworkdayjobs" in html or "wday/cxs" in html:
                return ATSDetectionResult(ats_platform="WORKDAY", extraction_tier="TIER_4_BROWSER", confidence=0.85)

            if "schema.org/jobposting" in html or '"@type": "jobposting"' in html:
                return ATSDetectionResult(ats_platform="CUSTOM", extraction_tier="TIER_2_JSONLD", confidence=0.80)

            return ATSDetectionResult(ats_platform="CUSTOM", extraction_tier="TIER_3_HTML", confidence=0.60)

        except Exception:
            return ATSDetectionResult(ats_platform="CUSTOM", extraction_tier="TIER_3_HTML", confidence=0.30)
        finally:
            if should_close:
                await client.aclose()
