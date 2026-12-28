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
    def test_cross_piece_and_folded_uv(self):
        from blender.avatar_simplify import world_key
        obj = grid()
        mesh = obj.data
        shared = {world_key(mesh.vertices[i].co) for i in (41, 49, 50)}
        s = Surface(obj, shared, [])
        self.assertEqual(s.collapse(40, 41), "contact")
        self.assertEqual(len(s.faces), 128)
        for loop in mesh.loops:
            if loop.vertex_index == 40:
                mesh.uv_layers[0].data[loop.index].uv = (1, 1)
        s = Surface(obj, set(), [])
        self.assertEqual(s.collapse(40, 41), "uv-fold")
        self.assertEqual(len(s.faces), 128)

    def test_reduce_and_donate(self):
        from blender.reduce_avatar import simplify
        obj, other = grid(), grid()
        other.location.x = 3
        bpy.context.view_layer.update()
        names = [obj.name, other.name]
        plan = dict(counts=dict.fromkeys(names, 128), budgets=dict.fromkeys(names, 110),
                    planned=220, auto=names, pins={other.name: list(range(81))})
        rows = simplify({o.name: o for o in (obj, other)}, plan)
        self.assertEqual(rows[obj.name]["actual"], 92)
        self.assertEqual(len(obj.data.polygons), 92)
        self.assertEqual(len(other.data.polygons), 128)
        for loop in obj.data.loops:
            v = obj.data.vertices[loop.vertex_index]
            self.assertEqual(tuple(obj.data.uv_layers[0].data[loop.index].uv), v.co[:2])
            self.assertEqual(v.groups[0].weight, 1)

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
