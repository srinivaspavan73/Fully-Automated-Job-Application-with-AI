import pytest
from sqlalchemy.orm import Session
from career_agent.services.company_import import CompanyImportService
from career_agent.db.models import Company, PortalCapability

SAMPLE_CSV = """company,website,careers
Stripe,https://stripe.com,https://boards.greenhouse.io/stripe
Netflix,https://netflix.com,https://jobs.lever.co/netflix
Figma,figma.com,https://jobs.ashbyhq.com/figma
Acme Corp,https://acme.com,https://acme.com/careers
"""

def test_url_normalization_and_domain_extraction():
    assert CompanyImportService.normalize_url("stripe.com/careers/") == "https://stripe.com/careers"
    assert CompanyImportService.extract_domain("https://www.netflix.com/careers") == "netflix.com"
    assert CompanyImportService.extract_domain("http://acme.co.uk") == "acme.co.uk"

def test_csv_import_pipeline(db_session: Session):
    summary = CompanyImportService.import_from_csv(db_session, SAMPLE_CSV)

    assert summary.total_records == 4
    assert summary.imported_count == 4
    assert summary.skipped_count == 0
    assert summary.ats_breakdown.get("GREENHOUSE") == 1
    assert summary.ats_breakdown.get("LEVER") == 1
    assert summary.ats_breakdown.get("ASHBY") == 1
    assert summary.ats_breakdown.get("CUSTOM") == 1

    # Verify DB records
    stripe = db_session.query(Company).filter(Company.domain == "stripe.com").first()
    assert stripe is not None
    assert stripe.name == "Stripe"

    stripe_cap = db_session.query(PortalCapability).filter(PortalCapability.company_id == stripe.id).first()
    assert stripe_cap is not None
    assert stripe_cap.ats_platform == "GREENHOUSE"
    assert stripe_cap.extraction_tier == "TIER_1_REST_API"

def test_csv_duplicate_domain_handling(db_session: Session):
    # Import first time
    CompanyImportService.import_from_csv(db_session, SAMPLE_CSV)

    # Import second time with updated career URL for Stripe
    updated_csv = """company,website,careers
Stripe,https://stripe.com,https://boards.greenhouse.io/stripe_v2
"""
    summary = CompanyImportService.import_from_csv(db_session, updated_csv)

    assert summary.imported_count == 0
    assert summary.updated_count == 1

    stripe = db_session.query(Company).filter(Company.domain == "stripe.com").first()
    assert stripe.career_page_url == "https://boards.greenhouse.io/stripe_v2"


def test_csv_import_from_domain_and_website_columns(db_session: Session):
    hyd_style_csv = """ID,Company Name,Domain,Website
1,Realpage,realpage.com,https://www.realpage.com/careers
2,DomainOnlyCo,domainonly.example,
"""
    summary = CompanyImportService.import_from_csv(db_session, hyd_style_csv)
    assert summary.total_records == 2
    assert summary.imported_count == 2
    assert summary.skipped_count == 0

    rp = db_session.query(Company).filter(Company.domain == "realpage.com").first()
    assert rp is not None
    assert rp.career_page_url == "https://www.realpage.com/careers"

    do = db_session.query(Company).filter(Company.domain == "domainonly.example").first()
    assert do is not None
    assert do.career_page_url == "https://domainonly.example"
