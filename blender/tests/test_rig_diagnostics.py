# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_rig_diagnostics.py"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.rig_and_weight import FINGERTIPS
from blender.rig_diagnostics import apply_corrections, corrected_bones, diagnose, source_identity


class RigDiagnosticsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        work = Path(tmp.name)
        self.args = SimpleNamespace(character_blend=str(work / "character.blend"),
                                    rig_meta_json=work / "meta.json", rig_fbx=work / "rig.fbx")
        self.args.rig_meta_json.write_text('{"bbox_min_m":[0,0,0],"bbox_max_m":[1,1,2]}')
        self.args.rig_fbx.write_bytes(b"source")
        self.saved = work / "rig_corrections.json"
        self.meshes = [bpy.data.objects["Cube"]]
        self.identity = source_identity(self.args, self.meshes)
        self.bones = {
            "leftLowerArm": (Vector((0, 0, 0)), Vector((.25, 0, 0))),
            "leftHand": (Vector((.25, 0, 0)), Vector((.32, 0, 0))),
        }
        self.parents = {"leftLowerArm": None, "leftHand": "leftLowerArm"}
        self.patch = {**self.identity, "bones": {
            "leftLowerArm": {"tail": [.23, 0, 0]}, "leftHand": {"head": [.23, 0, 0]},
        }}

    def load(self, **kwargs):
        return corrected_bones(self.args, self.meshes, self.bones, self.parents, **kwargs)

    def test_sparse_corrections_repeat_without_changing_input(self):
        self.assertIs(self.load()[0], self.bones)
        self.saved.write_text(json.dumps(self.patch))
        first = self.load()[0]
        self.assertEqual(first, self.load()[0])
        self.assertEqual(first["leftHand"][0], first["leftLowerArm"][1])
        self.assertEqual(first["leftHand"][1], self.bones["leftHand"][1])
        self.assertAlmostEqual(self.bones["leftHand"][0].x, .25)
        self.assertAlmostEqual(first["leftHand"][0].x, .23)

    def test_stale_transfer_rejected_raw_inspection_still_available(self):
        self.saved.write_text(json.dumps(self.patch))
        self.args.rig_fbx.write_bytes(b"another skeleton")
        with self.assertRaisesRegex(ValueError, "source_fbx_sha256"):
            self.load()
        raw, _, info = self.load(inspect=True)
        self.assertIs(raw, self.bones)
        self.assertEqual(info["state"], "invalid")
        self.args.rig_fbx.write_bytes(b"source")
        self.args.rig_meta_json.write_text('{"bbox_min_m":[0,0,0],"bbox_max_m":[1,1,1]}')
        with self.assertRaisesRegex(ValueError, "source_geometry_sha256"):
            self.load()
        self.saved.write_text(json.dumps({**self.patch, "enabled": False}))
        self.assertIs(self.load()[0], self.bones)

    def test_geometry_fingerprint_detects_vertex_edit(self):
        original = self.meshes[0].data.vertices[0]
        before = original.co.copy()
        self.addCleanup(setattr, original, "co", before)
        original.co.z += .01
        self.assertNotEqual(source_identity(self.args, self.meshes), self.identity)

    def test_invalid_edits(self):
        for edits in ({}, {"leftHand": {"tail": [320, 0, 0]}}, {"badName": {"tail": [0, 0, 1]}}, {"leftHand": {"roll": 1}},
                      {"leftHand": {"head": [0, 0, 0]}}, {"leftHand": {"tail": [.25, 0, 0]}},
                      {"leftHand": {"tail": [float("nan"), 0, 0]}}, {"leftHand": {"tail": [True, 0, 0]}}):
            with self.subTest(edits=edits), self.assertRaises(ValueError):
                apply_corrections(self.bones, self.parents, self.identity, {**self.patch, "bones": edits})

    def test_cluster_detected_without_groups_and_distance_scales_with_character(self):
        tips = FINGERTIPS["left"]
        for scale in (.5, 2):
            bones = {k: (a * scale, b * scale) for k, (a, b) in self.bones.items()}
            for name in tips:
                bones[name] = (Vector((.4, 0, 0)) * scale, Vector((.42, 0, 0)) * scale)
            parents = {**self.parents, **dict.fromkeys(tips, "leftHand")}
            raw = diagnose(bones, parents, {"left": tips}, {"left": []}, 1.5 * scale)
            self.assertNotIn("nearest_hand_vertex_m", raw["leftHand"])
            self.assertTrue(all("clustered_fingers" in raw[name]["flags"] for name in tips))
            marked = diagnose(bones, parents, {"left": tips}, {"left": [Vector((0, 0, 0))]}, 1.5 * scale)
            self.assertIn("off_hand", marked["leftHand"]["flags"])
            self.assertAlmostEqual(marked["leftHand"]["nearest_hand_vertex_m"], .25 * scale)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
