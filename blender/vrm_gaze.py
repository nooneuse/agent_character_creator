# SPDX-License-Identifier: GPL-3.0-or-later
"""Inspect structural VRM 1.0 gaze support without requiring it for release."""

DIRECTIONS = ("lookLeft", "lookRight", "lookUp", "lookDown")


def _indexed(items, index):
    return items[index] if type(index) is int and 0 <= index < len(items) else None


def bind_count(gltf, expression):
    count = 0
    for bind in expression.get("morphTargetBinds", []):
        node = _indexed(gltf.get("nodes", []), bind.get("node"))
        mesh = _indexed(gltf.get("meshes", []), node.get("mesh")) if node else None
        if mesh and bind.get("weight", 1) > 0 and any(
            _indexed(primitive.get("targets", []), bind.get("index"))
            for primitive in mesh.get("primitives", [])
        ):
            count += 1
    for field in ("textureTransformBinds", "materialColorBinds"):
        for bind in expression.get(field, []):
            if _indexed(gltf.get("materials", []), bind.get("material")) is not None:
                count += 1
    return count


def inspect_gaze(gltf):
    vrm = gltf.get("extensions", {}).get("VRMC_vrm", {})
    config = vrm.get("lookAt")
    mode = config.get("type", "bone") if config is not None else None
    human = vrm.get("humanoid", {}).get("humanBones", {})
    eyes = {}
    for key in ("leftEye", "rightEye"):
        node = human.get(key, {}).get("node")
        if _indexed(gltf.get("nodes", []), node) is not None:
            eyes[key] = node
    presets = vrm.get("expressions", {}).get("preset", {})
    bound = [key for key in DIRECTIONS if bind_count(gltf, presets.get(key, {}))]
    available = []
    if mode == "bone" and len(set(eyes.values())) == 2:
        available = list(DIRECTIONS)
    elif mode == "expression":
        available = bound.copy()

    def disabled(axis):
        return config.get("rangeMap" + axis, {}).get("outputScale") == 0

    if available:
        if disabled("HorizontalOuter") or (mode == "bone" and disabled("HorizontalInner")):
            available = [key for key in available if key not in ("lookLeft", "lookRight")]
        for direction in ("Up", "Down"):
            if disabled("Vertical" + direction) and "look" + direction in available:
                available.remove("look" + direction)

    return {
        "type": mode, "eye_nodes": eyes, "bound_expressions": bound,
        "available": available, "missing": [key for key in DIRECTIONS if key not in available],
        "status": "complete" if len(available) == 4 else "partial" if available else "unavailable",
    }
