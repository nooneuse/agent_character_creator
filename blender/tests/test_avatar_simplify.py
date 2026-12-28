# SPDX-License-Identifier: GPL-3.0-or-later
"""Run as a Blender background script."""
import sys
import unittest
from pathlib import Path

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.avatar_simplify import Surface, contacts, unsupported


def grid(n=9):
    mesh = bpy.data.meshes.new("grid")
    coords = [(i/n, j/n, 0) for i in range(n) for j in range(n)]
    faces = []
    for i in range(n-1):
        for j in range(n-1):
            a = i*n+j
            faces.extend([(a, a+n, a+1), (a+1, a+n, a+n+1)])
    mesh.from_pydata(coords, [], faces)
    mesh.update()
    uv = mesh.uv_layers.new()
    for loop in mesh.loops:
        uv.data[loop.index].uv = coords[loop.vertex_index][:2]
    obj = bpy.data.objects.new("grid", mesh)
    bpy.context.scene.collection.objects.link(obj)
    obj.vertex_groups.new(name="hips").add(list(range(n*n)), 1, 'REPLACE')
    return obj


class Tests(unittest.TestCase):
    def test_boundaries_contacts_and_weights(self):
        obj = grid()
        self.assertFalse(unsupported(obj))
        obj.vertex_groups[0].add([40], .2, 'REPLACE')
        s = Surface(obj, set(), [25])
        self.assertTrue({0, 1, 8, 40, 41, 25} <= s.pins)
        self.assertNotIn(20, s.pins)
        self.assertEqual(len(contacts([obj, grid()])), 81)
        with self.assertRaises(ValueError):
            Surface(obj, set(), [81])


if __name__ == "__main__":
    assert unittest.main(argv=[__file__], exit=False).result.wasSuccessful()
