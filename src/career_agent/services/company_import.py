import csv
import io
import re
from urllib.parse import urlparse
from typing import List, Dict, Any, Optional
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from career_agent.db.models import Company, PortalCapability
from career_agent.services.ats_detector import ATSDetector


class ImportSummaryResult(BaseModel):
    total_records: int = Field(default=0)
    imported_count: int = Field(default=0)
    updated_count: int = Field(default=0)
    skipped_count: int = Field(default=0)
    errors: List[str] = Field(default_factory=list)
    ats_breakdown: Dict[str, int] = Field(default_factory=dict)


class CompanyImportService:
    """
    Company Dataset Import & Normalization Engine.
    Processes CSV/JSON files containing company records, normalizes URLs, resolves duplicates,
    detects ATS platforms, and seeds the Portal Capability Registry.
    """

    @staticmethod
    def normalize_url(url: str) -> str:
        """Clean URL string by ensuring protocol and stripping trailing slashes."""
        if not url:
            return ""
        clean = url.strip()
        if not re.match(r'^https?://', clean, re.IGNORECASE):
            clean = "https://" + clean
        return clean.rstrip("/")

    @staticmethod
    def extract_domain(url: str) -> str:
        """Extract clean domain name from URL."""
        if not url:
            return ""
        norm = CompanyImportService.normalize_url(url)
        parsed = urlparse(norm)
        host = parsed.netloc.lower()
        if host.startswith("www."):
            host = host[4:]
        return host

    @classmethod
    def import_from_csv(cls, db: Session, csv_content: str) -> ImportSummaryResult:
        """
        Parses CSV string content and populates companies and portal capabilities in database.
        """
        summary = ImportSummaryResult()

        # Handle header variations
        reader = csv.DictReader(io.StringIO(csv_content))
        if not reader.fieldnames:
            summary.errors.append("Empty or invalid CSV header")
            return summary

        # Standardize field mapping
        field_map = {}
        for fn in reader.fieldnames:
            fn_lower = fn.strip().lower()
            if fn_lower in ["company", "company name", "company_name", "name"]:
                field_map["name"] = fn
            elif fn_lower == "domain":
                field_map["domain"] = fn
            elif fn_lower in ["website", "website url", "company website", "website_url"]:
                field_map["website"] = fn
            elif fn_lower in ["careers", "career page", "careers url", "career_url", "career url", "career_page_url", "url"]:
                field_map["careers"] = fn

        if "name" not in field_map or not any(k in field_map for k in ("careers", "website", "domain")):
            summary.errors.append(
                "CSV must contain 'company'/'name' and at least one of 'careers', 'website', or 'domain' columns"
            )
            return summary

        for row_idx, row in enumerate(reader, start=1):
            summary.total_records += 1
            raw_name = row.get(field_map["name"], "").strip()
            raw_domain = row.get(field_map.get("domain", ""), "").strip()
            raw_website = row.get(field_map.get("website", ""), "").strip()
            raw_careers = row.get(field_map.get("careers", ""), "").strip()

            fallback_target = raw_careers or raw_website or raw_domain
            if not raw_name or not fallback_target:
                summary.skipped_count += 1
                summary.errors.append(f"Row {row_idx}: Missing company name or career/website/domain URL")
                continue

            career_url = cls.normalize_url(fallback_target)
            website_url = cls.normalize_url(raw_website) if raw_website else (
                cls.normalize_url(raw_domain) if raw_domain else career_url
            )
            domain = cls.extract_domain(raw_domain) if raw_domain else cls.extract_domain(
                website_url if raw_website else career_url
            )

            if not domain:
                summary.skipped_count += 1
                summary.errors.append(f"Row {row_idx}: Invalid domain for '{raw_name}'")
                continue

            # Detect ATS platform
            ats_result = ATSDetector.detect_from_url(career_url)
            summary.ats_breakdown[ats_result.ats_platform] = summary.ats_breakdown.get(ats_result.ats_platform, 0) + 1

            # Check existing company by domain
            existing_co = db.query(Company).filter(Company.domain == domain).first()
            if existing_co:
                existing_co.name = raw_name
                existing_co.career_page_url = career_url
                if website_url:
                    existing_co.website_url = website_url
                
                # Update capability
                cap = db.query(PortalCapability).filter(PortalCapability.company_id == existing_co.id).first()
                if cap:
                    cap.ats_platform = ats_result.ats_platform
                    cap.extraction_tier = ats_result.extraction_tier

                summary.updated_count += 1
            else:
                new_co = Company(
                    name=raw_name,
                    domain=domain,
                    website_url=website_url,
                    career_page_url=career_url
                )
                db.add(new_co)
                db.flush()

                new_cap = PortalCapability(
                    company_id=new_co.id,
                    ats_platform=ats_result.ats_platform,
                    extraction_tier=ats_result.extraction_tier,
                    reliability_score=1.0
                )
                db.add(new_cap)
                summary.imported_count += 1

        db.commit()
        return summary
