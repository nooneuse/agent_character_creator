# SPDX-License-Identifier: Apache-2.0
"""Official Tripo API v3 adapter (CN & Global)."""

from __future__ import annotations

import json
import mimetypes
import os
import urllib.error
import urllib.request
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional


from server.settings_store import SettingsStore


DEFAULT_BASE_URL_CN = "https://openapi.tripo3d.com/v3"
DEFAULT_BASE_URL_GLOBAL = "https://openapi.tripo3d.ai/v3"


def load_api_key(key_file: Optional[str] = None, region: str = "cn") -> str:
    provider = "tripo_global" if region == "global" else "tripo_cn"
    return SettingsStore().resolve_provider_key(provider, explicit_key_file=key_file)


class TripoV3Client:
    """Thin stdlib HTTP client for Tripo v3 API (CN or Global)."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        region: str = "cn",
        base_url: Optional[str] = None,
        timeout: int = 60,
    ) -> None:
        provider = "tripo_global" if region == "global" else "tripo_cn"
        settings = SettingsStore()
        self._api_key = api_key or load_api_key(region=region)
        if base_url:
            self.base_url = base_url.rstrip("/")
        else:
            self.base_url = settings.resolve_provider_base_url(provider).rstrip("/")
        self.timeout = timeout

    def _request_json(
        self, method: str, path: str, payload: Optional[Dict[str, Any]] = None
    ) -> Dict[str, Any]:
        url = f"{self.base_url}{path}"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Accept": "application/json",
        }
        body: Optional[bytes] = None
        if payload is not None:
            headers["Content-Type"] = "application/json"
            body = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Tripo v3 HTTP {exc.code} on {path}: {err_body}") from exc

    def upload_file(self, file_path: os.PathLike[str] | str) -> str:
        path = Path(file_path)
        if not path.exists():
            raise FileNotFoundError(f"Upload file not found: {path}")
        boundary = f"----AccBoundary{uuid.uuid4().hex}"
        mime_type = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
        file_bytes = path.read_bytes()
        parts = [
            f"--{boundary}\r\n".encode("utf-8"),
            (
                f'Content-Disposition: form-data; name="file"; filename="{path.name}"\r\n'
                f"Content-Type: {mime_type}\r\n\r\n"
            ).encode("utf-8"),
            file_bytes,
            f"\r\n--{boundary}--\r\n".encode("utf-8"),
        ]
        body = b"".join(parts)
        url = f"{self.base_url}/files"
        headers = {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
            "Accept": "application/json",
        }
        req = urllib.request.Request(url, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                res = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Tripo v3 file upload HTTP {exc.code}: {err_body}") from exc
        data = res.get("data") or {}
        token = data.get("file_token") or data.get("image_token")
        if not token:
            raise RuntimeError(f"Tripo v3 upload missing file_token: {res}")
        return str(token)

    def submit_multiview(
        self,
        inputs: List[Dict[str, Any]],
        model: str = "P2-20260801",
        quad: bool = True,
        face_limit: int = 25000,
        texture: bool = True,
        pbr: bool = True,
        model_version: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        chosen_model = model_version or model
        payload: Dict[str, Any] = {
            "model": chosen_model,
            "inputs": inputs,
            "quad": quad,
            "face_limit": face_limit,
            "texture": texture,
            "pbr": pbr,
        }
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/generation/multiview-to-model", payload)

    def submit_segment(
        self,
        input: Optional[Any] = None,
        model: str = "v2.0-20260430",
        segmentation_granularity: Optional[str] = None,
        split_by_connectivity: Optional[bool] = None,
        ref_image: Optional[str] = None,
        input_ref: Optional[Any] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source = input if input is not None else input_ref
        if not source:
            raise ValueError("submit_segment requires 'input' (or 'input_ref')")
        payload: Dict[str, Any] = {"input": source}
        if model:
            payload["model"] = model
        if segmentation_granularity is not None:
            payload["segmentation_granularity"] = segmentation_granularity
        if split_by_connectivity is not None:
            payload["split_by_connectivity"] = split_by_connectivity
        if ref_image is not None:
            payload["ref_image"] = ref_image
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/mesh/segment", payload)

    def submit_uv(
        self,
        input: Optional[Any] = None,
        bake: bool = True,
        input_ref: Optional[Any] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source = input if input is not None else input_ref
        if not source:
            raise ValueError("submit_uv requires 'input' (or 'input_ref')")
        payload: Dict[str, Any] = {"input": source, "bake": bake}
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/mesh/uv", payload)

    def submit_texture(
        self,
        input: Optional[Any] = None,
        model: str = "v3.5-20260815",
        texture_prompt: Optional[Any] = None,
        texture_quality: str = "detailed",
        pbr: bool = True,
        texture_alignment: Optional[str] = None,
        input_ref: Optional[Any] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source = input if input is not None else input_ref
        if not source:
            raise ValueError("submit_texture requires 'input' (or 'input_ref')")
        payload: Dict[str, Any] = {
            "input": source,
            "model": model,
            "texture_quality": texture_quality,
            "pbr": pbr,
        }
        if texture_prompt is not None:
            payload["texture_prompt"] = texture_prompt
        if texture_alignment is not None:
            payload["texture_alignment"] = texture_alignment
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/models/texture", payload)

    def submit_rig_check(
        self,
        input: Optional[Any] = None,
        input_ref: Optional[Any] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source = input if input is not None else input_ref
        if not source:
            raise ValueError("submit_rig_check requires 'input' (or 'input_ref')")
        payload: Dict[str, Any] = {"input": source}
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/animations/rig-check", payload)

    def submit_rig(
        self,
        input: Optional[Any] = None,
        model: str = "v3.0-20260909",
        rig_type: str = "biped",
        spec: str = "vrm",
        out_format: str = "fbx",
        input_ref: Optional[Any] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        source = input if input is not None else input_ref
        if not source:
            raise ValueError("submit_rig requires 'input' (or 'input_ref')")
        payload: Dict[str, Any] = {
            "input": source,
            "model": model,
            "rig_type": rig_type,
            "spec": spec,
            "out_format": out_format,
        }
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/animations/rig", payload)

    def submit_text_to_image(
        self,
        prompt: str,
        model: str = "seedream_v5",
        negative_prompt: Optional[str] = None,
        aspect_ratio: Optional[str] = None,
        output_format: str = "png",
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not prompt or not prompt.strip():
            raise ValueError("submit_text_to_image requires non-empty 'prompt'")
        payload: Dict[str, Any] = {
            "prompt": prompt.strip(),
            "model": model or "seedream_v5",
            "output_format": output_format or "png",
        }
        if negative_prompt:
            payload["negative_prompt"] = negative_prompt.strip()
        if aspect_ratio:
            payload["aspect_ratio"] = aspect_ratio.strip()
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/generation/text-to-image", payload)

    def submit_image_to_image(
        self,
        prompt: str,
        input: Optional[str] = None,
        inputs: Optional[List[str]] = None,
        model: str = "seedream_v5",
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"model": model or "seedream_v5"}
        if prompt and prompt.strip():
            payload["prompt"] = prompt.strip()
        if inputs and len(inputs) > 1:
            payload["inputs"] = list(inputs)
        elif input:
            payload["input"] = input
        elif inputs and len(inputs) == 1:
            payload["input"] = inputs[0]
        else:
            raise ValueError("submit_image_to_image requires 'input' or 'inputs'")
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/generation/image-to-image", payload)

    def submit_image_to_multiview(
        self,
        input: str,
        model: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not input:
            raise ValueError("submit_image_to_multiview requires 'input'")
        payload: Dict[str, Any] = {"input": input}
        if model and model.strip():
            payload["model"] = model.strip()
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/generation/image-to-multiview", payload)

    def submit_edit_multiview(
        self,
        input: Any,
        prompt: Optional[str] = None,
        model: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        if not input:
            raise ValueError("submit_edit_multiview requires 'input'")
        payload: Dict[str, Any] = {"input": input}
        if prompt and prompt.strip():
            payload["prompt"] = prompt.strip()
        if model and model.strip():
            payload["model"] = model.strip()
        if extra:
            payload.update(extra)
        return self._request_json("POST", "/generation/edit-multiview", payload)

    def query_task(self, task_id: str) -> Dict[str, Any]:
        return self._request_json("GET", f"/tasks/{task_id}")

    @staticmethod
    def download_file(url: str, dest_path: os.PathLike[str] | str, timeout: int = 120) -> Path:
        dest = Path(dest_path)
        dest.parent.mkdir(parents=True, exist_ok=True)
        req = urllib.request.Request(url, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            dest.write_bytes(resp.read())
        return dest
