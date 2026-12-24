# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --factory-startup --python-exit-code 1."""

from pathlib import Path
import sys
import unittest

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from segment_comparison import compare, pair_faces


def model(points, normals, sizes):
    return points, normals, [dict(name=str(i), count=n) for i, n in enumerate(sizes)]


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        pts = np.array([[0., 0, 0], [1., 0, 0], [0., 3., 0], [0., 2., 4.]])
        self.faces = pts[[[0, 1, 2], [0, 2, 3], [3, 2, 1]]]
        # Different normals at coincident positions, as at a hard seam.
        self.normals = np.array([np.eye(3), np.eye(3)[::-1], np.eye(3)])
        self.original = model(self.faces, self.normals, [3])

    def test_permuted_split_quarter_turn_and_independent_corner_normals(self):
        rot = np.array([[0, 1, 0], [-1, 0, 0], [0, 0, 1]])
        points = self.faces[::-1][:, [2, 0, 1]] @ rot * 100 + [10, -3, 12]
        normals = self.normals[::-1][:, [2, 0, 1]] @ rot
        normals[0, 1] *= -1
        normals[1, 2] = 0
        report, (left, right) = compare(self.original, model(points, normals, [1, 2]))
        self.assertFalse(report["alignment"]["uncertain"])
        self.assertEqual(report["matched"], 3)
        self.assertEqual(report["changed_corners"], 1)
        self.assertEqual(report["unknown_corners"], 1)
        self.assertEqual([p["changed"] for p in report["split"]["parts"]], [1, 0])
        self.assertEqual(right[0, 0, 7], 180)
        self.assertEqual(left[:, 0, 8].tolist(), [2, 1, 0])
        np.testing.assert_allclose(left[::-1][:, [2, 0, 1], :3], right[:, :, :3], atol=1e-6)

    def test_reversal_and_replacement_do_not_compare_shading(self):
        points = self.faces.copy()
        points[0] = points[0, ::-1]
        points[2, 1] = [.1, .1, .1]
        report, (a, b) = compare(self.original, model(points, -self.normals, [3]))
        self.assertEqual(report["matched"], 1)
        for data in (a, b):
            self.assertEqual(data[:, 0, 6].tolist(), [2, 0, 1])
            self.assertEqual(data[:, 0, 7].tolist(), [-1, 180, -1])

    def test_duplicate_surplus_and_reverse_layer(self):
        ids = np.array([[1, 2, 3], [2, 3, 1], [1, 3, 2], [1, 1, 2], [1, 2, -1]])
        pairs, (a, b), surplus = pair_faces(ids, ids[[1, 2]])
        self.assertEqual(pairs.tolist(), [[2, 1]])
        self.assertEqual(surplus, [1, 0])
        self.assertEqual(a.tolist(), [3, 3, 0, 3, 3])
        self.assertEqual(b.tolist(), [3, 0])

    def test_seam_roundoff_does_not_lose_neighbors(self):
        points = self.faces.copy()
        points[0, 0, 0] += 1e-7
        report, _ = compare(self.original, model(points, self.normals, [1, 2]))
        self.assertEqual(report["matched"], 3)
        self.assertEqual(report["split"]["changed"], 0)

    def test_missing_flat_triangle_stays_in_unmatched_count(self):
        points = self.faces.copy()
        points[2, 0] = points[2, 1:].mean(axis=0)
        report, _ = compare(model(points, self.normals, [3]), model(points[:2], self.normals[:2], [2]))
        self.assertEqual(report["source"]["unmatched"], 1)
        self.assertEqual(report["source"]["thin_unmatched"], 1)
        self.assertEqual(report["split"]["thin_unmatched"], 0)

    def test_symmetric_alignment_warns(self):
        points = np.array([[[-1., 0, 0], [1, 0, 0], [0, 0, 1]]])
        report, _ = compare(model(points, self.normals[:1], [1]), model(points, self.normals[:1], [1]))
        self.assertTrue(report["alignment"]["uncertain"])


if __name__ == "__main__":
    tests = unittest.main(argv=[__file__], exit=False)
    if not tests.result.wasSuccessful():
        raise SystemExit(1)
