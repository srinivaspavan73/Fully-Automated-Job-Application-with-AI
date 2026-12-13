import pytest
from fastapi.testclient import TestClient
from career_agent.schemas.candidate import CandidateProfileSchema

SAMPLE_PROFILE_PAYLOAD = {
    "personal": {
        "first_name": "Pavan",
        "last_name": "Kumar",
        "email": "pavan@example.com",
        "phone": "+919876543210",
        "address": {"city": "Hyderabad", "country": "India"},
        "links": {"github": "https://github.com/pavan", "linkedin": "https://linkedin.com/in/pavan"}
    },
    "work_experience": [
        {
            "id": "exp-1",
            "company": "Tech Corp",
            "title": "Software Engineer",
            "start_date": "2022-01",
            "end_date": "Present",
            "is_current": True,
            "skills": ["Python", "FastAPI", "Docker"],
            "bullets": ["Architected microservices handling 10k RPM using FastAPI."]
        }
    ],
    "education": [
        {
            "id": "edu-1",
            "institution": "JNTU Hyderabad",
            "degree": "B.Tech",
            "field_of_study": "Computer Science",
            "start_date": "2018-08",
            "end_date": "2022-05"
        }
    ],
    "skills_matrix": {
        "languages": ["Python", "JavaScript", "SQL"],
        "frameworks": ["FastAPI", "React"],
        "tools": ["Docker", "Git"]
    },
    "standard_answers": {
        "work_authorization_india": True,
        "sponsorship_required": False,
        "notice_period_days": 30
    }
}


def test_candidate_profile_schema_validation():
    profile = CandidateProfileSchema(**SAMPLE_PROFILE_PAYLOAD)
    assert profile.personal.first_name == "Pavan"
    assert profile.work_experience[0].company == "Tech Corp"
    assert "Python" in profile.skills_matrix.languages
    assert profile.standard_answers.notice_period_days == 30


def test_create_and_get_active_profile_api(client: TestClient):
    # 1. Create Profile
    response = client.post("/api/v1/candidate/profile", json={
        "is_active": True,
        "profile": SAMPLE_PROFILE_PAYLOAD
    })
    assert response.status_code == 201
    data = response.json()
    profile_id = data["id"]
    assert data["is_active"] is True
    assert data["profile"]["personal"]["email"] == "pavan@example.com"

    # 2. Get Active Profile
    active_resp = client.get("/api/v1/candidate/profile/active")
    assert active_resp.status_code == 200
    active_data = active_resp.json()
    assert active_data["id"] == profile_id
    assert active_data["profile"]["personal"]["first_name"] == "Pavan"

    # 3. Update Profile
    updated_payload = dict(SAMPLE_PROFILE_PAYLOAD)
    updated_payload["personal"]["preferred_name"] = "Pavan K"

    put_resp = client.put(f"/api/v1/candidate/profile/{profile_id}", json={
        "profile": updated_payload
    })
    assert put_resp.status_code == 200
    assert put_resp.json()["profile"]["personal"]["preferred_name"] == "Pavan K"
