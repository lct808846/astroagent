"""Pydantic contracts for V2.7 M3 managed project & conversation file workspaces."""

from __future__ import annotations

from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

WorkspaceScopeKind = Literal["project", "conversation"]
WorkspaceAuthorKind = Literal["user", "agent", "system"]

CANONICAL_WORKSPACE_FOLDERS: tuple[str, ...] = (
    "data/raw",
    "data/processed",
    "catalogs",
    "scripts",
    "notebooks",
    "figures",
    "literature",
    "simulations",
    "manuscript",
    "results",
)


class WorkspaceFileVersionInfo(BaseModel):
    id: str
    version: int = Field(ge=1)
    base_version: int = Field(ge=0)
    sha256: str
    size_bytes: int = Field(ge=0)
    mime_type: str = "text/plain"
    run_id: str | None = None
    step_id: str | None = None
    author_kind: WorkspaceAuthorKind = "user"
    author_id: str | None = None
    added_lines: int = Field(default=0, ge=0)
    removed_lines: int = Field(default=0, ge=0)
    summary: str = ""
    created_at: str


class WorkspaceFileItem(BaseModel):
    id: str
    scope_kind: WorkspaceScopeKind
    scope_id: str
    path: str
    current_version: int = Field(ge=1)
    sha256: str
    size_bytes: int = Field(ge=0)
    mime_type: str = "text/plain"
    read_only: bool = False
    protected_kind: str = ""
    author_kind: WorkspaceAuthorKind = "user"
    run_id: str | None = None
    step_id: str | None = None
    updated_at: str
    created_at: str


class WorkspaceTreeResponse(BaseModel):
    scope_kind: WorkspaceScopeKind
    scope_id: str
    folders: list[str] = Field(default_factory=lambda: list(CANONICAL_WORKSPACE_FOLDERS))
    files: list[WorkspaceFileItem] = Field(default_factory=list)


class WorkspaceFileDetailResponse(BaseModel):
    file: WorkspaceFileItem
    version: int = Field(ge=1)
    content: str = ""
    binary: bool = False
    total_lines: int = Field(default=0, ge=0)
    start_line: int = Field(default=1, ge=1)
    end_line: int = Field(default=0, ge=0)
    truncated: bool = False
    versions: list[WorkspaceFileVersionInfo] = Field(default_factory=list)


class WorkspaceFileWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(..., min_length=1, max_length=240)
    content: str = Field(default="", max_length=2_000_000)
    expected_version: int | None = Field(default=None, ge=0)
    mime_type: str | None = Field(default=None, max_length=120)
    summary: str = Field(default="", max_length=240)
    run_id: str | None = None
    step_id: str | None = None


class WorkspaceFilePatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_version: int = Field(..., ge=1)
    old_text: str = Field(..., min_length=1, max_length=500_000)
    new_text: str = Field(default="", max_length=500_000)
    summary: str = Field(default="", max_length=240)
    run_id: str | None = None
    step_id: str | None = None


class WorkspaceFileRestoreRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_version: int = Field(..., ge=1)
    expected_version: int | None = Field(default=None, ge=1)
    summary: str = Field(default="", max_length=240)


class WorkspaceFileDiffResponse(BaseModel):
    file_id: str
    path: str
    from_version: int = Field(ge=0)
    to_version: int = Field(ge=1)
    added_lines: int = Field(default=0, ge=0)
    removed_lines: int = Field(default=0, ge=0)
    diff_text: str = ""


class WorkspaceSearchMatch(BaseModel):
    file_id: str
    path: str
    version: int = Field(ge=1)
    line_number: int = Field(ge=0)
    excerpt: str


class WorkspaceSearchResponse(BaseModel):
    query: str
    matches: list[WorkspaceSearchMatch] = Field(default_factory=list)


class WorkspaceCopyToProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_project_id: UUID
    file_ids: list[str] = Field(default_factory=list, max_length=100)


class WorkspaceCopyToProjectResponse(BaseModel):
    target_project_id: str
    copied_count: int = Field(ge=0)
    copied_paths: list[str] = Field(default_factory=list)
