import pytest
from fastapi.testclient import TestClient

SAMPLE_CSV_TEXT = """company,website,careers
Uber,https://uber.com,https://uber.com/careers
Airbnb,https://airbnb.com,https://boards.greenhouse.io/airbnb
"""

def test_company_import_csv_api(client: TestClient):
    response = client.post("/api/v1/company/import-csv", data={"csv_text": SAMPLE_CSV_TEXT})
    assert response.status_code == 201
    data = response.json()

    assert data["total_records"] == 2
    assert data["imported_count"] == 2
    assert data["ats_breakdown"]["GREENHOUSE"] == 1

def test_company_list_api(client: TestClient):
    # Import data first
    client.post("/api/v1/company/import-csv", data={"csv_text": SAMPLE_CSV_TEXT})

    # List all
    list_resp = client.get("/api/v1/company/list")
    assert list_resp.status_code == 200
    companies = list_resp.json()
    assert len(companies) == 2

    # Filter by Greenhouse ATS
    gh_resp = client.get("/api/v1/company/list?ats_filter=GREENHOUSE")
    assert gh_resp.status_code == 200
    gh_companies = gh_resp.json()
    assert len(gh_companies) == 1
    assert gh_companies[0]["name"] == "Airbnb"
    assert gh_companies[0]["ats_platform"] == "GREENHOUSE"

def test_detect_ats_api(client: TestClient):
    resp = client.post("/api/v1/company/detect-ats", json={"career_url": "https://jobs.lever.co/spotify"})
    assert resp.status_code == 200
    data = resp.json()
    assert data["ats_platform"] == "LEVER"
    assert data["board_token"] == "spotify"
