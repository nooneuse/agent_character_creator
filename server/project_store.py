# SPDX-License-Identifier: Apache-2.0
"""Filesystem-backed project store with integer revision optimistic locking and task ledger."""

from __future__ import annotations

import hashlib
import json
import math
import os
import shutil
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional

from server.rig_groups import rig_part_allowed, rig_roles_by_part, waist_chain_conflict, wing_mounts_by_part


SUBDIRS = ("images", "candidates", "parts", "textures", "work", "exports")


class RevisionConflictError(RuntimeError):
    """Raised when expected_revision does not match the stored project revision."""


class ProjectNotFoundError(FileNotFoundError):
    """Raised when a project directory or project.json does not exist."""


def _now_iso() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _slot_subdir(slot: str) -> str:
    if slot.startswith(("concept", "head_", "body_", "three_view")):
        return "images"
    if slot.startswith("candidate"):
        return "candidates"
    if slot.startswith("part"):
        return "parts"
    if slot.startswith(("texture", "uv_")):
        return "textures"
    if slot.startswith(("work", "rig", "spring")):
        return "work"
    if slot.startswith("export"):
        return "exports"
    return "work"


class ProjectStore:
    """Manages projects/<id>/project.json and transparent asset subdirectories."""

    def __init__(self, projects_root: os.PathLike[str] | str) -> None:
        self.projects_root = Path(projects_root).resolve()
        self.projects_root.mkdir(parents=True, exist_ok=True)

    def project_dir(self, project_id: str) -> Path:
        if not project_id or "/" in project_id or "\\" in project_id or project_id in (".", ".."):
            raise ValueError(f"Invalid project_id: {project_id!r}")
        return self.projects_root / project_id

    def manifest_path(self, project_id: str) -> Path:
        return self.project_dir(project_id) / "project.json"

    def _atomic_write(self, project_id: str, data: Dict[str, Any]) -> None:
        mpath = self.manifest_path(project_id)
        tmp_path = mpath.with_suffix(".json.tmp")
        tmp_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp_path, mpath)

    def create_project(self, project_id: str, name: Optional[str] = None, default_provider: str = "tokenhub") -> Dict[str, Any]:
        pdir = self.project_dir(project_id)
        if self.manifest_path(project_id).exists():
            raise FileExistsError(f"Project {project_id!r} already exists")
        for sub in SUBDIRS:
            (pdir / sub).mkdir(parents=True, exist_ok=True)
        now = _now_iso()
        manifest: Dict[str, Any] = {
            "schema_version": 1,
            "id": project_id,
            "name": name or project_id,
            "revision": 1,
            "stage": "reference_images",
            "default_provider": default_provider,
            "created_at": now,
            "updated_at": now,
            "assets": {},
            "selected": {},
            "groups": {"texture_groups": {}, "physics_groups": {}},
            "jobs": {},
        }
        self._atomic_write(project_id, manifest)
        return manifest

    def get_project(self, project_id: str) -> Dict[str, Any]:
        mpath = self.manifest_path(project_id)
        if not mpath.exists():
            raise ProjectNotFoundError(f"Project {project_id!r} not found at {mpath}")
        return json.loads(mpath.read_text(encoding="utf-8"))

    def list_projects(self) -> List[Dict[str, Any]]:
        out: List[Dict[str, Any]] = []
        if not self.projects_root.exists():
            return out
        for entry in sorted(self.projects_root.iterdir()):
            mpath = entry / "project.json"
            if entry.is_dir() and mpath.exists():
                data = json.loads(mpath.read_text(encoding="utf-8"))
                out.append(
                    {
                        "id": data["id"],
                        "name": data.get("name", data["id"]),
                        "revision": data["revision"],
                        "stage": data.get("stage"),
                        "updated_at": data.get("updated_at"),
                    }
                )
        return out

    def _assert_revision(self, data: Dict[str, Any], expected_revision: Optional[int]) -> None:
        if expected_revision is not None and int(expected_revision) != int(data["revision"]):
            raise RevisionConflictError(
                f"Revision conflict: expected {expected_revision}, current is {data['revision']}"
            )

    def register_asset(
        self,
        project_id: str,
        slot: str,
        src_path: os.PathLike[str] | str,
        source_meta: Optional[Dict[str, Any]] = None,
        expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)

        src = Path(src_path).resolve()
        if not src.exists():
            raise FileNotFoundError(f"Asset file not found: {src}")

        subdir = _slot_subdir(slot)
        ext = src.suffix.lower() or ".bin"
        dest_rel = f"{subdir}/{slot}{ext}"
        dest = self.project_dir(project_id) / dest_rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        if src != dest:
            shutil.copy2(src, dest)

        data["assets"][slot] = {
            "path": dest_rel,
            "sha256": _sha256_file(dest),
            "bytes": dest.stat().st_size,
            "source_meta": source_meta or {},
            "registered_at": _now_iso(),
        }
        data["revision"] += 1
        data["updated_at"] = _now_iso()
        self._atomic_write(project_id, data)
        return data

    @staticmethod
    def _sanitize_part_nudges(raw_nudges: Optional[Dict[str, Any]]) -> Dict[str, List[float]]:
        if not isinstance(raw_nudges, dict):
            return {}
        cleaned: Dict[str, List[float]] = {}
        for key, vec in raw_nudges.items():
            name = str(key or "").strip()
            if not name or not isinstance(vec, (list, tuple)) or len(vec) != 3:
                continue
            try:
                floats = [round(float(v), 5) for v in vec]
            except (TypeError, ValueError):
                continue
            if not all(math.isfinite(v) for v in floats):
                continue
            if any(abs(v) > 1e-6 for v in floats):
                cleaned[name] = floats
        return cleaned

    def set_groups(
        self,
        project_id: str,
        texture_groups: Dict[str, Any],
        physics_groups: Dict[str, Any],
        expected_revision: Optional[int] = None,
        part_nudges: Optional[Dict[str, Any]] = None,
        material_groups: Optional[Dict[str, Any]] = None,
        rig_groups: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        if part_nudges is None:
            existing_nudges = (data.get("groups") or {}).get("part_nudges")
            cleaned_nudges = self._sanitize_part_nudges(existing_nudges)
        else:
            cleaned_nudges = self._sanitize_part_nudges(part_nudges)

        if material_groups is None:
            existing_mat_groups = (data.get("groups") or {}).get("material_groups")
            resolved_mat_groups = existing_mat_groups if isinstance(existing_mat_groups, dict) else None
        else:
            resolved_mat_groups = material_groups if isinstance(material_groups, dict) else {}

        groups_payload: Dict[str, Any] = {
            "texture_groups": texture_groups,
            "physics_groups": physics_groups,
        }
        if resolved_mat_groups:
            groups_payload["material_groups"] = resolved_mat_groups
        # Studio edits the other dimensions independently. Omission preserves labels
        # still eligible for that role, while an explicit {} clears the assignment.
        upper = (texture_groups.get("upper_body") or {}).get("parts", [])
        lower = (texture_groups.get("lower_body") or {}).get("parts", [])
        mounts = wing_mounts_by_part(physics_groups).values()
        if rig_groups is None:
            previous = (data.get("groups") or {}).get("rig_groups", {})
            rig_groups = {}
            for role, entry in previous.items():
                kept = [p for p in entry["parts"] if rig_part_allowed(role, p, upper, lower)]
                if role == "waist_chain":
                    kept = [p for p in kept if not waist_chain_conflict(p, physics_groups, mounts)]
                if kept:
                    rig_groups[role] = {**entry, "parts": kept}
        rig_roles_by_part(rig_groups, upper, lower, physics_groups)
        if rig_groups:
            groups_payload["rig_groups"] = rig_groups
        if cleaned_nudges:
            groups_payload["part_nudges"] = cleaned_nudges

        data["groups"] = groups_payload
        parts_file = self.project_dir(project_id) / "parts" / "groups.json"
        parts_file.parent.mkdir(parents=True, exist_ok=True)
        parts_file.write_text(json.dumps(data["groups"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        data["revision"] += 1
        data["updated_at"] = _now_iso()
        self._atomic_write(project_id, data)
        return data

    def select_candidates(
        self,
        project_id: str,
        selections: Dict[str, str],
        expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Record user-chosen candidate asset slots (e.g., head / body) with revision locking."""
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        if not selections:
            raise ValueError("selections must not be empty")
        assets = data.get("assets") or {}
        for role, slot in selections.items():
            if slot not in assets:
                raise KeyError(f"Asset slot {slot!r} for {role!r} not found in project {project_id!r}")
        selected = data.setdefault("selected", {})
        selected.update(selections)
        data["stage"] = "candidates_selected"
        data["revision"] += 1
        data["updated_at"] = _now_iso()
        self._atomic_write(project_id, data)
        return data

    def set_default_provider(
        self,
        project_id: str,
        provider: str,
        expected_revision: Optional[int] = None,
        *,
        candidate_mode: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Update the project's default 3D generation provider with optimistic revision locking."""
        allowed = ("tokenhub", "tripo_cn", "tripo_global", "tripo_web_cn", "tripo_web_global", "manual_web")
        if provider not in allowed:
            raise ValueError(f"Unsupported provider {provider!r}; expected one of {allowed}")
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        web = provider in ("tripo_web_cn", "tripo_web_global", "manual_web")
        if candidate_mode is None:
            candidate_mode = "agent" if web else "studio"
        if candidate_mode not in ("agent", "studio") or (web and candidate_mode == "studio"):
            raise ValueError("Studio 直接生成只支持 API 通道。")
        data["candidate_mode"] = candidate_mode
        data["default_provider"] = provider
        data["revision"] += 1
        data["updated_at"] = _now_iso()
        self._atomic_write(project_id, data)
        return data

    def remove_asset(
        self,
        project_id: str,
        slot: str,
        expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Remove an asset registration and any candidate selection pointing to it."""
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        assets = data.get("assets") or {}
        if slot in assets:
            del assets[slot]
        selected = data.get("selected") or {}
        for role in list(selected.keys()):
            if selected[role] == slot:
                del selected[role]
        data["revision"] += 1
        data["updated_at"] = _now_iso()
        self._atomic_write(project_id, data)
        return data

    def record_job_submitted(
        self,
        project_id: str,
        stage: str,
        provider: str,
        model: str,
        provider_task_id: str,
        input_revision: int,
        params: Dict[str, Any],
        expected_revision: Optional[int] = None,
    ) -> Dict[str, Any]:
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        job_id = f"job_{uuid.uuid4().hex[:12]}"
        now = _now_iso()
        data["jobs"][job_id] = {
            "job_id": job_id,
            "stage": stage,
            "provider": provider,
            "model": model,
            "provider_task_id": provider_task_id,
            "input_revision": input_revision,
            "params": params,
            "status": "submitted",
            "output": {},
            "created_at": now,
            "updated_at": now,
        }
        data["revision"] += 1
        data["updated_at"] = now
        self._atomic_write(project_id, data)
        return data["jobs"][job_id]

    def update_job(
        self,
        project_id: str,
        job_id: str,
        status: str,
        output: Optional[Dict[str, Any]] = None,
        error: Optional[str] = None,
        expected_revision: Optional[int] = None,
        provider_task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        data = self.get_project(project_id)
        self._assert_revision(data, expected_revision)
        if job_id not in data["jobs"]:
            raise KeyError(f"Job {job_id!r} not found in project {project_id!r}")
        job = data["jobs"][job_id]
        job["status"] = status
        if output is not None:
            job["output"] = output
        if error is not None:
            job["error"] = error
        if provider_task_id:
            job["provider_task_id"] = provider_task_id
        job["updated_at"] = _now_iso()
        data["revision"] += 1
        data["updated_at"] = job["updated_at"]
        self._atomic_write(project_id, data)
        return job
