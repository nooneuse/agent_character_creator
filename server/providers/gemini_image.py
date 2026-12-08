# SPDX-License-Identifier: Apache-2.0
"""Google Gemini native image generation & editing adapter (REST v1beta)."""

from __future__ import annotations

import base64
import json
import mimetypes
import os
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from server.settings_store import SettingsStore


DEFAULT_BASE_URL = "https://generativelanguage.googleapis.com"


def load_api_key(key_file: Optional[str] = None) -> str:
    return SettingsStore().resolve_provider_key("gemini", explicit_key_file=key_file)


class GeminiImageClient:
    """Thin stdlib HTTP client for Gemini native generateContent image endpoints."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
    ) -> None:
        settings = SettingsStore()
        self._api_key = api_key or load_api_key()
        resolved_base = base_url or settings.resolve_provider_base_url("gemini") or DEFAULT_BASE_URL
        self.base_url = resolved_base.rstrip("/")
        self.timeout = timeout

    def generate_image(
        self,
        prompt: str,
        reference_paths: Optional[List[os.PathLike[str] | str]] = None,
        model: str = "gemini-2.5-flash-image",
        aspect_ratio: Optional[str] = "3:4",
    ) -> Tuple[bytes, str, str]:
        """Generate or edit an image using Gemini native responseModalities=['TEXT', 'IMAGE']."""
        if not prompt or not prompt.strip():
            raise ValueError("Gemini generate_image requires a non-empty prompt")

        parts: List[Dict[str, Any]] = []
        for ref_item in reference_paths or []:
            p = Path(ref_item)
            if not p.is_file():
                raise FileNotFoundError(f"Reference image not found: {p}")
            mime_type = mimetypes.guess_type(p.name)[0] or "image/png"
            b64 = base64.b64encode(p.read_bytes()).decode("ascii")
            parts.append({"inlineData": {"mimeType": mime_type, "data": b64}})
        parts.append({"text": prompt.strip()})

        gen_cfg: Dict[str, Any] = {"responseModalities": ["TEXT", "IMAGE"]}
        if aspect_ratio and aspect_ratio.strip():
            gen_cfg["imageConfig"] = {"aspectRatio": aspect_ratio.strip()}

        payload: Dict[str, Any] = {
            "contents": [{"parts": parts}],
            "generationConfig": gen_cfg,
        }
        model_id = (model or "gemini-2.5-flash-image").strip()
        url = f"{self.base_url}/v1beta/models/{model_id}:generateContent"
        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
            "Accept": "application/json",
        }
        req = urllib.request.Request(
            url, data=json.dumps(payload).encode("utf-8"), headers=headers, method="POST"
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            err_body = exc.read().decode("utf-8", errors="replace")
            raise RuntimeError(f"Gemini HTTP {exc.code} on {model_id}: {err_body}") from exc

        candidates = body.get("candidates") or []
        if not candidates:
            raise RuntimeError(f"Gemini returned no candidates: {body}")

        resp_parts = (candidates[0].get("content") or {}).get("parts") or []
        img_bytes: Optional[bytes] = None
        img_mime = "image/png"
        texts: List[str] = []

        for part in resp_parts:
            if not isinstance(part, dict):
                continue
            inline = part.get("inlineData") or part.get("inline_data")
            if isinstance(inline, dict) and inline.get("data") and img_bytes is None:
                img_bytes = base64.b64decode(inline["data"])
                img_mime = str(inline.get("mimeType") or inline.get("mime_type") or "image/png")
            elif isinstance(part.get("text"), str) and part["text"].strip():
                texts.append(part["text"].strip())

        if not img_bytes:
            msg = " ".join(texts) or json.dumps(body, ensure_ascii=False)[:400]
            raise RuntimeError(f"Gemini response did not contain an image: {msg}")

        return img_bytes, img_mime, "\n".join(texts)
