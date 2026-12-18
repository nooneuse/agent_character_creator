# SPDX-License-Identifier: GPL-3.0-or-later
import sys
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.uv_inspection import atlas_ids, atlas_preview, inspect_uv, measure
from blender.texture_parts import Uncertain
from blender.texture_check import SIZE, inspect_view, project, read_rgb, signature, write_png


class TestTextureCheck(unittest.TestCase):
    def test_area_density_and_zero_uv(self):
        uv = np.array([[[0., 0], [.5, 0], [0, .5]], [[1., 0], [1, 0], [1, 1]]])
        xyz = np.array([[[0., 0, 0], [1, 0, 0], [0, 1, 0]]] * 2)
        owners = np.array([1, 2])
        before = measure(xyz, owners, ["one", "two"])
        self.assertEqual(before[0]["surface_share"], .5)
        self.assertNotIn("uv_area", before[0])
        one, two = measure(xyz, owners, ["one", "two"], uv, [4000, 1000])
        self.assertEqual(one["uv_area"], .125)
        self.assertEqual(one["texels_per_mm"], 1)
        self.assertEqual(two["collapsed"], 1)
        self.assertEqual(two["texels_per_mm"], 0)

    def test_atlas_origin_shared_edges_and_stacked_islands(self):
        uv = np.array([[[0., 0], [1, 0], [0, 1]], [[1., 1], [1, 0], [0, 1]]])
        ids = atlas_ids(uv, [1, 2], 16)
        self.assertTrue((ids > 0).all())
        self.assertEqual(ids[15, 0], 1)
        self.assertEqual(ids[0, 15], 2)
        stacked = atlas_ids(uv[[0, 0, 1]], [1, 1, 2], 16)
        np.testing.assert_array_equal(stacked == -1, ids == 1)
        self.assertIsNone(atlas_ids(np.repeat(uv[:1], 80, axis=0), [1]*80, 16))

    def test_color_preview_and_owner_ids(self):
        uv = np.array([[[0., 0], [1, 0], [0, 1]]])
        xyz = np.array([[[0., 0, 0], [1, 0, 0], [0, 1, 0]]])
        args = ({"uv_source": "texture", "texture": "test.glb"}, xyz, np.array([1]), ["wing"], 16)
        with patch("blender.uv_inspection.read_uv", return_value=(uv, [2048, 2048])):
            result, labels = inspect_uv(*args)
        preview = atlas_preview(labels, result["parts"])
        self.assertEqual(result["resolution"], [2048, 2048])
        self.assertEqual(result["parts"][0]["texels_per_mm"], 2.048)
        self.assertEqual(list(preview[-1, 0]), result["parts"][0]["color"])
        self.assertEqual(list(preview[0, -1]), [255, 255, 255])
        with patch("blender.uv_inspection.read_uv", side_effect=Uncertain("ambiguous")):
            result, labels = inspect_uv(*args)
        self.assertEqual(result["warnings"], ["ambiguous"])
        self.assertIsNone(labels)
        self.assertNotIn("texels_per_mm", result["parts"][0])

    def test_unavailable_or_uncertain_input_keeps_surface_only(self):
        xyz = np.array([[[0., 0, 0], [1, 0, 0], [0, 1, 0]]])
        for keys in ([], ["part"]):
            result, atlas = inspect_uv({"uv_source": "texture"}, xyz, np.array([1]), keys, 16)
            self.assertTrue(result["warnings"])
            self.assertIsNone(atlas)
            self.assertNotIn("uv_area", result)
            self.assertEqual(len(result["parts"]), len(keys))

    def test_occlusion_and_back_orientation(self):
        near = np.array([[2, 0, 0], [2, 1, 0], [2, 0, 1]])
        far = near - [4, 0, 0]
        front, back = project(np.array([near, far]), [1, 2], size=48)
        self.assertEqual(set(np.unique(front[0])), {0, 1})
        self.assertEqual(set(np.unique(back[0])), {0, 2})
        np.testing.assert_array_equal(front[0] > 0, back[0][:, ::-1] > 0)
        self.assertEqual(front[0][37, 10], 1)
        self.assertEqual(front[0][10, 37], 0)
        view, images = inspect_view(*front, ["front", "back"])
        self.assertIsNone(view["metrics"])
        self.assertIsNone(view["parts"][0]["coverage"])
        self.assertIsNone(view["parts"][1]["box"])
        self.assertNotIn("difference", images)

    def test_small_omission_despite_high_overlap(self):
        labels = np.zeros((100, 100), dtype=int)
        labels[20:80, 20:80] = 1
        labels[8:10, 5:7] = 2
        ref = np.full((100, 100, 3), 255, dtype=np.uint8)
        ref[labels == 1] = 40
        ref[20, 18] = 30
        ref[20, 17] = 30
        view, images = inspect_view(labels, ref[:, :, 0], ["main", "ring", "hidden"], reference=ref)
        self.assertGreater(view["metrics"]["iou"], .99)
        self.assertEqual(view["metrics"]["missing_px"], 4)
        self.assertEqual(view["metrics"]["outside_px"], 2)
        self.assertEqual(view["metrics"]["far_outside_px"], 1)
        self.assertEqual(view["metrics"]["outside_focus"], [17, 20])
        x, y = view["metrics"]["missing_focus"]
        self.assertEqual(labels[y, x], 2)
        self.assertGreater(view["metrics"]["centroid_shift"], 0)
        self.assertEqual([p["coverage"] for p in view["parts"]], [1, 0, None])
        self.assertEqual(view["parts"][1]["box"], [5, 8, 7, 10])
        self.assertNotEqual(list(images["difference"][20, 18]), list(images["difference"][20, 17]))
        self.assertEqual(list(images["ids"][8, 5]), [2, 0, 0])

    def test_white_reference_and_no_part_mapping(self):
        guide = np.full((5, 5, 3), 127, dtype=np.uint8)
        white = np.full_like(guide, 248)
        view, images = inspect_view(np.ones((5, 5), int), guide[:, :, 0], [], guide, white)
        self.assertIsNone(view["metrics"]["centroid_shift"])
        self.assertIsNone(view["metrics"]["outside_focus"])
        self.assertEqual(view["metrics"]["missing_px"], 25)
        self.assertEqual(view["guide_iou"], 1)
        self.assertNotIn("ids", images)
        self.assertEqual(int(images["overlay"][0, 0, 0]), 187)

    def test_png_preserves_non_square_framing(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "reference.png"
            rgb = np.zeros((SIZE//2, SIZE, 3), np.uint8)
            rgb[:100, :100] = [40, 80, 120]
            write_png(path, rgb)
            padded, shape = read_rgb(str(path))
            self.assertEqual(shape, [SIZE, SIZE//2])
            self.assertTrue(np.all(padded[:SIZE//4] == 255))
            self.assertEqual(list(padded[SIZE//4, 0]), [40, 80, 120])
            self.assertTrue(np.all(padded[-SIZE//4:] == 255))

    def test_part_mapping_tolerates_reordering_but_rejects_different_geometry(self):
        tris = np.arange(18).reshape((2, 3, 3)).astype(float)
        np.testing.assert_array_equal(signature(tris), signature(tris[::-1, ::-1]))
        changed = tris.copy()
        changed[:, 0] = tris[::-1, 0]
        self.assertFalse(np.array_equal(signature(tris), signature(changed)))


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        raise SystemExit(1)
