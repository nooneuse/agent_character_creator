# SPDX-License-Identifier: GPL-3.0-or-later
import json
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import bpy

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import apply_proportion as preview, reapply_materials as refresh
from blender.reapply_materials import _extract_images_from_material


class MaterialRefresh(unittest.TestCase):
    def test_refresh_uses_saved_origin_even_after_neck_was_extended(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = root / "base.blend"
            for name, z in (("Tex_head", 1.6), ("Tex_upper_body", 1.4)):
                collection = bpy.data.collections.new(name)
                bpy.context.scene.collection.children.link(collection)
                mesh = bpy.data.meshes.new(name)
                mesh.from_pydata([(0, 0, z), (0.1, 0, z), (0, 0.1, z)], [], [(0, 1, 2)])
                collection.objects.link(bpy.data.objects.new(name, mesh))
            bpy.ops.wm.save_as_mainfile(filepath=str(base))
            state = root / "state.json"
            saved = {"pivot_world": [0, 0, 1.34], "pivot_three": [0, 1.34, 0],
                     "params": {"scale_mul": 0.78}, "current_metrics": {"heads_tall": 7.76}}
            state.write_text(json.dumps(saved))
            args = SimpleNamespace(base_blend=str(base), character_blend=str(base),
                                   out_body_glb="body", out_head_glb="head", out_state_json=str(state),
                                   overwrite_base=False, reset_params=False, preserve_proportion=True)

            def export(objects, target):
                if target == "head":
                    self.assertAlmostEqual(objects[0].data.vertices[0].co.z, 0.26, places=5)

            with patch.object(preview, "_export_selected_glb", export):
                preview.cmd_export_preview(args)
            self.assertEqual(state.read_text(), json.dumps(saved))
            inconsistent = dict(saved, pivot_three=[0, 1.4, 0])
            state.write_text(json.dumps(inconsistent))
            with patch.object(preview, "_export_selected_glb") as write, self.assertRaises(ValueError):
                preview.cmd_export_preview(args)
            write.assert_not_called()
            self.assertEqual(state.read_text(), json.dumps(inconsistent))

            args.preserve_proportion = False
            args.reset_params = True
            with patch.object(preview, "_export_selected_glb"):
                preview.cmd_export_preview(args)
            fresh = json.loads(state.read_text())
            self.assertEqual(fresh["pivot_world"][2], 1.4)
            self.assertEqual(fresh["params"]["scale_mul"], 1.0)

    def test_shared_material_survives_retouch_in_either_order(self):
        for edited_first in (True, False):
            with self.subTest(edited_first=edited_first), tempfile.TemporaryDirectory() as tmp:
                bpy.ops.wm.read_factory_settings(use_empty=True)
                addon = refresh._ensure_vrm_addon_enabled()
                atlas = bpy.data.images.new("atlas", 4, 4)
                edited = bpy.data.images.new("edited", 4, 4)
                for image in (atlas, edited):
                    image.pack()
                source = bpy.data.materials.new("acc_mat_head__head")
                refresh._build_clean_mtoon_material(source, atlas, is_skin=True, gloss=False)
                copy = source.copy()
                node = next(n for n in copy.node_tree.nodes if n.type == "TEX_IMAGE" and n.image
                            and (not addon or n.name == "Mtoon1BaseColorTexture.Image"))
                node.image = edited
                names = ("A", "B") if edited_first else ("B", "A")
                for name, mat in zip((*names, "EyelidCurtain_guard"), (copy, source, source)):
                    mesh = bpy.data.meshes.new(name)
                    mesh.from_pydata([(0, 0, 0), (1, 0, 0), (0, 1, 0)], [], [(0, 1, 2)])
                    mesh.materials.append(mat)
                    obj = bpy.data.objects.new(name, mesh)
                    obj["acc_texture_group"] = obj["acc_material_group"] = "head"
                    bpy.context.scene.collection.objects.link(obj)
                path = str(Path(tmp) / "test.blend")
                cfg = Path(tmp) / "styles.json"
                bpy.ops.wm.save_as_mainfile(filepath=path)
                for mode in ("mtoon_matte", "pbr_gloss", "mtoon_gloss"):
                    cfg.write_text(json.dumps({"groups": {"head": {"mode": mode}}}))
                    args = ["blender", "--", "--blend", path, "--material-styles-json", str(cfg)]
                    with patch.object(sys, "argv", args):
                        refresh.main()
                    bpy.ops.wm.open_mainfile(filepath=path)
                    for name, expected in zip((*names, "EyelidCurtain_guard"), ("edited", "atlas", "atlas")):
                        mat = bpy.data.objects[name].active_material
                        self.assertEqual(_extract_images_from_material(mat)["base"].name, expected, (name, mode))

    def test_expression_materials_follow_splits_and_keep_protected_users(self):
        bpy.ops.wm.read_factory_settings(use_empty=True)
        if not refresh._ensure_vrm_addon_enabled():
            self.skipTest("VRM material bindings require the VRM add-on")
        arm = bpy.data.armatures.new("rig")
        bpy.context.scene.collection.objects.link(bpy.data.objects.new("AvatarArmature", arm))
        arm.vrm_addon_extension.spec_version = "1.0"
        happy = arm.vrm_addon_extension.vrm1.expressions.preset.happy
        image = bpy.data.images.new("atlas", 4, 4)
        image.pack()
        shared = bpy.data.materials.new("acc_mat_head__head")
        refresh._build_clean_mtoon_material(shared, image, is_skin=True, gloss=False)
        other = shared.copy()
        for mat, value in ((shared, 0.25), (other, 0.75)):
            color = happy.material_color_binds.add()
            color.material = mat
            color.type = "shadeColor"
            color.target_value = (value, 0.5, 1, 1)
            uv = happy.texture_transform_binds.add()
            uv.material = mat
            uv.scale = (0.5, 1)
            uv.offset = (value, 0)
        for name, mat in (("A", shared), ("B", shared), ("EyelidCurtain_keep", shared), ("C", other)):
            bpy.ops.mesh.primitive_cube_add()
            obj = bpy.context.object
            obj.name = name
            obj.data.materials.append(mat)
            obj["acc_texture_group"] = obj["acc_material_group"] = "head"

        with tempfile.TemporaryDirectory() as tmp:
            path = str(Path(tmp) / "split.blend")
            cfg = Path(tmp) / "styles.json"
            cfg.write_text(json.dumps({"part_overrides": {"B": {"mode": "mtoon_gloss"}}}))
            bpy.ops.wm.save_as_mainfile(filepath=path)
            for _ in range(2):
                with patch.object(sys, "argv", ["blender", "--", "--blend", path, "--material-styles-json", str(cfg)]):
                    refresh.main()
                bpy.ops.wm.open_mainfile(filepath=path)
                happy = bpy.data.armatures["rig"].vrm_addon_extension.vrm1.expressions.preset.happy
                expected = {obj.active_material: 0.75 if obj.name == "C" else 0.25
                            for obj in bpy.data.objects if obj.type == "MESH"}
                self.assertEqual(len(expected), 4)
                self.assertEqual(len(happy.material_color_binds), 4)
                self.assertEqual(len(happy.texture_transform_binds), 4)
                self.assertEqual({c.material: c.target_value[0] for c in happy.material_color_binds}, expected)
                self.assertTrue(all(c.type == "shadeColor" for c in happy.material_color_binds))
                self.assertEqual({t.material: t.offset[0] for t in happy.texture_transform_binds}, expected)
                self.assertTrue(all(tuple(t.scale) == (0.5, 1) for t in happy.texture_transform_binds))

    def test_pbr_reads_active_base_color_before_disabled_mtoon_metadata(self):
        mat = bpy.data.materials.new("pbr")
        mat.use_nodes = True
        tree = mat.node_tree
        inactive = next(n for n in tree.nodes if n.type == "BSDF_PRINCIPLED")
        active = tree.nodes.new("ShaderNodeBsdfPrincipled")
        output = next(n for n in tree.nodes if n.type == "OUTPUT_MATERIAL")
        tree.links.new(active.outputs["BSDF"], output.inputs["Surface"])
        for bsdf, name in ((inactive, "disconnected"), (active, "portrait")):
            tex = tree.nodes.new("ShaderNodeTexImage")
            tex.image = bpy.data.images.new(name, 2, 2)
            tree.links.new(tex.outputs["Color"], bsdf.inputs["Base Color"])
        old = bpy.data.images.new("old", 2, 2)
        prop = SimpleNamespace(index=SimpleNamespace(source=old))
        mtoon = SimpleNamespace(enabled=False, pbr_metallic_roughness=SimpleNamespace(base_color_texture=prop))
        src = SimpleNamespace(node_tree=tree, vrm_addon_extension=SimpleNamespace(mtoon1=mtoon))
        self.assertEqual(_extract_images_from_material(src)["base"], tex.image)
        tree.nodes.remove(tex)
        self.assertEqual(_extract_images_from_material(src)["base"], old)

    def test_edited_mtoon_image_beats_stale_extension_source(self):
        mat = bpy.data.materials.new("face")
        mat.use_nodes = True
        image = bpy.data.images.new("retouch", 2, 2)
        node = mat.node_tree.nodes.new("ShaderNodeTexImage")
        node.name = "Mtoon1BaseColorTexture.Image"
        node.image = image
        old = bpy.data.images.new("atlas", 2, 2)
        tex = SimpleNamespace(index=SimpleNamespace(source=old))
        mtoon = SimpleNamespace(enabled=True, pbr_metallic_roughness=SimpleNamespace(base_color_texture=tex))
        source = SimpleNamespace(node_tree=mat.node_tree, vrm_addon_extension=SimpleNamespace(mtoon1=mtoon))
        self.assertEqual(_extract_images_from_material(source)["base"], image)
        node.image = None
        self.assertEqual(_extract_images_from_material(source)["base"], old)


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        raise SystemExit(1)
