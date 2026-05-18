"""
Application configuration. Reads from environment variables and .env file.

Never hardcode secrets. Never commit .env. Never log settings values
beyond non-secret fields.
"""

from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # ----- Anthropic -----
    anthropic_api_key: str = Field(...)

    # ----- Telegram -----
    telegram_bot_token: str = Field(...)
    telegram_chat_id: int = Field(..., description="Adam's chat ID — only this ID can talk to the bot.")
    telegram_webhook_secret: str = Field(..., description="Random string. Telegram posts to /webhook/<secret>.")

    # ----- Todoist -----
    todoist_api_token: str = Field(...)

    # ----- Gmail (OAuth) -----
    gmail_client_id: str = Field(...)
    gmail_client_secret: str = Field(...)
    gmail_refresh_token: str = Field(...)

    # ----- Strava (OAuth) -----
    strava_client_id: str = Field(...)
    strava_client_secret: str = Field(...)
    strava_refresh_token: str = Field(...)

    # ----- Vault (markdown files, Git-synced) -----
    vault_path: Path = Field(default=Path("./data/vault"))
    vault_git_remote: str = Field(default="", description="git@github.com:user/cos-vault.git or HTTPS with PAT.")
    vault_git_user_name: str = Field(default="donna")
    vault_git_user_email: str = Field(default="bot@example.com")

    # ----- Database -----
    database_path: Path = Field(default=Path("./data/app.db"))

    # ----- Weather (Open-Meteo, no key needed) -----
    weather_latitude: float = Field(default=43.6532)   # Toronto
    weather_longitude: float = Field(default=-79.3832)

    # ----- Behavior -----
    enable_heartbeat: bool = Field(default=True)
    enable_morning_brief: bool = Field(default=True)
    enable_nightly_extraction: bool = Field(default=True)
    morning_brief_hour: int = Field(default=7, description="Local hour for morning brief, Toronto tz.")
    log_level: str = Field(default="INFO")


settings = Settings()
