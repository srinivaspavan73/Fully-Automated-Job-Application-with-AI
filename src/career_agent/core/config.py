import os
from typing import Optional
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """
    Application Configuration Settings.
    Loads from environment variables and optional .env file.
    """
    PROJECT_NAME: str = Field(default="Autonomous AI Career Agent", description="Name of the project")
    ENV: str = Field(default="development", description="Environment mode: development | staging | production")
    DEBUG: bool = Field(default=True, description="Enable debug mode")
    LOG_LEVEL: str = Field(default="INFO", description="Logging level")

    # Database
    DATABASE_URL: str = Field(
        default="sqlite:///./career_agent.db",
        description="Database connection string (SQLite for initial local dev)"
    )

    # Security
    SECRET_KEY: str = Field(
        default="dev-local-secret-key-change-me",
        description="Secret key for signing and encryption"
    )
    CREDENTIAL_ENCRYPTION_KEY: str = Field(
        default="dev-local-credential-encryption-key-32b",
        description="Key used for local credential vault encryption"
    )

    # Budgets & Policy Thresholds
    MAX_DAILY_AI_COST_USD: float = Field(default=2.00, description="Daily USD budget for AI API calls")
    MAX_CONCURRENT_BROWSERS: int = Field(default=3, description="Maximum concurrent browser automation worker tasks")
    MAX_DAILY_APPLICATIONS: int = Field(default=25, description="Maximum daily application submissions")

    # Optional AI Keys
    OPENAI_API_KEY: Optional[str] = Field(default=None, description="OpenAI API key")
    GEMINI_API_KEY: Optional[str] = Field(default=None, description="Gemini API key")
    OLLAMA_BASE_URL: str = Field(default="http://localhost:11434", description="Local Ollama instance URL")

    # Optional Telegram Job Ingestion
    TELEGRAM_API_ID: Optional[int] = Field(default=None, description="Telegram API ID from my.telegram.org")
    TELEGRAM_API_HASH: Optional[str] = Field(default=None, description="Telegram API Hash from my.telegram.org")
    TELEGRAM_SESSION_PATH: str = Field(
        default="./storage/credentials/telegram_user.session",
        description="Local Telethon session file path",
    )
    TELEGRAM_GROUPS: str = Field(
        default="",
        description="Comma-separated Telegram channel usernames, IDs, or exact titles to scan for jobs",
    )

    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore"
    )


settings = Settings()
