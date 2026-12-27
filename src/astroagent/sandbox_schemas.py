"""Pydantic contracts for V2.7 M3 scientific sandbox capabilities and terminal execution."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

SandboxLanguage = Literal["python", "jupyter", "r", "c", "cpp", "fortran"]


class SandboxEnvironmentStatus(BaseModel):
    name: str
    available: bool
    version: str = ""
    isolation: str = ""
    reason: str = ""


class SandboxCapabilitiesResponse(BaseModel):
    sandbox_ready: bool = False
    image_id: str = ""
    isolation: str = ""
    environments: list[SandboxEnvironmentStatus] = Field(default_factory=list)


class SandboxExecuteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    language: SandboxLanguage = "python"
    code: str = Field(default="", max_length=200_000)
    entry_path: str = Field(default="", max_length=240)
    input_file_ids: list[str] = Field(default_factory=list, max_length=20)
    input_paths: list[str] = Field(default_factory=list, max_length=20)
    save_outputs: bool = True
    run_id: str | None = None
    step_id: str | None = None
    parent_exec_id: str | None = None


class SandboxOutputFile(BaseModel):
    path: str
    sha256: str
    size_bytes: int = Field(ge=0)
    workspace_file_id: str | None = None
    workspace_version: int | None = None
    artifact_id: str | None = None
    preview_url: str | None = None
    download_url: str | None = None


class SandboxExecuteResponse(BaseModel):
    exec_id: str
    attempt: int = Field(default=1, ge=1)
    language: SandboxLanguage
    command: str = ""
    cwd: str = "/output"
    mounted_inputs: list[str] = Field(default_factory=list)
    exit_code: int
    wall_ms: int = Field(default=0, ge=0)
    peak_rss_kb: int = Field(default=0, ge=0)
    stdout: str = ""
    stderr: str = ""
    versions: dict[str, str] = Field(default_factory=dict)
    image_id: str = ""
    isolation: str = ""
    outputs: list[SandboxOutputFile] = Field(default_factory=list)
    created_at: str
