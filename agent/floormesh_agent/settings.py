"""The service's settings, from `FLOORMESH_AGENT_*`; the model's credentials are Claude
Code's own (`ANTHROPIC_API_KEY`, `CLAUDE_CODE_USE_BEDROCK`, …), read by it."""

from pathlib import Path

from pydantic import PositiveInt, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="FLOORMESH_AGENT_", extra="ignore")

    secret: SecretStr
    """Shared with the backend: only it may open conversations."""

    sessions: PositiveInt = 4
    """Conversations open at once, at most: about 1 GiB of memory each."""

    script: Path | None = None
    """Play this script instead of running Claude Code (CI, tests)."""

    home: Path = Path("/var/lib/floormesh-agent")
    """Claude Code's configuration and sessions' transcripts, and the conversations' empty
    working folders."""

    @field_validator("script", mode="before")
    @classmethod
    def _unset(cls, value: object) -> object:
        return None if value == "" else value  # FLOORMESH_AGENT_SCRIPT= in a compose file

    host: str = "0.0.0.0"  # noqa: S104 - the service listens on the internal network only
    port: PositiveInt = 8100
