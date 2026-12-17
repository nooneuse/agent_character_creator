# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_group_parts.py"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bpy
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import assemble, group_parts, render_preview
from blender.upper_body_parts import restore_upper_body


def positions(obj, delta=(0, 0, 0)):
    return sorted(tuple(round(x, 5) for x in obj.matrix_world @ v.co + Vector(delta))
                  for v in obj.data.vertices)


class SharedMeshTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.source = str(self.root / "segmented.glb")
        bpy.ops.wm.read_factory_settings(use_empty=True)
        scene = bpy.context.scene
        parent = bpy.data.objects.new("root", None)
        parent.location = (1, -2, 3)
        scene.collection.objects.link(parent)
        mesh = bpy.data.meshes.new("shared")
        mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 0, 1)], [], [(0, 1, 2)])
        mesh.materials.append(bpy.data.materials.new("fabric"))
        uv = mesh.uv_layers.new()
        for loop, value in zip(uv.uv, ((0, 0), (1, 0), (0, 1))):
            loop.vector = value
        a = bpy.data.objects.new("palm", mesh)
        b = bpy.data.objects.new("cuff", mesh)
        for obj in (a, b):
            obj.parent = parent
            scene.collection.objects.link(obj)
        b.location = (0, 0, -3)
        b.scale = (2, 1, 0.5)
        b.rotation_euler.z = 0.5
        bpy.context.view_layer.update()
        self.expected = {o.name: positions(o) for o in (a, b)}
        bpy.ops.export_scene.gltf(filepath=self.source, export_format="GLB")
        bpy.ops.wm.read_factory_settings(use_empty=True)

    def test_inspection_color_ids_are_per_node(self):
        args = SimpleNamespace(model=self.source, inventory_json=str(self.root / "inventory.json"),
                               textured_output="original", color_output="ids", tile_width=64, tile_height=64)
        sheets = {}

        def capture(lo, hi, path, width, height):
            sheets[path] = {o.name: o.data.materials[0].name for o in bpy.context.scene.objects if o.type == "MESH"}

        with patch.object(render_preview, "_render_4view_sheet", side_effect=capture):
            render_preview.cmd_inspect_parts(args)
        inventory = json.loads(Path(args.inventory_json).read_text())
        self.assertEqual(sheets["original"], {"palm": "fabric", "cuff": "fabric"})
        self.assertEqual(sheets["ids"], {p["name"]: f"PartID_{p['idx']:02d}" for p in inventory["parts"]})

    def test_bake_keeps_world_positions_and_isolates_instances(self):
        bpy.ops.import_scene.gltf(filepath=self.source)
        self.assertEqual(bpy.data.objects["palm"].data, bpy.data.objects["cuff"].data)
        bpy.ops.wm.read_factory_settings(use_empty=True)
        objects = assemble._import_glb_baked(self.source)
        self.assertEqual({o.name: positions(o) for o in objects}, self.expected)
        self.assertEqual(len({o.data for o in objects}), 2)
        for obj in objects:
            self.assertIsNone(obj.parent)
            self.assertTrue(obj.matrix_world.is_identity)

    def test_fixed_mount_survives_group_export(self):
        draft = self.root / "groups.json"
        # Reuse the two shared-mesh nodes as a wing panel and its separate mount.
        mount = {"body__palm": "body__cuff"}
        draft.write_text(json.dumps({
            "texture_groups": {"upper_body": {"parts": ["body__palm", "body__cuff"]}},
            "physics_groups": {"swing_wings": {"parts": ["body__palm"], "fixed_mounts": mount},
                               "fixed": {"parts": ["body__cuff"]}},
        }))
        blend = str(self.root / "parts_classified.blend")
        with patch.object(sys, "argv", ["group_parts.py", "--", "--body-glb", self.source,
                                        "--from-groups-json", str(draft), "--out-dir", str(self.root),
                                        "--work-blend", blend, "--groups-json", str(draft),
                                        "--strict-coords", "--skip-qa"]):
            group_parts.main()
        physics = json.loads(draft.read_text())["physics_groups"]
        self.assertEqual(physics["swing_wings"]["fixed_mounts"], mount)
        parts = assemble._extract_classified_metadata(blend)["upper_body"]["parts"]
        self.assertEqual({p["orig_name"]: p["physics_group"] for p in parts},
                         {"palm": "swing_wings", "cuff": "fixed"})

    def test_nudge_group_export_and_stage4_restore(self):
        original = Path(self.source).read_bytes()
        draft = self.root / "groups.json"
        groups = {
            "texture_groups": {"upper_body": {"parts": ["body__palm", "body__cuff"]}},
            "material_groups": {"upper_skin": {"parts": ["body__palm"]}, "upper_clothes": {"parts": ["body__cuff"]}},
            "physics_groups": {"fixed": {"parts": ["body__palm", "body__cuff"]}},
            "rig_groups": {"left_hand": {"parts": ["body__palm"]}, "left_sleeve": {"parts": ["body__cuff"]}},
            "part_nudges": {"body__cuff": [0.25, 0.125, -0.5]},
        }
        draft.write_text(json.dumps(groups))
        blend = str(self.root / "parts_classified.blend")
        with patch.object(sys, "argv", ["group_parts.py", "--", "--body-glb", self.source,
                                        "--from-groups-json", str(draft), "--out-dir", str(self.root),
                                        "--work-blend", blend, "--groups-json", str(draft),
                                        "--strict-coords", "--skip-qa"]):
            group_parts.main()
        self.assertEqual(Path(self.source).read_bytes(), original)
        output = json.loads(draft.read_text())
        self.assertEqual(output["texture_groups"]["upper_body"]["part_count"], 2)
        self.assertEqual(output["rig_groups"], groups["rig_groups"])
        parts = assemble._extract_classified_metadata(blend)["upper_body"]["parts"]
        bpy.ops.wm.read_factory_settings(use_empty=True)
        joined = assemble._import_glb_baked(str(self.root / "group_upper_body.glb"))
        restored = restore_upper_body(joined, parts)
        self.assertIsNotNone(restored)
        by_name = {o["acc_orig_name"]: o for o in restored}
        self.assertEqual(positions(by_name["palm"]), self.expected["palm"])
        self.assertEqual(positions(by_name["cuff"], (-0.25, -0.5, -0.125)), self.expected["cuff"])
        for name, role, material in (("palm", "left_hand", "upper_skin"), ("cuff", "left_sleeve", "upper_clothes")):
            obj = by_name[name]
            self.assertEqual(obj["acc_rig_group"], role)
            self.assertEqual(obj["acc_material_group"], material)
            self.assertEqual(obj.data.materials[0].name, "fabric")
            self.assertEqual({tuple(v.vector) for v in obj.data.uv_layers.active.uv}, {(0, 0), (1, 0), (0, 1)})


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
