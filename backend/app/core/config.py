"""Backend-only application settings with strict secret isolation."""

from functools import lru_cache
from typing import List

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Typed backend configuration loaded from environment variables or .env."""

    model_config = SettingsConfigDict(
        env_file=(".env", "../.env"),
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=True,
    )

    # Application metadata
    APP_NAME: str = "HICKS Amazon 360 Intelligence & Management Command Centre"
    APP_VERSION: str = "0.1.0-phase1"
    ENVIRONMENT: str = "development"
    LOG_LEVEL: str = "INFO"

    # Security & CORS (backend-only)
    APP_SECRET_KEY: SecretStr = Field(default=SecretStr(""))
    FRONTEND_ORIGIN: str = "http://localhost:5173"
    # --- Dashboard Authentication (Backend Only) ---
    ADMIN_EMAIL: str = "admin@hicksindia.local"
    ADMIN_PASSWORD_HASH: SecretStr = Field(default=SecretStr(""))
    VIEWER_EMAIL: str = "management@hicksindia.local"
    VIEWER_PASSWORD_HASH: SecretStr = Field(default=SecretStr(""))
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 480
    API_RATE_LIMIT_PER_MINUTE: int = 120

    # Amazon SP-API (LWA OAuth 2.0 - EU/India)
    AMAZON_LWA_CLIENT_ID: SecretStr = Field(default=SecretStr(""))
    AMAZON_LWA_CLIENT_SECRET: SecretStr = Field(default=SecretStr(""))
    AMAZON_LWA_REFRESH_TOKEN: SecretStr = Field(default=SecretStr(""))
    AMAZON_SP_API_ENDPOINT: str = "https://sellingpartnerapi-eu.amazon.com"
    AMAZON_MARKETPLACE_ID: str = "A21TJRUUN4KGV"

    # Google Sheets Storage
    GOOGLE_SERVICE_ACCOUNT_JSON: SecretStr = Field(default=SecretStr(""))
    GOOGLE_SPREADSHEET_ID: str = ""

    # Scheduler / Automation
    SCHEDULER_ENABLED: bool = False

    # Optional AI Explainer
    AI_PROVIDER_API_KEY: SecretStr = Field(default=SecretStr(""))
    AI_PROVIDER_MODEL: str = ""

    @property
    def cors_origins(self) -> List[str]:
        """Parse comma-separated allowed CORS origins without wildcards."""
        origins = [o.strip().rstrip("/") for o in self.FRONTEND_ORIGIN.split(",") if o.strip()]
        return [o for o in origins if o != "*"]

    @property
    def amazon_configured(self) -> bool:
        """Return True when all three LWA credentials are non-empty."""
        return bool(
            self.AMAZON_LWA_CLIENT_ID.get_secret_value().strip()
            and self.AMAZON_LWA_CLIENT_SECRET.get_secret_value().strip()
            and self.AMAZON_LWA_REFRESH_TOKEN.get_secret_value().strip()
        )

    @property
    def google_sheets_configured(self) -> bool:
        """Return True when Google Service Account JSON and Spreadsheet ID are set."""
        return bool(
            self.GOOGLE_SERVICE_ACCOUNT_JSON.get_secret_value().strip()
            and self.GOOGLE_SPREADSHEET_ID.strip()
        )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached Settings instance."""
    return Settings()
