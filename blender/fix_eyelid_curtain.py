# SPDX-License-Identifier: GPL-3.0-or-later
"""Read-only lookup for existing eyelid rigs. New expression shapes follow the approved art."""

import bpy
from face_geometry import face_mesh, head_meshes


def _find_head_skin_mesh() -> bpy.types.Object:
    skin = face_mesh(head_meshes())
    required = {"blink", "blinkLeft", "blinkRight"}
    if skin is None or not skin.data.shape_keys or not required.issubset(skin.data.shape_keys.key_blocks.keys()):
        raise RuntimeError("Could not locate a unique face skin mesh with blink/blinkLeft/blinkRight shape keys")
    return skin


if __name__ == "__main__":
    raise SystemExit("Legacy eyelid template retired. Use the art-directed Stage 6 task.")
