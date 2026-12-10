# SPDX-License-Identifier: Apache-2.0
"""Synchronous OpenAI Images API adapter."""

from __future__ import annotations

import base64
import json
import mimetypes
import urllib.request
from pathlib import Path
from urllib.request import urlopen

MODELS = (
    "gpt-image-2.6-sunburst",
    "gpt-image-2.6-flare",
    "gpt-image-2.5-sunburst",
    "gpt-image-2.5-flare",
    "gpt-image-2",
)
DEFAULT_MODEL = MODELS[0]


class OpenAIImageClient:
    def __init__(self, api_key: str, base_url: str, timeout: int = 300) -> None:
        self._api_key = api_key
        root = base_url.rstrip("/")
        self.base_url = root if root.endswith("/v1") else f"{root}/v1"
        self.timeout = timeout

    def build_request(
        self, prompt: str, model: str, size: str, reference_paths: list[Path], client_request_id: str
    ) -> urllib.request.Request:
        payload = {"prompt": prompt, "model": model, "size": size, "n": 1, "output_format": "png"}
        endpoint = "generations"
        if reference_paths:
            endpoint = "edits"
            images = []
            for path in reference_paths:
                mime = mimetypes.guess_type(path.name)[0]
                if mime not in ("image/png", "image/jpeg", "image/webp"):
                    raise ValueError("GPT Image 参考图须为 PNG、JPEG 或 WebP。")
                prefix = f"data:{mime};base64,"
                encoded_length = 4 * ((path.stat().st_size + 2) // 3)
                if len(prefix) + encoded_length > 20 * 1024 * 1024:
                    raise ValueError("GPT Image 参考图过大，请压缩后重试。")
                encoded = base64.b64encode(path.read_bytes()).decode("ascii")
                images.append({"image_url": prefix + encoded})
            payload["images"] = images
        return urllib.request.Request(
            f"{self.base_url}/images/{endpoint}",
            data=json.dumps(payload).encode("utf-8"),
            headers={
                "Authorization": f"Bearer {self._api_key}",
                "Content-Type": "application/json",
                "X-Client-Request-Id": client_request_id,
            },
            method="POST",
        )

    def generate(self, request: urllib.request.Request) -> tuple[bytes, str]:
        with urlopen(request, timeout=self.timeout) as response:
            request_id = response.headers.get("x-request-id", "")
            body = json.load(response)
        images = body.get("data") if isinstance(body, dict) else None
        first = images[0] if isinstance(images, list) and images else None
        encoded = first.get("b64_json") if isinstance(first, dict) else None
        if not isinstance(encoded, str) or not encoded:
            raise ValueError("OpenAI Images API 响应没有图像。")
        image = base64.b64decode(encoded, validate=True)
        if not image.startswith(b"\x89PNG\r\n\x1a\n"):
            raise ValueError("OpenAI Images API 响应不是 PNG 图像。")
        return image, request_id
