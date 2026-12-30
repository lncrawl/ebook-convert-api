from __future__ import annotations

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    conversion_timeout_seconds: int = Field(default=300, gt=0)
    # Limit for one whole request body (the input file plus any option uploads).
    max_upload_mb: int = Field(default=100, gt=0)
    # Disk a single job may use while it runs (input, output, Calibre's scratch files).
    max_workspace_mb: int = Field(default=2048, gt=0)
    max_concurrent_jobs: int = Field(default=2, gt=0)
    # Files of one PDF that are rendered at once. Calibre would take one for each CPU of the
    # machine, whatever the container is allowed to use.
    pdf_renderers: int = Field(default=4, gt=0)

    # Shared secret. When set, every route except the UI shell, the docs and the
    # health probes requires `Authorization: Bearer <token>`.
    api_token: str = ""
    # Older switch, kept so a deployment that set it does not start unprotected.
    use_auth: bool = False

    # Comma-separated origins allowed to call the API from a browser (CORS).
    # Empty means none: only the bundled same-origin UI works from a browser.
    cors_origins: str = ""

    @model_validator(mode="after")
    def _auth_needs_a_token(self) -> Settings:
        self.api_token = self.api_token.strip()
        if self.use_auth and not self.api_token:
            raise ValueError("USE_AUTH=true needs API_TOKEN to be set")
        return self

    @property
    def cors_origin_list(self) -> list[str]:
        return [o.strip().rstrip("/") for o in self.cors_origins.split(",") if o.strip()]


settings = Settings()
