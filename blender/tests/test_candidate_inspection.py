# SPDX-License-Identifier: GPL-3.0-or-later
"""Run in Blender with --factory-startup --python-exit-code 1."""

from pathlib import Path
import sys
import tempfile
import unittest

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from candidate_inspection import make_copy, normal_report, topology, verify


class CandidateTests(unittest.TestCase):
    def test_corner_normals_preserve_quads_and_custom_shading(self):
        mesh = bpy.data.meshes.new("quad")
        self.addCleanup(bpy.data.meshes.remove, mesh)
        mesh.from_pydata([(0,0,0), (1,0,0), (1,1,0), (0,1,0)], [], [(0,1,2,3)])
        mesh.update()
        self.assertEqual(normal_report(mesh)[1], [0])
        mesh.polygons[0].use_smooth = True
        mesh.normals_split_custom_set([(0,0,1), (1,0,.1), (0,0,1), (.2,0,-1)])
        mesh.update()
        before = [tuple(c.vector) for c in mesh.corner_normals]
        report, levels = normal_report(mesh)
        self.assertTrue(report["custom"])
        self.assertEqual((report["corners"], report["opposed"], report["grazing"]), (4, 1, 1))
        self.assertEqual(report["opposed_faces"], [0])
        self.assertEqual(report["grazing_faces"], [])
        self.assertEqual(levels, [3])
        self.assertEqual(before, [tuple(c.vector) for c in mesh.corner_normals])

    def test_degenerate_normals_are_unmeasured(self):
        mesh = bpy.data.meshes.new("line")
        self.addCleanup(bpy.data.meshes.remove, mesh)
        mesh.from_pydata([(0,0,0), (1,0,0), (2,0,0)], [], [(0,1,2)])
        mesh.update()
        report, levels = normal_report(mesh)
        self.assertEqual(report["unknown"], 3)
        self.assertEqual(levels, [1])

    def test_only_shared_edges_connect_islands(self):
        points = [(0, 0, 0), (1, 0, 0), (0, 1, 0), (-1, 0, 0), (0, -1, 0),
                  (0, 0, 1), (0, 0, -1), (5, 0, 0)]
        faces = [(0, 1, 2), (0, 3, 4), (0, 2, 5), (2, 0, 6)]
        report, labels = topology("parts", points, faces, [(f, i) for i, f in enumerate(faces)], 3)
        self.assertEqual(labels, [3, 4, 3, 3])
        self.assertEqual(report["loose_vertices"], 1)
        self.assertEqual(report["single_vertex_links"][0]["vertex"], 0)
        self.assertEqual(report["nonmanifold_edges"], [(0, 2)])
        self.assertEqual(report["boundary_edges"], 9)

    def test_same_two_vertices_without_shared_edge_are_not_a_single_link(self):
        points = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0), (2, 0, 0), (0, 2, 0)]
        faces = [(0, 1, 2, 3), (0, 4, 2, 5)]
        result, _ = topology("two", points, faces, [], 0)
        self.assertEqual(len(result["vertex_contacts"]), 2)
        self.assertEqual(result["single_vertex_links"], [])

    def test_roundtrip_checks_coordinates_winding_and_multiplicity(self):
        coords = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        faces = [(0, 1, 2), (0, 2, 3)]
        src = coords, faces
        verify(src, (coords, [(2, 3, 0), (1, 2, 0)]))
        for bad in [(coords, [(0, 2, 1), (0, 2, 3)]), (coords, faces[:1] * 2), (coords, faces[:1]),
                    (coords[1:] + coords[1:2], faces), (coords[:3] + [(0, 1, .01)], faces)]:
            with self.assertRaises(ValueError):
                verify(src, bad)

    def test_export_modes_keep_coincident_vertices_and_account_for_exclusions(self):
        pts = [(0, 0, 0), (1, 0, 0), (1, 1, 0), (0, 1, 0)]
        meshes = [(name, pts, [(0, 1, 2, 3)], [((0, 1, 2), 0), ((0, 2, 3), 0)]) for name in ("A", "B")]
        with tempfile.TemporaryDirectory() as tmp:
            for mode, objects, polys in [("joined", 1, 2), ("triangulated", 2, 4), ("single", 1, 4)]:
                report = make_copy(meshes, mode, Path(tmp))
                self.assertEqual((report["mesh_objects"], report["polygons"], report["vertices"]), (objects, polys, 8))
            meshes[0][3].extend([((1, 2, 0), 1), ((0, 0, 1), 2)])
            report = make_copy(meshes, "single", Path(tmp))
            self.assertEqual([item["reason"] for item in report["excluded"]], ["same_winding_duplicate", "zero_area"])


if __name__ == "__main__":
    tests = unittest.main(argv=[__file__], exit=False)
    if not tests.result.wasSuccessful():
        raise SystemExit(1)
