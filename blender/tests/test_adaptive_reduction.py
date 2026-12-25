# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender --background --factory-startup --python-exit-code 1 --python <this file>."""
import sys
import unittest
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.reduce_parts import collapse, topology


class AdaptiveTests(unittest.TestCase):
    def setUp(self):
        side = 16
        self.vertices = np.array([(x / side, y / side, 0) for x in range(side) for y in range(side)])
        faces = []
        for i in range(side - 1):
            for j in range(side - 1):
                k = side*i+j
                faces.extend([(k, k+1, k+side), (k+1, k+1+side, k+side)])
        self.faces = np.array(faces)

    def test_edge_and_local_landmarks_survive(self):
        mask = np.zeros(len(self.vertices), dtype=np.uint8)
        mask[100:110] = 255
        mask[117:125] = 190
        x, y = collapse(self.vertices, self.faces, .45, mask)
        self.assertLess(len(y), len(self.faces))
        self.assertEqual(topology(x, y), topology(self.vertices, self.faces))
        self.assertTrue(set(map(tuple, self.vertices[100:110])).issubset(map(tuple, x)))

    def test_invalid_or_fully_locked(self):
        with self.assertRaises(ValueError):
            collapse(self.vertices, self.faces, .5, np.array([0]))
        x, y = collapse(self.vertices, self.faces, .5, np.full(len(self.vertices), 255))
        np.testing.assert_array_equal(y, self.faces)
        np.testing.assert_array_equal(x, self.vertices)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
