# SPDX-License-Identifier: GPL-3.0-or-later
"""Check gaze from exported GLB data without loading a scene."""
import json
import struct
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.export_release import _inspect_release_vrm
from blender.expressions_vrm import EXPRESSION_PRESETS, _inspect_vrm_binary
from blender.vrm_gaze import DIRECTIONS, inspect_gaze


class GazeTests(unittest.TestCase):
    def setUp(self):
        self.look = {"type": "bone"}
        self.eyes = {}
        self.presets = {}
        self.vrm = {"lookAt": self.look, "humanoid": {"humanBones": self.eyes},
                    "expressions": {"preset": self.presets}}
        self.data = {"extensions": {"VRMC_vrm": self.vrm}, "nodes": [{}, {}, {"mesh": 0}],
                     "materials": [{}], "accessors": [{"count": 3}, {"count": 3}],
                     "meshes": [{"primitives": [{"attributes": {"POSITION": 0},
                                                 "targets": [{"POSITION": 1}]}]}]}
        self.expression = {"morphTargetBinds": [{"node": 2, "index": 0, "weight": 1}]}

    def test_requires_two_distinct_in_range_eye_nodes(self):
        self.presets.update(dict.fromkeys(DIRECTIONS, self.expression))
        for pair in [(), (0,), (0, 0), (0, -1), (0, 7)]:
            self.eyes.clear()
            for name, node in zip(("leftEye", "rightEye"), pair):
                self.eyes[name] = {"node": node}
            self.assertEqual(inspect_gaze(self.data)["status"], "unavailable")
        self.eyes.update(leftEye={"node": 0}, rightEye={"node": 1})
        self.assertEqual(inspect_gaze(self.data)["status"], "complete")
        del self.vrm["lookAt"]
        self.assertEqual(inspect_gaze(self.data)["status"], "unavailable")

    def test_disabled_range_empty_and_invalid_binds(self):
        self.look.update(type="expression", rangeMapVerticalDown={"outputScale": 0})
        self.presets.update(lookLeft=self.expression, lookRight={}, lookDown=self.expression,
                            lookUp={"morphTargetBinds": [{"node": 2, "index": 1, "weight": 1},
                                                         {"node": 2, "index": 0, "weight": 0}]})
        gaze = inspect_gaze(self.data)
        self.assertEqual(gaze["available"], ["lookLeft"])
        self.assertEqual(gaze["status"], "partial")
        self.presets["lookUp"] = {"textureTransformBinds": [{"material": 0, "offset": [.1, 0]}]}
        self.assertEqual(inspect_gaze(self.data)["available"], ["lookLeft", "lookUp"])

    def test_preview_and_release_do_not_count_gaze_towards_core_presets(self):
        self.look["type"] = "expression"
        self.presets.update(dict.fromkeys(DIRECTIONS, self.expression))
        for name, _, _ in EXPRESSION_PRESETS:
            if name != "aa":
                self.presets[name] = self.expression
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "test.vrm"
            chunk = json.dumps(self.data).encode()
            chunk += b" " * (-len(chunk) % 4)
            path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 20 + len(chunk), len(chunk), b"JSON") + chunk)
            for inspect in (_inspect_vrm_binary, _inspect_release_vrm):
                result = inspect(str(path))
                if inspect is _inspect_release_vrm:
                    self.assertEqual(result["triangles"], 1)
                self.assertEqual(result["base_expression_count"], 12)
                self.assertEqual(result["bound_expression_count"], 16)
                self.assertEqual(result["gaze"]["status"], "complete")


if __name__ == "__main__":
    tests = unittest.main(argv=[__file__], exit=False)
    if not tests.result.wasSuccessful():
        sys.exit(1)
