# SPDX-License-Identifier: GPL-3.0-or-later
"""Run via Blender -b --factory-startup --python-exit-code 1 --python <this file>."""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.rig_and_weight import (
    _audit_fingertips, _classify_upper_body_mesh, _finish_transfer, _limit_and_audit_weights,
    _resolve_rig_groups, _restore_legacy_upper_body, _wing_mounts,
)
from blender.upper_body_parts import restore_upper_body


class UpperBodyTests(unittest.TestCase):
    def test_only_explicit_fixed_wing_mount_is_locked(self):
        wing = {"acc_source": "body", "acc_orig_name": "wing", "acc_physics_group": "swing_wings"}
        ring = {"acc_source": "body", "acc_orig_name": "ring", "acc_physics_group": "fixed"}
        class Part(dict):
            name = "ring_mesh"
        objects = [Part(wing), Part(ring)]
        objects[0].name = "wing_mesh"
        physics = {"swing_wings": {"parts": ["body__wing"], "fixed_mounts": {"body__wing": "body__ring"}},
                   "fixed": {"parts": ["body__ring", "body__other"]}}
        self.assertEqual(_wing_mounts(objects[1:], {}), set())
        self.assertEqual(_wing_mounts(objects, physics), {"ring_mesh"})
        with self.assertRaisesRegex(RuntimeError, "missing assembled"):
            _wing_mounts(objects[:1], physics)
        objects[1]["acc_physics_group"] = "swing_ribbons"
        with self.assertRaisesRegex(RuntimeError, "stale assembly"):
            _wing_mounts(objects, physics)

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

    def test_rerig_rejects_removed_wings_even_after_clearing_the_group(self):
        for part in self.parts:
            part["physics_group"] = "swing_wings"
        left, right = restore_upper_body([self.obj], self.parts)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "work" / "character.blend"
            groups = Path(folder) / "parts" / "groups.json"
            groups.parent.mkdir()
            both = ["body__sleeve", "body__hand"]
            for physics in ({"swing_wings": {"parts": both[:1]}, "fixed": {"parts": both[1:]}},
                            {"swing_wings": {"parts": []}}, {"fixed": {"parts": both}}):
                groups.write_text(json.dumps({"physics_groups": physics,
                                               "texture_groups": {"upper_body": {"parts": both}}}))
                with self.subTest(physics=physics), self.assertRaisesRegex(RuntimeError, "stale assembly"):
                    _resolve_rig_groups([left, right], path)
            left["acc_physics_group"] = right["acc_physics_group"] = "fixed"
            self.assertEqual(_resolve_rig_groups([left, right], path), {})

    def test_reordered_parts_keep_textured_corners_and_materials(self):
        self.obj["acc_rig_group"] = "torso"
        self.obj["acc_rig_unresolved"] = True
        self.parts[1]["rig_group"] = "left_hand"
        hand, sleeve = restore_upper_body([self.obj], self.parts[::-1])
        self.assertEqual(_resolve_rig_groups([hand, sleeve], "standalone.blend"), {"hand": "left_hand"})
        self.assertEqual(hand["acc_material_group"], "upper_skin")
        self.assertEqual(sleeve["acc_orig_name"], "sleeve")
        for i, obj in enumerate((sleeve, hand)):
            mesh = obj.data
            self.assertEqual(len(mesh.vertices), 3)
            self.assertEqual(mesh.materials[mesh.polygons[0].material_index].name, obj.name)
            self.assertEqual([c.vector.x for c in mesh.uv_layers.active.uv], [(3 * i + j) / 8 for j in range(3)])
            self.assertTrue(mesh.has_custom_normals)
        self.assertIsNone(restore_upper_body([hand, sleeve], self.parts))

    def test_nearby_centers_use_all_corners_even_with_reversed_winding(self):
        mesh = self.obj.data
        # Both target centers are closest to the sleeve center. Their outlines differ.
        for i, v in enumerate(mesh.vertices):
            x, y = ((0, 0), (1, 0), (0, 1), (-1, 0), (2, 0), (0, 1))[i]
            v.co = (x, y, 0)
        mesh.update()
        for i, part in enumerate(self.parts):
            shift = Vector((0, 0, i * 0.000005))
            part["face_centers"] = [mesh.polygons[i].center + shift]
            part["face_triangles"] = [tuple(mesh.vertices[j].co + shift
                                           for j in reversed(mesh.polygons[i].vertices[:]))]
        hand, sleeve = restore_upper_body([self.obj], self.parts[::-1])
        self.assertEqual(hand.data.polygons[0].material_index, 1)
        self.assertEqual(sleeve.data.polygons[0].material_index, 0)

    def test_coincident_faces_are_not_resolved_by_order(self):
        mesh = self.obj.data
        for i in range(3):
            mesh.vertices[i + 3].co = mesh.vertices[i].co
        mesh.update()
        for part in self.parts:
            part["face_centers"] = [mesh.polygons[0].center.copy()]
            part["face_triangles"] = [tuple(v.co.copy() for v in list(mesh.vertices)[:3])]
        self.assertIsNone(restore_upper_body([self.obj], self.parts))
        self.assertEqual(len(self.obj.data.polygons), 2)

    def test_quad_reference_survives_glb_triangulation(self):
        # Build the reference from two quads, then export the joined textured mesh.
        from blender.assemble import _extract_classified_metadata, _import_glb_baked
        collection = bpy.data.collections.new("Tex_upper_body")
        bpy.context.scene.collection.children.link(collection)
        for i, name in enumerate(("sleeve", "hand")):
            mesh = bpy.data.meshes.new(name)
            mesh.from_pydata([(x, y, i) for x, y in ((0, 0), (1, 0), (1, 1), (0, 1))],
                             [], [(0, 1, 2, 3)])
            piece = bpy.data.objects.new(name, mesh)
            collection.objects.link(piece)
            piece.select_set(True)
        bpy.context.view_layer.objects.active = piece
        with tempfile.TemporaryDirectory() as folder:
            blend = str(Path(folder) / "parts.blend")
            glb = str(Path(folder) / "joined.glb")
            bpy.ops.wm.save_as_mainfile(filepath=blend)
            bpy.ops.object.join()
            bpy.ops.export_scene.gltf(filepath=glb, export_format="GLB", use_selection=True)
            parts = _extract_classified_metadata(blend)["upper_body"]["parts"]
            bpy.ops.wm.read_factory_settings(use_empty=True)
            objects = _import_glb_baked(glb)
        self.assertEqual(len(objects), 1)
        self.assertEqual(len(objects[0].data.polygons), 4)
        pieces = restore_upper_body(objects, parts)
        self.assertEqual({o.name: len(o.data.polygons) for o in pieces}, {"hand": 2, "sleeve": 2})
        for obj in pieces:
            self.assertEqual({round(v.co.z) for v in obj.data.vertices}, {int(obj.name == "hand")})

    def test_inspection_lists_missing_and_ambiguous_labels_but_transfer_refuses(self):
        sleeve, hand = restore_upper_body([self.obj], self.parts)
        duplicate = hand.copy()
        bpy.context.scene.collection.objects.link(duplicate)
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "work" / "character.blend"
            groups = Path(folder) / "parts" / "groups.json"
            groups.parent.mkdir()
            data = {"texture_groups": {"upper_body": {"parts": ["body__hand", "body__sleeve", "lost"]}},
                    "rig_groups": {"left_hand": {"parts": ["body__hand", "lost"]},
                                   "left_sleeve": {"parts": ["body__sleeve"]}}}
            groups.write_text(json.dumps(data))
            coverage = {}
            objects = [hand, sleeve, duplicate]
            assignments = _resolve_rig_groups(objects, path, inspection_issues=[], coverage=coverage)
            self.assertEqual(assignments, {"sleeve": "left_sleeve"})
            self.assertEqual(coverage, {"requested": 3, "matched": 1, "missing": ["lost"],
                                        "ambiguous": ["body__hand"], "mesh_by_part": {"body__sleeve": "sleeve"}})
            with self.assertRaisesRegex(RuntimeError, "1/3.*lost.*body__hand"):
                _resolve_rig_groups(objects, path)

    def test_project_overrides_cached_labels_by_original_part_name(self):
        self.parts[1]["rig_group"] = "right_hand"
        sleeve, hand = restore_upper_body([self.obj], self.parts)
        hand.name = "edited"
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "work" / "character.blend"
            groups = Path(folder) / "parts" / "groups.json"
            groups.parent.mkdir()
            data = {"texture_groups": {"upper_body": {"parts": ["body__hand", "body__sleeve"]}},
                    "rig_groups": {"left_hand": {"parts": ["body__hand"]}}}
            groups.write_text(json.dumps(data))
            coverage = {}
            self.assertEqual(_resolve_rig_groups([hand, sleeve], path, coverage=coverage), {"edited": "left_hand"})
            self.assertEqual(coverage["mesh_by_part"], {"body__hand": "edited"})
            self.assertEqual(coverage["requested"], 1)
            with self.assertRaisesRegex(RuntimeError, "missing assembled"):
                _resolve_rig_groups([sleeve], path)
            with self.assertRaisesRegex(RuntimeError, "ambiguous"):
                _resolve_rig_groups([hand], path)
            del data["rig_groups"]
            groups.write_text(json.dumps(data))
            self.assertEqual(_resolve_rig_groups([hand, sleeve], path), {})

    def test_tiny_remote_island_blocks_label_but_local_detail_is_kept(self):
        mesh = bpy.data.meshes.new("hand")
        mesh.from_pydata([(i * 0.001, 0, 1) for i in range(20)] + [(0, 0, 0)],
                         [(i, i + 1) for i in range(19)], [])
        hand = bpy.data.objects.new("palm", mesh)
        hand["acc_texture_group"] = "upper_body"
        meshes = [self.obj, hand]
        self.assertEqual(_resolve_rig_groups(meshes, "standalone.blend"), {})
        hand["acc_rig_group"] = "left_hand"
        issues = []
        self.assertEqual(_resolve_rig_groups(meshes, "standalone.blend", inspection_issues=issues),
                         {"palm": "left_hand"})
        self.assertIn("palm: vertices=1", issues[0])
        with self.assertRaisesRegex(RuntimeError, "palm: vertices=1"):
            _resolve_rig_groups(meshes, "standalone.blend")
        mesh.vertices[20].co = (0.01, 0, 0.99)
        self.assertEqual(_resolve_rig_groups(meshes, "standalone.blend"), {"palm": "left_hand"})
        self.assertEqual(len(mesh.vertices), 21)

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
        self.assertEqual(_classify_upper_body_mesh(self.obj, arm, "left_sleeve"), ("sleeve", "left"))
        self.obj.matrix_world = Matrix.Translation((-0.12, 0, 0))
        self.assertEqual(_classify_upper_body_mesh(self.obj, arm), ("sleeve", "left"))
        self.assertEqual(_classify_upper_body_mesh(self.obj, arm, "left_hand"), ("hand", "left"))

    def test_pruning_replaces_all_old_influences(self):
        bones = [SimpleNamespace(name=f"bone{i}") for i in range(7)]
        for i, bone in enumerate(bones):
            self.obj.vertex_groups.new(name=bone.name).add(list(range(6)), (i + 1) / 10, "REPLACE")
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(bones=bones))
        _limit_and_audit_weights(self.obj, arm)
        for v in self.obj.data.vertices:
            self.assertEqual({g.group for g in v.groups}, {3, 4, 5, 6})
            self.assertAlmostEqual(sum(g.weight for g in v.groups), 1, places=6)


class TransferAuditTests(unittest.TestCase):
    def setUp(self):
        self.tips = {
            side + finger + "Distal": 1
            for side in ("left", "right")
            for finger in ("Thumb", "Index", "Middle", "Ring", "Little")
        }
        self.arm = SimpleNamespace(data=SimpleNamespace(bones=set(self.tips)))
        self.groups = {"upper_body": 2}
        self.report = {
            "mesh_counts_by_group": self.groups,
            "audit": {"unweighted": 0, "distal_finger_dominant_counts": self.tips},
        }
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name) / "rig_weight_report.json"
        self.path.write_text("{}\n", encoding="utf-8")
        self.args = SimpleNamespace(
            out_report_json=str(self.path), out_blend=str(Path(tmp.name) / "rig.blend"), qa_pose_png="",
        )

    def test_only_two_index_fingers_reports_all_eight_missing_and_preserves_outputs(self):
        for name in self.tips:
            self.tips[name] = int("Index" in name)
        with patch("blender.rig_and_weight.bpy") as blender, self.assertRaises(RuntimeError) as error:
            _finish_transfer(self.args, self.report, self.arm, [])
        for name, count in self.tips.items():
            self.assertEqual(name in str(error.exception), count == 0, name)
        blender.ops.wm.save_as_mainfile.assert_not_called()
        self.assertEqual(self.path.read_bytes(), b"{}\n")

    def test_one_uncovered_tip_fails_even_if_its_count_is_absent(self):
        self.tips["rightLittleDistal"] = 0
        with self.assertRaisesRegex(RuntimeError, "rightLittleDistal"):
            _audit_fingertips(self.tips, self.arm.data.bones, self.groups)
        del self.tips["rightLittleDistal"]
        with self.assertRaisesRegex(RuntimeError, "rightLittleDistal"):
            _audit_fingertips(self.tips, self.arm.data.bones, self.groups)

    def test_skip_when_no_upper_body_or_no_finger_bones(self):
        self.tips["leftThumbDistal"] = 0
        _audit_fingertips(self.tips, self.arm.data.bones, {})
        _audit_fingertips(self.tips, [], self.groups)

    def test_cancelled_save_preserves_report(self):
        with patch("blender.rig_and_weight.bpy") as blender:
            blender.ops.wm.save_as_mainfile.return_value = {"CANCELLED"}
            with self.assertRaisesRegex(RuntimeError, "Failed to save"):
                _finish_transfer(self.args, self.report, self.arm, [])
        self.assertEqual(self.path.read_bytes(), b"{}\n")

    def test_report_published_only_after_pose_qa_succeeds(self):
        self.args.qa_pose_png = str(self.path.with_suffix(".png"))
        with (
            patch("blender.rig_and_weight.bpy") as blender,
            patch("blender.rig_and_weight._render_pose_qa_4panel") as qa,
        ):
            blender.ops.wm.save_as_mainfile.return_value = {"FINISHED"}
            qa.side_effect = RuntimeError("render failed")
            with self.assertRaisesRegex(RuntimeError, "render failed"):
                _finish_transfer(self.args, self.report, self.arm, [])
            self.assertEqual(self.path.read_bytes(), b"{}\n")
            qa.side_effect = None
            _finish_transfer(self.args, self.report, self.arm, [])
        self.assertEqual(json.loads(self.path.read_text(encoding="utf-8")), self.report)


if __name__ == "__main__":
    result = unittest.main(argv=[__file__], exit=False).result
    if not result.wasSuccessful():
        sys.exit(1)
