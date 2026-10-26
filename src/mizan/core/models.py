"""Validated contracts shared by the CLI, API, and headless engine."""
from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from mizan.tools.sandbox import validate_docker_image


class RunConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Literal["simulation", "real"] = "simulation"
    policy: Literal["off", "always", "selective"] = "selective"
    total_seconds: float = Field(default=90, gt=0, le=3600, allow_inf_nan=False)
    tool_timeout_seconds: float = Field(default=15, gt=0, le=600, allow_inf_nan=False)
    max_tool_calls: int = Field(default=20, ge=1, le=200)
    max_candidates: int = Field(default=2, ge=1, le=10)
    max_output_bytes: int = Field(default=32768, ge=1024, le=1048576)
    model: str = Field(default="", max_length=200)
    endpoint: str = Field(default="", max_length=1000)
    runner: Literal["trusted_fixture", "docker"] = "trusted_fixture"
    docker_image: str = Field(default="", max_length=300)

    @field_validator("docker_image")
    @classmethod
    def image_is_pinned(cls, value: str) -> str:
        if value:
            validate_docker_image(value)
        return value

    @model_validator(mode="after")
    def docker_requires_image(self):
        if self.runner == "docker" and not self.docker_image:
            raise ValueError("Docker execution requires an explicit docker_image pinned by sha256 digest")
        return self

    @field_validator("endpoint")
    @classmethod
    def endpoint_has_no_credentials(cls, value: str) -> str:
        from urllib.parse import urlsplit
        if value:
            parsed = urlsplit(value)
            if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                raise ValueError("endpoint must be an HTTP(S) base URL")
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("endpoint must not contain credentials, query, or fragment")
        return value.rstrip("/")


class TestProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    code: str = Field(min_length=1, max_length=24000)
    requirement_id: str = "R1"
    rationale: str = Field(min_length=1, max_length=2000)
    # A model claim is never sufficient semantic evidence on its own.
    source: Literal["fixture_contract", "user_issue"] = "user_issue"


class PatchProposal(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    files: dict[str, str]
    rationale: str = Field(default="", max_length=2000)


class TestContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    issue: str
    original_files: dict[str, str]
    requirements: tuple[dict, ...]
    fixture: str | None = None


class RepairContext(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    issue: str
    original_files: dict[str, str]
    requirements: tuple[dict, ...]
    qualified_evidence: tuple[dict, ...] = ()
    fixture: str | None = None
