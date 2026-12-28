from pathlib import Path
from typing import Literal, Self

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Read from KS_* environment variables, or a .env file in the working directory."""

    model_config = SettingsConfigDict(env_prefix="KS_", env_file=".env", extra="ignore")

    # Owner connection: creates tables and loads documents. Only the command line uses it.
    admin_url: str = ""
    # Restricted connection for the API. Row-level security applies to this role.
    app_url: str = ""

    embedding_model: str = "sentence-transformers/all-MiniLM-L6-v2"
    embedding_path: Path | None = None  # a local copy of the model, for machines without internet access

    # Set exactly one. The secret is for demos and tests; use your identity provider's JWKS in production.
    jwt_secret: SecretStr | None = None
    jwt_jwks_url: str | None = None
    jwt_audience: str = "knowledge-search"
    jwt_issuer: str = "knowledge-search-demo"

    # Run `knowledge-search evaluate` on your own questions before choosing.
    search_mode: Literal["hybrid", "vector", "keyword"] = "hybrid"

    # Leave empty to return passages without a written answer.
    answer_model: str = ""


class ApiSettings(Settings):
    @model_validator(mode="after")
    def _one_key_source(self) -> Self:
        if bool(self.jwt_secret) == bool(self.jwt_jwks_url):
            raise ValueError("Set exactly one of KS_JWT_SECRET and KS_JWT_JWKS_URL")
        if self.jwt_secret and len(self.jwt_secret.get_secret_value()) < 32:
            raise ValueError("KS_JWT_SECRET must have at least 32 characters")
        return self
