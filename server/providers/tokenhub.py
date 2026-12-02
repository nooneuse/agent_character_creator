# SPDX-License-Identifier: Apache-2.0
"""Tencent Cloud TokenHub Tripo-3D API adapter."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional


DEFAULT_BASE_URL = "https://tokenhub.tencentmaas.com"


def load_api_key(key_file: Optional[str] = None) -> str:
    env_key = os.environ.get("TOKENHUB_API_KEY", "").strip()
    if env_key:
        return env_key
    raw_path = (key_file or os.environ.get("TOKENHUB_KEY_FILE", "")).strip()
    if not raw_path:
        raise FileNotFoundError(
            "TokenHub API key not configured: set TOKENHUB_API_KEY or TOKENHUB_KEY_FILE"
        )
    path = Path(raw_path).expanduser()
    if not path.exists():
        raise FileNotFoundError(f"TokenHub API key file not found: {path}")
    key = path.read_text(encoding="utf-8").strip()
    if not key:
        raise ValueError(f"TokenHub API key file is empty: {path}")
    return key


class TokenHubClient:
    """Thin stdlib HTTP client for Tencent Cloud TokenHub 3D endpoints."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 60,
    ) -> None:
        self._api_key = api_key or load_api_key()
        self.base_url = (base_url or DEFAULT_BASE_URL).rstrip("/")
        self.timeout = timeout

    def _post_json(self, path: str, payload: Dict[str, Any]) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            "Accept": "*/*",
        }
        body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"TokenHub HTTP {exc.code} on {path}: {err_body}") from exc

    def submit_generation(
        self,
        model: str = "tripo-3d-p2",
        prompt: Optional[str] = None,
        input_image: Optional[str] = None,
        inputs: Optional[List[Dict[str, Any]]] = None,
        quad: bool = True,
        face_limit: int = 25000,
        texture: bool = True,
        pbr: bool = True,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": model,
            "quad": quad,
            "face_limit": face_limit,
            "texture": texture,
            "pbr": pbr,
        }
        if prompt:
            payload["prompt"] = prompt
        if input_image:
            payload["input"] = input_image
        if inputs is not None:
            payload["inputs"] = inputs
        if extra:
            payload.update(extra)
        return self._post_json("/v1/api/3d/submit", payload)

    def submit_retopology(
        self,
        input_url: str,
        version: str = "v3.0",
        quad: bool = True,
        face_limit: int = 25000,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": "tripo-3d-retopology",
            "input": input_url,
            "version": version,
            "quad": quad,
            "face_limit": face_limit,
        }
        if extra:
            payload.update(extra)
        return self._post_json("/v1/api/3d/submit", payload)

    def submit_texture(
        self,
        input_url: str,
        prompt: Optional[str] = None,
        texture_quality: str = "detailed",
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": "tripo-3d-texture",
            "input": input_url,
            "texture_quality": texture_quality,
        }
        if prompt:
            payload["prompt"] = prompt
        if extra:
            payload.update(extra)
        return self._post_json("/v1/api/3d/submit", payload)

    def submit_format(
        self,
        input_url: str,
        out_format: str = "fbx",
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": "tripo-3d-format",
            "input": input_url,
            "format": out_format,
        }
        if extra:
            payload.update(extra)
        return self._post_json("/v1/api/3d/submit", payload)

    def submit_rig_check(self, input_url: str) -> Dict[str, Any]:
        return self._post_json(
            "/v1/api/3d/submit",
            {"model": "tripo-3d-rigging-check", "input": input_url},
        )

    def submit_rig(
        self,
        input_url: str,
        rig_type: str = "biped",
        spec: str = "vrm",
        out_format: str = "fbx",
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "model": "tripo-3d-rigging",
            "input": input_url,
            "rig_type": rig_type,
            "spec": spec,
            "out_format": out_format,
        }
        if extra:
            payload.update(extra)
        return self._post_json("/v1/api/3d/submit", payload)

    def query_task(self, model: str, task_id: str) -> Dict[str, Any]:
        return self._post_json("/v1/api/3d/query", {"model": model, "id": task_id})

    @staticmethod
    def download_file(url: str, dest_path: os.PathLike[str] | str, timeout: int = 120) -> Path:
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            dest.write_bytes(resp.read())
        return dest
