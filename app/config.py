"""Application settings.

Values come from environment variables or from a local `.env` file
(never commit `.env`; commit `.env.example` instead).
"""
import secrets

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    # If SECRET_KEY is not set, a random one is generated at start-up.
    # That is safe, but all logins stop working whenever the server restarts,
    # so set a fixed value in your .env file.
    SECRET_KEY: str = Field(default_factory=lambda: secrets.token_urlsafe(32))
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    RESET_TOKEN_EXPIRE_MINUTES: int = 15

    DATABASE_URL: str = "sqlite:///./railconnect.db"

    # bcrypt cost factor. 12 is a good real-world value; tests use 4 to run fast.
    BCRYPT_ROUNDS: int = Field(default=12, ge=4, le=15)

    # If both are set, an admin account is created at start-up (if missing).
    ADMIN_EMAIL: str = ""
    ADMIN_PASSWORD: str = ""
    ADMIN_NAME: str = "RailConnect Admin"


settings = Settings()
