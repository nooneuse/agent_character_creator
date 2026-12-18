# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_texture_parts.py"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import bpy
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import assemble, texture_parts


TRI = [(0, 0, 0), (1, 0, 0), (0, 1, 0)]
OTHER = [(x, y, 2) for x, y, _ in TRI]


def part(name, points, faces=((0, 1, 2),)):
    return dict(name=name, geometry=(np.array(points), np.array(faces)), source="body",
                orig_name=name, physics_group="fixed", material_group="gold")


def mesh(points, faces=None):
    data = bpy.data.meshes.new("returned")
    if faces is None:
        faces = [(i, i+1, i+2) for i in range(0, len(points) - 2, 3)]
    data.from_pydata(points, [], faces)
    data.update()
    obj = bpy.data.objects.new("returned", data)
    bpy.context.scene.collection.objects.link(obj)
    return obj


class RecoveryTests(unittest.TestCase):
    def setUp(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        self.report = {}
        self.parts = [part("panel", TRI), part("pin", OTHER)]

    def restore(self, *objects):
        return texture_parts.recover(list(objects), "ornaments", self.parts, self.report)

    def test_reordered_faces_rounding_uv_layers_materials_and_labels(self):
        self.parts[0].update(physics_group="swing_wings", rig_group="torso")
        points = np.array(OTHER[::-1] + TRI[1:] + TRI[:1], dtype=float) * 3100 + 100
        points[2, 0] += .15
        obj = mesh(points.tolist())
        for name in ("blue", "white"):
            obj.data.materials.append(bpy.data.materials.new(name))
        obj.data.polygons[1].material_index = 1
        for i in (1, 2):
            layer = obj.data.uv_layers.new(name=f"UV{i}")
            for j, corner in enumerate(layer.uv):
                corner.vector = (j/8, i)
        obj.data.uv_layers.active_index = 1
        panel, pin = self.restore(obj)
        self.assertEqual(self.report["status"], "restored")
        self.assertEqual(self.report["matched_triangles"], 2)
        self.assertGreater(self.report["max_relative_error"], 0)
        self.assertEqual(panel["acc_texture_group"], "ornaments")
        self.assertEqual(panel["acc_physics_group"], "swing_wings")
        self.assertEqual(panel["acc_rig_group"], "torso")
        self.assertEqual(pin["acc_material_group"], "gold")
        self.assertEqual([o.data.materials[0].name for o in (panel, pin)], ["white", "blue"])
        for obj, indices in ((panel, (5, 3, 4)), (pin, (2, 1, 0))):
            self.assertEqual(obj.data.uv_layers.active.name, "UV2")
            for i, layer in enumerate(obj.data.uv_layers, 1):
                self.assertEqual([tuple(c.vector) for c in layer.uv], [(j/8, i) for j in indices])
            self.assertTrue(obj.data.has_custom_normals)

    def test_quad_diagonal_with_seam_and_two_materials(self):
        verts = TRI + [(1, 1, 0)]
        ref = mesh(verts, [(0, 1, 3, 2)])
        geo = texture_parts.snapshot(ref)
        self.parts[0]["geometry"] = geo
        points = geo[0][geo[1]].reshape(-1, 3).tolist()
        obj = mesh(points + OTHER)
        for name in ("satin", "gold"):
            obj.data.materials.append(bpy.data.materials.new(name))
        obj.data.polygons[1].material_index = 1
        for j, corner in enumerate(obj.data.uv_layers.new().uv):
            corner.vector = (j, 0)
        panel, pin = self.restore(obj)
        self.assertEqual(len(panel.data.vertices), 4)
        self.assertEqual([c.vector.x for c in panel.data.uv_layers.active.uv], list(range(6)))
        self.assertEqual([p.material_index for p in panel.data.polygons], [0, 1])
        self.assertEqual(len(pin.data.polygons), 1)

    def test_opposite_faces_require_winding_evidence(self):
        self.parts.append(part("back", TRI[::-1]))
        obj = mesh(TRI[::-1] + OTHER + TRI)
        for j, corner in enumerate(obj.data.uv_layers.new().uv):
            corner.vector = (j, 0)
        front, pin, back = self.restore(obj)
        self.assertEqual(self.report["winding_resolved"], 2)
        self.assertEqual(front.data.uv_layers.active.uv[0].vector.x, 6)
        self.assertEqual(back.data.uv_layers.active.uv[0].vector.x, 0)
        self.parts.pop(1)
        self.assertIsNone(self.restore(mesh(TRI + TRI[::-1])))
        self.assertEqual(self.report["ambiguous"], 2)

    def test_same_winding_tie_keeps_input(self):
        self.parts.append(part("copy", TRI))
        obj = mesh(TRI + OTHER + TRI)
        self.assertIsNone(self.restore(obj))
        self.assertEqual(self.report["ambiguous"], 2)
        self.assertEqual(self.report["examples"], [{"part": "panel", "triangle": 0}, {"part": "copy", "triangle": 0}])
        self.assertEqual(self.report["matched_triangles"], 1)
        self.assertEqual(len(obj.data.polygons), 3)
        self.assertNotIn("acc_physics_group", obj)

    def test_different_corners_same_center_and_bounds(self):
        self.assertIsNone(self.restore(mesh([(1, 1, 0), (0, 0, 0), (0, 0, 0)] + OTHER)))
        self.assertEqual(self.report["unmatched"], 1)

    def test_competing_for_a_single_face(self):
        self.parts.append(part("copy", TRI))
        self.assertIsNone(self.restore(mesh(TRI + OTHER + [(x, y, 1) for x, y, _ in TRI])))
        self.assertEqual(self.report["competing"], 2)

    def test_changed_topology_or_loose_geometry(self):
        self.assertIsNone(self.restore(mesh(TRI)))
        self.assertEqual(self.report["returned_triangles"], 1)
        self.report = {}
        self.assertIsNone(self.restore(mesh(TRI + OTHER + [(0, 0, 0)])))
        self.assertIn("孤立", self.report["reason"])

    def test_already_separate_and_reordered(self):
        pin, panel = mesh(OTHER), mesh(TRI)
        self.assertEqual(self.restore(pin, panel), [pin, panel])
        self.assertEqual(self.report["status"], "retained")
        self.assertEqual(pin["acc_orig_name"], "pin")
        self.assertEqual(panel["acc_orig_name"], "panel")

    def test_multiple_return_meshes_and_no_uv(self):
        self.parts.append(part("mid", [(x, y, 1) for x, y, z in TRI]))
        pieces = self.restore(mesh(OTHER + TRI), mesh([(x, y, 1) for x, y, z in TRI]))
        self.assertEqual(len(pieces), 3)
        self.assertTrue(all(not p.data.uv_layers and not p.data.materials for p in pieces))

    def test_invalid_uv_and_colored_mesh_keep_original(self):
        obj = mesh(TRI + OTHER)
        layer = obj.data.uv_layers.new()
        layer.uv[0].vector = (float("nan"), 0)
        self.assertIsNone(self.restore(obj))
        self.assertIn("无效 UV", self.report["reason"])
        layer.uv[0].vector = (0, 0)
        obj.data.color_attributes.new("colors", "FLOAT_COLOR", "CORNER")
        self.assertIsNone(self.restore(obj))
        self.assertIn("顶点色", self.report["reason"])
        self.assertEqual(len(obj.data.color_attributes), 1)

    def test_normalized_single_part_batch_returns_to_its_own_position(self):
        p = self.parts[1]
        p.update(physics_group="swing_wings", rig_group="torso")
        obj = mesh([(10 + 50*x, 50*y, -20) for x, y, _ in TRI])
        obj.data.uv_layers.new()
        piece, = texture_parts.recover([obj], "upper_body", [p], self.report, batch=True)
        self.assertEqual(piece, obj)
        self.assertEqual(piece.name, "pin")
        assemble._place_batch([piece], [p], *assemble._bbox_of_objects([piece]))
        np.testing.assert_allclose(texture_parts.snapshot(piece)[0], OTHER)
        self.assertEqual(piece["acc_texture_group"], "upper_body")
        self.assertEqual(piece["acc_rig_group"], "torso")
        self.assertEqual(piece["acc_physics_group"], "swing_wings")
        self.assertEqual(piece["acc_material_group"], "gold")
        self.assertEqual(self.report["status"], "retained")

    def test_real_glb_assembly_and_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            col = bpy.data.collections.new("Tex_custom")
            bpy.context.scene.collection.children.link(col)
            for p in self.parts:
                obj = mesh(p["geometry"][0].tolist())
                obj.name = p["name"]
                obj["acc_source"] = "body"
                obj["acc_physics_group"] = "swing_wings" if obj.name == "panel" else "fixed"
                col.objects.link(obj)
            bpy.ops.wm.save_as_mainfile(filepath=str(root/"ref.blend"))
            bpy.ops.wm.read_factory_settings(use_empty=True)
            obj = mesh(OTHER + TRI)
            obj.data.uv_layers.new()
            mat = bpy.data.materials.new("gloss")
            mat.use_nodes = True
            nt = mat.node_tree
            tex = nt.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.new("tiny", width=8, height=8)
            tex.image.generated_color = (1, .5, 0, 1)
            nt.links.new(tex.outputs["Color"], nt.nodes.get("Principled BSDF").inputs["Base Color"])
            obj.data.materials.append(mat)
            glb = root / "tex.glb"
            bpy.ops.export_scene.gltf(filepath=str(glb), export_format="GLB")
            original = glb.read_bytes()
            args = ["assemble", "--", "--classified-blend", str(root/"ref.blend"),
                    "--group-glb", f"custom={glb}", "--out-blend", str(root/"out.blend"),
                    "--out-params-json", str(root/"params.json")]
            with patch.object(sys, "argv", args), patch.object(assemble, "_ensure_vrm_addon_enabled", return_value=False):
                assemble.main()
            report = json.loads((root/"params.json").read_text())["part_recovery"]["custom"]
            self.assertEqual(report["status"], "restored")
            self.assertEqual(report["output_parts"], 2)
            self.assertEqual(report["uv_parts"], 2)
            self.assertEqual(report["base_images"], 1)
            self.assertEqual(report["physics_groups"], ["fixed", "swing_wings"])
            bpy.ops.wm.open_mainfile(filepath=str(root/"out.blend"))
            self.assertEqual(bpy.data.objects["panel"]["acc_physics_group"], "swing_wings")
            self.assertEqual(glb.read_bytes(), original)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
