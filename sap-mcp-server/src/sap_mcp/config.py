from pathlib import Path
from typing import Annotated

from pydantic import SecretStr, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict


class Settings(BaseSettings):
    """Read from SAP_* environment variables, or a .env file in the working directory."""

    model_config = SettingsConfigDict(env_prefix="SAP_", env_file=".env", extra="ignore")

    base_url: str = "http://127.0.0.1:8100"
    username: str = "demo"
    password: SecretStr = SecretStr("demo")
    client: str = "100"
    timeout_seconds: float = 20.0

    # Data scope. An empty list means "nothing", never "everything".
    allowed_company_codes: Annotated[frozenset[str], NoDecode] = frozenset({"1010"})
    allowed_plants: Annotated[frozenset[str], NoDecode] = frozenset({"1010", "1020"})
    # Off by default: without it the server does not even register the write-proposal tool.
    enable_proposals: bool = False

    state_db: Path = Path("sap_mcp_state.db")
    proposal_ttl_hours: int = 24

    @field_validator("allowed_company_codes", "allowed_plants", mode="before")
    @classmethod
    def _split(cls, value: object) -> object:
        if isinstance(value, str):
            return frozenset(part.strip() for part in value.split(",") if part.strip())
        return value
