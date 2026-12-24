# SPDX-License-Identifier: GPL-3.0-or-later
"""Stage 5. Inspect world-space bones before creating the deform rig."""

import hashlib
import json
import math
from pathlib import Path

import numpy as np
from mathutils import Vector, kdtree

from blender.foot_inspection import inspect_feet
from blender.rig_overlay import render_overlays


def source_identity(args, meshes):
    # Bind to actual local geometry and normalization, independent of textures and Blend save dates.
    meta = json.loads(Path(args.rig_meta_json).read_text(encoding="utf-8"))
    geometry = hashlib.sha256()
    for key in ("bbox_min_m", "bbox_max_m"):
        geometry.update(np.asarray(meta[key], dtype="<f8").tobytes())
    for obj in sorted(meshes, key=lambda obj: obj.name):
        vertices = np.empty(len(obj.data.vertices) * 3, dtype="<f4")
        obj.data.vertices.foreach_get("co", vertices)
        geometry.update(len(vertices).to_bytes(8, "little"))
        geometry.update(np.asarray(obj.matrix_world, dtype="<f4").tobytes())
        geometry.update(vertices.tobytes())
        corners = np.empty(len(obj.data.loops), dtype="<i4")
        obj.data.loops.foreach_get("vertex_index", corners)
        geometry.update(len(corners).to_bytes(8, "little"))
        geometry.update(corners.tobytes())
    return {
        "version": 1,
        "coordinate_space": "blender_world_meters",
        "source_fbx_sha256": hashlib.sha256(Path(args.rig_fbx).read_bytes()).hexdigest(),
        "source_geometry_sha256": geometry.hexdigest(),
    }


def _continuous(parent):
    # Shoulder, hip and knuckle branches have intentionally offset origins.
    return parent and parent not in ("hips", "upperChest", "leftHand", "rightHand")


def apply_corrections(bones, parents, identity, patch):
    if not isinstance(patch, dict) or patch.keys() - identity.keys() - {"bones", "enabled"}:
        raise ValueError("Invalid rig_corrections.json fields")
    for key, value in identity.items():
        if type(patch.get(key)) is not type(value) or patch[key] != value:
            raise ValueError(f"rig_corrections.json: {key} mismatch. Disable corrections and run inspect-rig again.")
    edits = patch.get("bones")
    if not isinstance(edits, dict) or not edits:
        raise ValueError("Expected non-empty bones in rig_corrections.json")
    # Catch unit errors (e.g. coordinates supplied in mm) without imposing human proportions.
    points = np.array([point for pair in bones.values() for point in pair])
    span = np.linalg.norm(np.ptp(points, axis=0))
    result = bones.copy()
    for name, changes in edits.items():
        if name not in bones or not isinstance(changes, dict) or not changes or changes.keys() - {"head", "tail"}:
            raise ValueError(f"Invalid rig correction for {name}")
        pair = list(bones[name])
        for key, coords in changes.items():
            if not isinstance(coords, list) or len(coords) != 3 or not all(
                type(c) in (int, float) and math.isfinite(c) for c in coords
            ):
                raise ValueError(f"Expected three finite coordinates for {name}.{key}")
            pair[0 if key == "head" else 1] = Vector(coords)
        length = (pair[1] - pair[0]).length
        if not math.isfinite(length) or length < 1e-5 or length > span:
            raise ValueError(f"Invalid corrected bone length: {name}")
        result[name] = tuple(pair)
    for child, parent in parents.items():
        if _continuous(parent) and ("tail" in edits.get(parent, {}) or "head" in edits.get(child, {})):
            if (result[parent][1] - result[child][0]).length > 1e-5:
                raise ValueError(f"Disconnected joint: {parent}.tail and {child}.head must match")
    return result


def corrected_bones(args, meshes, bones, parents, *, inspect=False):
    path = Path(args.character_blend).with_name("rig_corrections.json")
    candidate = getattr(args, "corrections", None)
    if candidate:
        path = Path(candidate)
    identity = source_identity(args, meshes) if inspect or path.exists() else None
    if not path.exists() and not candidate:
        return bones, identity, {"state": "none"}
    try:
        patch = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(patch, dict) and patch.get("enabled") is False:
            return bones, identity, {"state": "disabled"}
        if not isinstance(patch, dict) or patch.get("enabled", True) is not True:
            raise ValueError("Invalid rig_corrections.json enabled flag")
        result = apply_corrections(bones, parents, identity, patch)
        digest = hashlib.sha256(json.dumps(patch["bones"], sort_keys=True).encode()).hexdigest()
        return result, identity, {"state": "applied", "bones": sorted(patch["bones"]),
                                  "edits_sha256": digest, **identity}
    except (ValueError, OverflowError) as exc:
        if not inspect or candidate:
            raise
        # Stale corrections must never hide the raw inspection or silently enter transfer.
        return bones, identity, {"state": "invalid", "error": str(exc)}


def diagnose(bones, parents, fingertips, hands, height):
    records = {}
    for name, (head, tail) in bones.items():
        parent = parents[name]
        length = (tail - head).length
        record = records[name] = dict(head=list(head), tail=list(tail), parent=parent, length_m=length, flags=[])
        if _continuous(parent):
            a, b = bones[parent]
            gap = (head - b).length
            record["joint_gap_m"] = gap
            if gap > height * .003:
                record["flags"].append("joint_gap")
            if length < (a - b).length * .15:
                record["flags"].append("short_segment")
        if name.startswith(("left", "right")):
            other = "right" + name[4:] if name.startswith("left") else "left" + name[5:]
            if other in bones:
                a, b = bones[other]
                if max(length, (b - a).length) > 2 * min(length, (b - a).length):
                    record["flags"].append("asymmetric_length")

    for side, tips in fingertips.items():
        points = hands[side]
        if points:
            tree = kdtree.KDTree(len(points))
            for i, point in enumerate(points):
                tree.insert(point, i)
            tree.balance()
        spread = max((bones[a][0] - bones[b][0]).length for a in tips for b in tips)
        wrist = side + "Hand"
        records[wrist]["distal_spread_m"] = spread
        for name in (wrist, *tips):
            record = records[name]
            if name != wrist and spread < height * .01:
                record["flags"].append("clustered_fingers")
            if points:
                distance = tree.find(bones[name][0])[2]
                record["nearest_hand_vertex_m"] = distance
                if distance > height * (.035 if name == wrist else .018):
                    record["flags"].append("off_hand")
    for name, record in records.items():
        flags = record["flags"]
        record["severity"] = "alert" if {"clustered_fingers", "off_hand"} & set(flags) else "review" if flags else "ok"
    return records


def inspect_rig(args, meshes, groups, issues, raw, parents, fingertips, bounds, coverage):
    current, identity, correction = corrected_bones(args, meshes, raw, parents, inspect=True)
    hands = {
        side: [obj.matrix_world @ v.co for obj in meshes if groups.get(obj.name) == side + "_hand"
               for v in obj.data.vertices]
        for side in fingertips
    }
    out = Path(args.out_dir)
    out.mkdir(parents=True, exist_ok=True)
    height = bounds[1].z - bounds[0].z
    from blender.rig_plan import inventory
    report = {
        "mesh_inventory": inventory(meshes),
        **identity, "correction": correction, "height_m": height, "rig_groups": groups,
        "rig_group_coverage": coverage or None,
        "hand_vertices": {side: len(points) for side, points in hands.items()}, "mesh_issues": issues,
        "raw": diagnose(raw, parents, fingertips, hands, height),
    }
    if current is not raw:
        report["corrected"] = diagnose(current, parents, fingertips, hands, height)
    report["feet"] = inspect_feet(meshes, report)
    render_overlays(out, report, meshes, groups, hands, bounds)
    (out / "rig_diagnostics.json").write_text(json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8")
