"""All settings in one place. Values come from environment variables or backend/.env.

The .env path is resolved relative to this file, so the app finds it no matter which
folder you start it from.
"""

from pathlib import Path

import os

from pydantic import model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    # --- Database / cache ---
    DATABASE_URL: str = "postgresql://postgres:password@localhost:5432/reservex"
    REDIS_URL: str = "redis://localhost:6379/0"
    SQL_ECHO: bool = False  # True prints every SQL query (useful for debugging only)
    DB_POOL_SIZE: int = 20
    DB_MAX_OVERFLOW: int = 40

    # --- Auth ---
    JWT_SECRET_KEY: str = "dev-only-change-me"
    JWT_ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60

    # --- Reservations ---
    RESERVATION_TTL: int = 900  # a normal hold lasts 15 minutes
    # When Stripe checkout starts, the hold is stretched to outlive the Stripe session
    # (Stripe's minimum session lifetime is 30 minutes), so a buyer can never lose the
    # item while they are typing their card number.
    CHECKOUT_HOLD_SECONDS: int = 31 * 60

    # --- Payments ---
    PAYMENT_PROVIDER: str = "fake"  # "fake" = simulated pay button, "stripe" = Stripe test mode
    STRIPE_SECRET_KEY: str = ""
    STRIPE_WEBHOOK_SECRET: str = ""
    CURRENCY: str = "usd"

    # --- Web ---
    # Public address of this API. Used to build links to uploaded photos.
    PUBLIC_API_URL: str = "http://localhost:8000"
    MAX_UPLOAD_BYTES: int = 5 * 1024 * 1024
    FRONTEND_URL: str = "http://localhost:5173"
    CORS_ORIGINS: str = "http://localhost:5173,http://127.0.0.1:5173"
    LOG_LEVEL: str = "INFO"

    model_config = SettingsConfigDict(
        env_file=str(BACKEND_DIR / ".env"),
        extra="ignore",
    )

    @model_validator(mode="after")
    def _use_platform_url(self):
        # Render sets RENDER_EXTERNAL_URL to this service's public https address. If PUBLIC_API_URL
        # wasn't set explicitly, use it, so uploaded photo links work after deploying with no extra setup.
        if "PUBLIC_API_URL" not in self.model_fields_set and os.environ.get("RENDER_EXTERNAL_URL"):
            self.PUBLIC_API_URL = os.environ["RENDER_EXTERNAL_URL"]
        return self

    @property
    def cors_origins(self) -> list[str]:
        return [o.strip() for o in self.CORS_ORIGINS.split(",") if o.strip()]


settings = Settings()
