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
from blender import assemble, group_parts, render_preview, rig_and_weight, texture_parts
from blender.rig_and_weight import _resolve_rig_groups
from blender.springs_and_vrm import _skin_wings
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

    def test_merged_accessory_cannot_bind_a_fixed_brooch_to_the_wing(self):
        # One large wing and one inset fixed detail share a texture export.
        wing, pin = assemble._import_glb_baked(self.source)
        pin.scale = (0.05, 0.05, 0.05)
        pin.location = assemble._part_center_dims(wing)[0] - 0.05 * assemble._part_center_dims(pin)[0]
        bpy.context.view_layer.update()
        refs = []
        for obj, name, pg in ((wing, "wing", "swing_wings"), (pin, "pin", "fixed")):
            center, dims = assemble._part_center_dims(obj)
            refs.append(dict(source="body", orig_name=name, physics_group=pg, center=center, dims=dims))
        path = self.root / "work" / "character.blend"
        draft = self.root / "parts" / "groups.json"
        draft.parent.mkdir()
        draft.write_text(json.dumps({
            "texture_groups": {"accessories": {"parts": ["body__wing", "body__pin"]}},
            "physics_groups": {"swing_wings": {"parts": ["body__wing"]}, "fixed": {"parts": ["body__pin"]}},
        }))
        assemble._assign_physics_metadata([wing, pin], "accessories", refs)
        self.assertEqual(_resolve_rig_groups([wing, pin], path), {})
        glb = str(self.root / "accessories.glb")
        group_parts._export_group_glb([wing, pin], glb)
        merged = assemble._import_glb_baked(glb)
        self.assertEqual(len(merged), 1)
        assemble._assign_physics_metadata(merged, "accessories", refs)
        self.assertEqual(merged[0]["acc_physics_group"], "swing_wings")
        with self.assertRaisesRegex(RuntimeError, "accessories"):
            _resolve_rig_groups(merged, path)
        with self.assertRaisesRegex(RuntimeError, "swing_wings"):
            _skin_wings(merged, [], [])

        # Older assemblies lack the unresolved flag. An extra patch can
        # restore the object count without restoring the missing pin.
        del merged[0]["acc_rig_unresolved"]
        pin["acc_orig_name"] = "patch"
        with self.assertRaisesRegex(RuntimeError, "body__pin"):
            _resolve_rig_groups(merged + [pin], path)

    def test_partial_join_cannot_hide_a_skirt_panel_in_a_waist_chain(self):
        path = self.root / "work/character.blend"
        draft = self.root / "parts/groups.json"
        draft.parent.mkdir()
        draft.write_text(json.dumps({
            "texture_groups": {"lower_body": {"parts": ["chain", "skirt", "leg"]},
                               "upper_body": {"parts": ["buckle"]}},
            "physics_groups": {"swing_skirt": {"parts": ["skirt"]}},
            "rig_groups": {"waist_chain": {"parts": ["chain", "buckle"]}},
        }))
        chain, skirt = assemble._import_glb_baked(self.source)
        for obj, name in ((chain, "chain"), (skirt, "skirt")):
            obj.name = name
            obj["acc_texture_group"] = "lower_body"
            obj.select_set(True)
        bpy.context.view_layer.objects.active = chain
        bpy.ops.object.join()
        # The patch restores the object count, but not the skirt's identity.
        meshes = [chain]
        for name in ("leg", "patch", "buckle"):
            obj = chain.copy()
            obj.name = name
            obj["acc_texture_group"] = "upper_body" if name == "buckle" else "lower_body"
            meshes.append(obj)
        coverage = {}
        result = _resolve_rig_groups(meshes, path, coverage=coverage, inspection_issues=[])
        self.assertEqual(result, {"buckle": "waist_chain"})
        self.assertEqual(coverage["ambiguous"], ["chain"])
        self.assertEqual(coverage["waist_chain_unresolved"], {"lower_body": ["skirt"]})
        with self.assertRaisesRegex(RuntimeError, "waist_chain.*lower_body.*skirt"):
            _resolve_rig_groups(meshes, path)

    def test_lower_chain_survives_joined_texture_and_rigid_transfer(self):
        # Treat the two independent test pieces as a waist ornament and a leg.
        draft = self.root / "parts/groups.json"
        draft.parent.mkdir()
        draft.write_text(json.dumps({
            "texture_groups": {"lower_body": {"parts": ["body__palm", "body__cuff"]}},
            "physics_groups": {"fixed": {"parts": ["body__palm", "body__cuff"]}},
            "rig_groups": {"waist_chain": {"parts": ["body__cuff"]}},
        }))
        blend = str(self.root / "parts_classified.blend")
        with patch.object(sys, "argv", ["group_parts.py", "--", "--body-glb", self.source,
                                        "--from-groups-json", str(draft), "--out-dir", str(self.root),
                                        "--work-blend", blend, "--groups-json", str(draft),
                                        "--strict-coords", "--skip-qa"]):
            group_parts.main()
        parts = assemble._extract_classified_metadata(blend, assembly=True)["lower_body"]["parts"]
        bpy.ops.wm.read_factory_settings(use_empty=True)
        joined = assemble._import_glb_baked(str(self.root / "group_lower_body.glb"))
        path = self.root / "work/character.blend"
        report = {}
        meshes = texture_parts.recover(joined, "lower_body", parts, report)
        self.assertEqual(report["status"], "restored")
        chain, leg = sorted(meshes, key=lambda o: o["acc_orig_name"])
        chain.name = "renamed"
        self.assertEqual(_resolve_rig_groups(meshes, "standalone.blend"), {"renamed": "waist_chain"})
        self.assertEqual(_resolve_rig_groups(meshes, path), {"renamed": "waist_chain"})
        with self.assertRaisesRegex(RuntimeError, "ambiguous"):
            _resolve_rig_groups([chain], path)
        chain["acc_physics_group"] = "swing_skirt"
        with self.assertRaisesRegex(RuntimeError, "fixed"):
            _resolve_rig_groups(meshes, path)
        chain["acc_physics_group"] = "fixed"
        chain["acc_rig_group"] = "left_hand"
        with self.assertRaisesRegex(RuntimeError, "lower_body"):
            _resolve_rig_groups(meshes, "standalone.blend")
        # The live project mapping takes precedence over the stale embedded role.
        bpy.ops.object.armature_add()
        arm = bpy.context.object
        arm.data.bones[0].name = "hips"
        args = SimpleNamespace(character_blend=path, rig_plan=None, weight_method="regional",
                               donor_blend="donor", out_blend="test.blend")
        # Stub the external skeleton and the sampler. Exercise real Blender weights and audit.
        with patch.object(rig_and_weight, "_load_rig_inputs", return_value=({}, {}, meshes)), \
             patch.object(rig_and_weight, "corrected_bones", return_value=({}, {}, {})), \
             patch.object(rig_and_weight, "_build_vrm1_armature", return_value=arm), \
             patch.object(bpy.types.Armature, "vrm_addon_extension", SimpleNamespace(spec_version="1.0"), create=True), \
             patch("blender.regional_weights.RegionalTransfer") as sampler, \
             patch.object(rig_and_weight, "_finish_transfer") as finish:
            sampler.return_value.results = {leg.name: True}
            rig_and_weight.cmd_transfer(args)
            self.assertEqual(sampler.call_args.args[1], [leg])
            self.assertEqual(sampler.return_value.prepare.call_args.args[0], [leg])
            sampler.return_value.apply.assert_called_once_with(leg)
            self.assertEqual(finish.call_args.args[1]["audit"]["waist_chain_meshes"], ["renamed"])
            self.assertEqual(finish.call_args.args[1]["audit"]["waist_chain_deviations"], {})
        self.assertEqual(chain["acc_rig_group"], "waist_chain")
        self.assertEqual(list(chain.vertex_groups.keys()), ["hips"])
        for v in chain.data.vertices:
            self.assertEqual(chain.vertex_groups["hips"].weight(v.index), 1.0)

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
