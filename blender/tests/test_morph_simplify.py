# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.tests.test_avatar_simplify import grid
from blender.morph_simplify import MorphSurface, compatible
from blender.reduce_avatar import simplify


def fixture():
    obj = grid()
    obj.shape_key_add(name="Basis")
    key = obj.shape_key_add(name="smile")
    key.value = 0
    for pt in key.data:
        pt.co.z = pt.co.y * .15
    recipe = dict(names=["smile"], weights=[[0.], [.5], [1.]], labels=["basis", "half", "full"])
    return obj, key, recipe


class MorphTests(unittest.TestCase):
    def test_linear_key_survives(self):
        obj, key, recipe = fixture()
        self.assertTrue(compatible(obj, recipe))
        plan = dict(counts={obj.name: 128}, budgets={obj.name: 96}, planned=96,
                    morphs={obj.name: recipe}, pins={}, auto=[obj.name])
        report = simplify({obj.name: obj}, plan)[obj.name]
        self.assertEqual(report["actual"], 96)
        self.assertLessEqual(report["peak_error"], report["error_limit"])
        for pt in obj.data.shape_keys.key_blocks["smile"].data:
            self.assertAlmostEqual(pt.co.z, pt.co.y*.15)

    def test_reject_missing_keys_and_pin_peak(self):
        obj, key, recipe = fixture()
        self.assertFalse(compatible(obj, dict(recipe, names=["other"])))
        key.data[40].co.z += .4
        s = MorphSurface(obj, set(), [], recipe)
        self.assertIn(s.collapse(40, 41), ("pose-error", "pose-flip"))
        self.assertEqual(len(s.faces), 128)


if __name__ == "__main__":
    assert unittest.main(argv=[__file__], exit=False).result.wasSuccessful()
