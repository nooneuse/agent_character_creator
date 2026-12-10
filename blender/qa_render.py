# SPDX-License-Identifier: GPL-3.0-or-later
"""Render every pose in a QA sheet with the same engine."""

import sys

import bpy


def render_qa_frames(scene, frame_paths, engine="auto"):
    """frame_paths() sets up each pose and yields its PNG path again on retry."""
    original_engine = scene.render.engine
    original_path = scene.render.filepath
    cycles_settings = None
    try:
        if engine != "cycles":
            for eevee in ("BLENDER_EEVEE_NEXT", "BLENDER_EEVEE"):
                try:
                    scene.render.engine = eevee
                except (TypeError, RuntimeError):  # Identifier differs between Blender versions.
                    continue
                break
            else:
                if engine == "eevee":
                    raise RuntimeError("Eevee is unavailable in this Blender build")
                engine = "cycles"

        while True:
            if engine == "cycles":
                scene.render.engine = "CYCLES"
                cycles_settings = scene.cycles.device, scene.cycles.samples
                scene.cycles.device = "CPU"
                scene.cycles.samples = 12
            paths = []
            for path in frame_paths():
                scene.render.filepath = path
                try:
                    if bpy.ops.render.render(write_still=True) != {"FINISHED"}:
                        raise RuntimeError("Render cancelled")
                except RuntimeError as exc:
                    if engine != "auto":
                        raise
                    print(f"Eevee QA render failed ({exc}). Rendering the sheet with Cycles CPU.", file=sys.stderr)
                    engine = "cycles"
                    break
                paths.append(path)
            else:
                return paths
    finally:
        if cycles_settings is not None:
            scene.cycles.device, scene.cycles.samples = cycles_settings
        scene.render.engine = original_engine
        scene.render.filepath = original_path
