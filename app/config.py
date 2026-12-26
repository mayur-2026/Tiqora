from functools import lru_cache
from pathlib import Path
from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BASE_DIR = Path(__file__).resolve().parent.parent


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=BASE_DIR / ".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    APP_NAME: str = "Tiqora Booking API"
    APP_ENV: str = "development"
    DEBUG: bool = True
    API_V1_PREFIX: str = "/api/v1"
    HOST: str = "127.0.0.1"
    PORT: int = 8000

    DATABASE_URL: str = f"sqlite:///{(BASE_DIR / 'tiqora_local.db').as_posix()}"

    JWT_SECRET_KEY: str = "dev-only-change-before-deploy-tiqora-secret-key"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    ADMIN_SIGNUP_CODE: str = ""
    PARTNER_API_KEY: str = ""
    ZIVVA_SITE_ID: str = "site_2fO76Hy1PR2N5MnT"
    ZIVVA_VERIFICATION: str = "zvc_s6i-j52Es9zPN2q_jZY4yLG-TN-QRn-q"

    OTP_EXPIRE_MINUTES: int = 5
    OTP_LENGTH: int = 6
    OTP_MAX_ATTEMPTS: int = 5

    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://localhost:3000"

    STRIPE_SECRET_KEY: str = ""
    STRIPE_PUBLISHABLE_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""

    SUPABASE_URL: str = ""
    SUPABASE_ANON_KEY: str = ""
    SUPABASE_JWT_SECRET: str = ""

    SMTP_HOST: str = ""
    SMTP_PORT: int = 587
    SMTP_USERNAME: str = ""
    SMTP_PASSWORD: str = ""
    EMAIL_FROM: str = "noreply@tiqora.com"
    QR_SECRET_KEY: str = "dev-only-qr-secret"

    HOLD_DURATION_MINUTES: int = 10
    CONVENIENCE_FEE_PER_TICKET: int = 3
    GST_RATE_ON_FEE: float = 0.10

    @field_validator("DATABASE_URL", mode="before")
    @classmethod
    def normalize_database_url(cls, value: str) -> str:
        url = str(value).strip()
        if url.startswith("postgres://"):
            return "postgresql+psycopg://" + url[len("postgres://") :]
        if url.startswith("postgresql://"):
            return "postgresql+psycopg://" + url[len("postgresql://") :]
        return url

    @property
    def cors_origin_list(self) -> list[str]:
        raw_origins = [*self.CORS_ORIGINS.split(","), self.FRONTEND_URL]
        origins: list[str] = []
        for origin in raw_origins:
            cleaned = origin.strip().rstrip("/")
            if cleaned and cleaned not in origins:
                origins.append(cleaned)
        return origins

    @property
    def partner_api_keys(self) -> list[str]:
        return [k.strip() for k in self.PARTNER_API_KEY.split(",") if k.strip()]


@lru_cache
def get_settings() -> Settings:
    return Settings()
