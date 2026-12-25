# SPDX-License-Identifier: GPL-3.0-or-later
"""Scale only disposable copies of opaque colour textures, outside the saved scene."""
from __future__ import annotations

import json
from pathlib import Path
import sys
import tempfile

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from server.release_textures import optimize  # noqa: E402


def encode(data, mime, limit, quality):
    with tempfile.TemporaryDirectory() as scratch:
        src = Path(scratch) / ("source.png" if mime == "image/png" else "source.jpg")
        src.write_bytes(data)
        image = bpy.data.images.load(str(src), check_existing=False)
        try:
            w, h = image.size
            if min(w, h) < 1:
                raise ValueError("无法解码 VRM 贴图。")
            scale = min(1, limit / max(w, h)) if limit else 1
            original = [w, h]
            target = [max(1, round(x * scale)) for x in original]
            # Keep the original encoding unless the user requests a resize or JPEG quality.
            if target == original and not quality:
                return data, mime, original, original
            if target != original:
                image.scale(*target)
            jpeg = bool(quality) or mime == "image/jpeg"
            dst = Path(scratch) / ("scaled.jpg" if jpeg else "scaled.png")
            image.file_format = "JPEG" if jpeg else "PNG"
            image.save(filepath=str(dst), quality=quality or 95, save_copy=True)
            result = dst.read_bytes()
            if not result.startswith(b"\xff\xd8" if jpeg else b"\x89PNG"):
                raise ValueError("贴图编码格式异常。")
            return result, "image/jpeg" if jpeg else "image/png", original, target
        finally:
            bpy.data.images.remove(image)


if __name__ == "__main__":
    source, target, options, report = sys.argv[sys.argv.index("--") + 1:]
    result = optimize(Path(source), Path(target), json.loads(options), encode)
    Path(report).write_text(json.dumps(result), encoding="utf-8")
