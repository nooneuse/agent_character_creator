# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via Blender -b --factory-startup --python-exit-code 1 --python <this file>."""

from pathlib import Path
import sys
import unittest
from types import SimpleNamespace

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.rig_and_weight import (
    _audit_fingertips, _classify_upper_body_mesh, _limit_and_audit_weights, _restore_legacy_upper_body,
)
from blender.upper_body_parts import restore_upper_body


class UpperBodyTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        mesh = bpy.data.meshes.new("joined")
        mesh.from_pydata(
            [(0, 0, 0), (1, 0, 0), (0, 1, 0), (0, 2, 1), (1, 2, 1), (0, 3, 1)],
            [], [(0, 1, 2), (3, 4, 5)],
        )
        self.obj = bpy.data.objects.new("joined", mesh)
        self.obj["acc_texture_group"] = "upper_body"
        bpy.context.scene.collection.objects.link(self.obj)
        uv = mesh.uv_layers.new()
        for i, corner in enumerate(uv.uv):
            corner.vector = (i / 8, 0.5)
        self.parts = []
        for i, name in enumerate(("sleeve", "hand")):
            mesh.materials.append(bpy.data.materials.new(name))
            mesh.polygons[i].material_index = i
            self.parts.append({
                "name": name, "orig_name": name, "source": "body", "physics_group": "fixed",
                "material_group": "upper_skin" if i else "upper_clothes",
                "face_centers": [mesh.polygons[i].center.copy()],
            })
        mesh.normals_split_custom_set([(0, 0, 1)] * 6)

    def test_reordered_parts_keep_textured_corners_and_materials(self):
        hand, sleeve = restore_upper_body([self.obj], self.parts[::-1])
        self.assertEqual(hand["acc_material_group"], "upper_skin")
        self.assertEqual(sleeve["acc_orig_name"], "sleeve")
        for i, obj in enumerate((sleeve, hand)):
            mesh = obj.data
            self.assertEqual(len(mesh.vertices), 3)
            self.assertEqual(mesh.materials[mesh.polygons[0].material_index].name, obj.name)
            self.assertEqual([c.vector.x for c in mesh.uv_layers.active.uv], [(3 * i + j) / 8 for j in range(3)])
            self.assertTrue(mesh.has_custom_normals)
        self.assertIsNone(restore_upper_body([hand, sleeve], self.parts))

    def test_legacy_axis_change_and_nonuniform_scale(self):
        for v in self.obj.data.vertices:
            x, y, z = v.co
            v.co = (2*y-1, -3*x, z+1)
        self.obj.data.update()
        reference = {"upper_body": {
            "bbox_min": Vector((0, 0, 0)), "bbox_max": Vector((1, 3, 1)), "parts": self.parts,
        }}
        _restore_legacy_upper_body([self.obj], reference)
        self.assertEqual(set(bpy.context.scene.objects.keys()), {"sleeve", "hand"})

    def test_unrelated_reference_leaves_mesh_intact(self):
        self.parts[1]["face_centers"][0].x += 5
        self.assertIsNone(restore_upper_body([self.obj], self.parts))
        self.assertEqual(len(self.obj.data.polygons), 2)

    def test_tiny_fingertip_and_separate_cuff(self):
        bones = {
            "leftHand": SimpleNamespace(head_local=Vector((0.3, 0, 1)), tail_local=Vector((0.36, 0, 1))),
            "leftIndexDistal": SimpleNamespace(head_local=Vector((0.4, 0, 1)), tail_local=Vector((0.42, 0, 1))),
        }
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(bones=bones))
        for i, v in enumerate(self.obj.data.vertices):
            v.co = (0.4 + i * 0.001, 0, 1)
        self.assertEqual(_classify_upper_body_mesh(self.obj, arm), ("hand", "left"))
        self.obj.matrix_world = Matrix.Translation((-0.12, 0, 0))
        self.assertEqual(_classify_upper_body_mesh(self.obj, arm), ("sleeve", "left"))

    def test_pruning_replaces_all_old_influences(self):
        bones = [SimpleNamespace(name=f"bone{i}") for i in range(7)]
        for i, bone in enumerate(bones):
            self.obj.vertex_groups.new(name=bone.name).add(list(range(6)), (i + 1) / 10, "REPLACE")
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(bones=bones))
        _limit_and_audit_weights(self.obj, arm)
        for v in self.obj.data.vertices:
            self.assertEqual({g.group for g in v.groups}, {3, 4, 5, 6})
            self.assertAlmostEqual(sum(g.weight for g in v.groups), 1, places=6)

    def test_zero_coverage_is_checked_per_complete_hand(self):
        tips = {side + finger + "Distal": 1 for side in ("left", "right")
                for finger in ("Thumb", "Index", "Middle", "Ring", "Little")}
        _audit_fingertips(tips, tips, {"upper_body": 2})
        for name in tips:
            if name.startswith("left"):
                tips[name] = 0
        with self.assertRaisesRegex(RuntimeError, "left hand"):
            _audit_fingertips(tips, tips, {"upper_body": 2})
        _audit_fingertips(tips, [], {"upper_body": 2})


if __name__ == "__main__":
    result = unittest.main(argv=[__file__], exit=False).result
    if not result.wasSuccessful():
        sys.exit(1)
