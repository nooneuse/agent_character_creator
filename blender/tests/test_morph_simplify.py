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
    def test_material_border_and_moving_keys_survive(self):
        import bpy
        obj, key, recipe = fixture()
        for name in ("skin", "mouth"):
            obj.data.materials.append(bpy.data.materials.new(name))
        for f in obj.data.polygons:
            f.material_index = int(f.center.x > 4/9)
        s = MorphSurface(obj, set(), [], recipe)
        boundary = set(range(36, 45))
        self.assertTrue(boundary <= s.split)
        s.initialize()
        self.assertLess(s.reduce(96), 128)
        indices = s.apply(obj)
        self.assertTrue(boundary <= set(indices))
        for f in obj.data.polygons:
            self.assertEqual(f.material_index, int(f.center.x > 4/9))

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

    def test_protects_closing_edge_and_combined_motion(self):
        obj, key, recipe = fixture()
        second = obj.shape_key_add(name="blink", from_mix=False)
        second.value = 0
        for p in second.data:
            p.co.y *= .2
        second.data[40].co.x -= .18
        mixed = dict(names=["smile", "blink"], weights=[[0., 0.], [.5, .5], [1., 1.]],
                     labels=["open", "transition", "peak"])
        s = MorphSurface(obj, set(), [], mixed)
        s.initialize()
        original = {i for i in range(81) if i % 9 in (0, 8) or i // 9 in (0, 8)}
        s.reduce(96)
        indices = s.apply(obj)
        self.assertTrue(original <= set(indices))
        self.assertIn(40, indices)
        self.assertTrue(s.rejected["pose-flip"] or s.rejected["pose-error"])

    def test_never_reduces_unknown_driver(self):
        obj, key, recipe = fixture()
        key.driver_add("value")
        self.assertFalse(compatible(obj, recipe))

    def test_reject_missing_keys_and_pin_peak(self):
        obj, key, recipe = fixture()
        self.assertFalse(compatible(obj, dict(recipe, names=["other"])))
        key.data[40].co.z += .4
        s = MorphSurface(obj, set(), [], recipe)
        self.assertIn(s.collapse(40, 41), ("pose-error", "pose-flip"))
        self.assertEqual(len(s.faces), 128)


if __name__ == "__main__":
    assert unittest.main(argv=[__file__], exit=False).result.wasSuccessful()
