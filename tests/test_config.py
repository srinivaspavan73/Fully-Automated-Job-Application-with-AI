from career_agent.core.config import Settings

def test_default_settings():
    settings = Settings()
    assert settings.PROJECT_NAME == "Autonomous AI Career Agent"
    assert settings.ENV == "development"
    assert settings.DATABASE_URL.startswith("sqlite")
    assert settings.MAX_DAILY_AI_COST_USD == 2.00
    assert settings.MAX_CONCURRENT_BROWSERS == 3
    assert settings.MAX_DAILY_APPLICATIONS == 25

def test_settings_env_override(monkeypatch):
    monkeypatch.setenv("ENV", "production")
    monkeypatch.setenv("MAX_DAILY_APPLICATIONS", "50")
    settings = Settings()
    assert settings.ENV == "production"
    assert settings.MAX_DAILY_APPLICATIONS == 50
