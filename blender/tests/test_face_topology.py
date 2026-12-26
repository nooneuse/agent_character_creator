# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
import math
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.face_topology import bridge, deviation, paired_rims, replace_parts
from blender.reduce_parts import Model


def ring(count, radius):
    return [(radius*math.cos(i*2*math.pi/count), radius*math.sin(i*2*math.pi/count), 0) for i in range(count)]


class FaceTopologyTests(unittest.TestCase):
    def test_contact_counts(self):
        for m, n in [(30, 48), (31, 48), (48, 32), (32, 32)]:
            verts, faces = bridge([ring(m, 1), ring(n, 2)])
            self.assertEqual(sum(len(f) == 3 for f in faces), abs(m-n))
            self.assertEqual(sum(len(f) == 4 for f in faces), min(m, n))
            mesh = bpy.data.meshes.new("loop")
            mesh.from_pydata(verts, [], faces)
            self.assertFalse(mesh.validate())
            self.assertEqual(len(mesh.edges), m+n+max(m, n))
            bpy.data.meshes.remove(mesh)

    def test_matched_rims(self):
        a, b, c = paired_rims([(0,0,0),(1,1,0),(2,0,0)], [(0,0,0),(.5,-1,0),(1,-1,0),(2,0,0)], 24)
        self.assertEqual(len(c), 25)
        for i in (0, -1):
            self.assertEqual(a[i], b[i])
            self.assertEqual(b[i], c[i])
        with self.assertRaises(ValueError):
            paired_rims(a, reversed(b), 8)

    def test_wall_and_distance(self):
        verts, faces = bridge([[(x,y,0) for x in range(17)] for y in range(9)], closed=False)
        self.assertEqual(len(faces), 128)
        self.assertTrue(all(len(q) == 4 for q in faces))
        mesh = bpy.data.meshes.new("wall")
        mesh.from_pydata(verts, [], faces)
        a, b = [bpy.data.objects.new(k, mesh) for k in ("before", "after")]
        b.matrix_world.translation.z = .02
        for readout in deviation(a, b, samples=300).values():
            self.assertAlmostEqual(readout["p95"], .02, places=5)
        for obj in [a, b]:
            bpy.data.objects.remove(obj, do_unlink=True)
        bpy.data.meshes.remove(mesh)

    def test_write_one_piece(self):
        with TemporaryDirectory() as folder:
            src, dst = Path(folder)/"before.glb", Path(folder)/"after.glb"
            bpy.ops.export_scene.gltf(filepath=str(src), export_format="GLB")
            edit = {"Cube": ([(0,0,0),(1,0,0),(0,1,0)], [(0,1,2)], None)}
            replace_parts(src, dst, edit)
            after = Model(dst)
            mesh = after.doc["meshes"][after.nodes["Cube"]["mesh"]]
            xyz, faces = after.geometry(mesh["primitives"][0])
            self.assertEqual((len(xyz), len(faces)), (3,1))
            with self.assertRaises(ValueError):
                replace_parts(src, dst, edit)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
