# SPDX-License-Identifier: Apache-2.0
"""Shared project and input contracts for local production workflows."""

import base64
import re
import tempfile
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Dict, NamedTuple, Optional

from server.project_store import ProjectNotFoundError, ProjectStore, RevisionConflictError


SAFE_SLOT_RE = re.compile(r"^[a-zA-Z0-9_.-]+$")


class ProjectResult(NamedTuple):
    """The manifest snapshot and operation fields used to refresh Studio views."""
    project: Dict[str, Any]
    fields: Dict[str, Any]


class InvalidInput(ValueError):
    """The workflow cannot use the supplied input or project artifacts."""

    def __init__(self, message: str, **fields: Any):
        super().__init__(message)
        self.fields = fields


class ImageProviderError(RuntimeError):
    def __init__(self, message: str, job_id: str, client_request_id: str, revision: int):
        super().__init__(message)
        self.fields = {"job_id": job_id, "client_request_id": client_request_id, "revision": revision}


class MissingAsset(FileNotFoundError):
    """A requested project asset could not be found."""


class BlenderStepError(RuntimeError):
    def __init__(self, message: str, detail: Optional[str] = None):
        super().__init__(message)
        self.detail = detail


class StaleRevision(RevisionConflictError):
    def __init__(self, expected, current: int):
        super().__init__(f"Revision conflict: expected {expected}, current is {current}")
        self.current_revision = current


def read_project(store: ProjectStore, project_id: str) -> Dict[str, Any]:
    """Drafts and bundles treat an invalid project name as a missing project."""
    try:
        return store.get_project(project_id)
    except ValueError as exc:
        raise ProjectNotFoundError(str(exc)) from exc


def checked_project(store: ProjectStore, project_id: str, body: Dict[str, Any]) -> Dict[str, Any]:
    try:
        project = store.get_project(project_id)
    except ValueError as exc:
        raise InvalidInput(str(exc)) from exc
    raw = body.get("expected_revision")
    if raw is not None and int(raw) != int(project["revision"]):
        raise StaleRevision(int(raw), project["revision"])
    return project


@contextmanager
def project_write():
    """Preserve store conflicts and surface errors from an upload or registration."""
    try:
        yield
    except (RevisionConflictError, ProjectNotFoundError, BlenderStepError):
        raise
    except Exception as exc:
        raise InvalidInput(str(exc)) from exc


def decode_base64_bytes(b64_raw: str) -> bytes:
    text = str(b64_raw or "").strip()
    if "," in text and text.startswith("data:"):
        text = text.split(",", 1)[1]
    if not text:
        raise ValueError("content_base64 is required")
    raw_bytes = base64.b64decode(text, validate=True)
    if not raw_bytes:
        raise ValueError("Uploaded file is empty")
    return raw_bytes


def register_upload(
    store: ProjectStore, project_id: str, slot: str, content: bytes, suffix: str,
    source_meta: Dict[str, Any], expected_revision: int,
) -> Dict[str, Any]:
    work_dir = store.project_dir(project_id) / "work"
    work_dir.mkdir(parents=True, exist_ok=True)
    tmp_path = None
    try:
        with project_write():
            with tempfile.NamedTemporaryFile(dir=work_dir, suffix=suffix, delete=False) as upload:
                tmp_path = Path(upload.name)
                upload.write(content)
            return store.register_asset(
                project_id, slot, tmp_path, source_meta=source_meta, expected_revision=expected_revision,
            )
    finally:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
