# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with Blender -b --python-exit-code 1 --python blender/tests/test_springbone_links.py."""

import sys
import unittest
from pathlib import Path
from types import SimpleNamespace

import bpy
from mathutils import Matrix, Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.springs_and_vrm import (
    _check_collider_links, _setup_colliders_and_springs, _skin_wings, _wing_chains,
)


HEAD = ["head", "neck", "upperChest", "spine", "hips"]
LEGS = ["leftUpperLeg", "leftLowerLeg", "rightUpperLeg", "rightLowerLeg"]


class SpringBoneLinks(unittest.TestCase):
    def test_single_wing_does_not_create_a_mirrored_chain(self):
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(
            bones={"upperChest": SimpleNamespace(head_local=Vector((0, 0, 1)))}))
        obj = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(
            vertices=[SimpleNamespace(co=Vector((x, 0, 1))) for x in (-.05, -.25, -.55)]))
        chains = _wing_chains(arm, [obj])
        self.assertEqual([ch["name"] for ch in chains], ["Wing_R"])
        self.assertLess(chains[0]["points"][1].x, chains[0]["points"][0].x)

    def test_single_wing_with_a_root_across_the_midline(self):
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(
            bones={"upperChest": SimpleNamespace(head_local=Vector((0, 0, 1)))}))
        for sign, side in ((1, "L"), (-1, "R")):
            mesh = bpy.data.meshes.new("wing")
            obj = bpy.data.objects.new("wing", mesh)
            self.addCleanup(bpy.data.meshes.remove, mesh)
            self.addCleanup(bpy.data.objects.remove, obj)
            mesh.from_pydata([(sign*x, 0, 1) for x in (-.002, .02, .4)], [], [])
            chains = _wing_chains(arm, [obj])
            self.assertEqual([c["name"] for c in chains], ["Wing_" + side])
            _skin_wings([obj], chains, [["Wing_" + side + "_0"]])
            root = mesh.vertices[0]
            self.assertEqual([(obj.vertex_groups[g.group].name, g.weight) for g in root.groups],
                             [("upperChest", 1.0)])
            mesh.vertices[0].co.x = -sign * .15
            with self.assertRaisesRegex(RuntimeError, "wing span"):
                _wing_chains(arm, [obj])

    def test_tiny_separate_mesh_is_not_a_crossing_root(self):
        arm = SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(
            bones={"upperChest": SimpleNamespace(head_local=Vector((0, 0, 1)))}))

        def mesh(xs):
            return SimpleNamespace(matrix_world=Matrix.Identity(4), data=SimpleNamespace(
                vertices=[SimpleNamespace(co=Vector((x, 0, 1))) for x in xs]))

        for objects in ([mesh([-.002, -.004])], [mesh([-.002]), mesh([.02, .4])]):
            with self.assertRaisesRegex(RuntimeError, "wing span"):
                _wing_chains(arm, objects)

    def test_wing_span_blend_and_side_isolation(self):
        transform = Matrix.Translation((2, 1, 0)) @ Matrix.Rotation(1.57, 4, 'Z')
        chest = SimpleNamespace(head_local=Vector((0, 0, 1)))
        arm = SimpleNamespace(matrix_world=transform, data=SimpleNamespace(bones={"upperChest": chest}))
        self.assertEqual(_wing_chains(arm, []), [])
        mesh = bpy.data.meshes.new("wings")
        obj = bpy.data.objects.new("pair", mesh)
        self.addCleanup(bpy.data.meshes.remove, mesh)
        self.addCleanup(bpy.data.objects.remove, obj)
        mesh.from_pydata([(s*x, 0, 1) for s in (1, -1) for x in (.05, .10, .15, .45)], [], [])
        obj.matrix_world = transform
        chains = _wing_chains(arm, [obj])
        self.assertEqual([ch["name"] for ch in chains], ["Wing_L", "Wing_R"])
        stats = _skin_wings([obj], chains, [["Wing_L_0"], ["Wing_R_0"]])
        self.assertEqual(stats["locked"], 2)
        for v in mesh.vertices:
            weights = {obj.vertex_groups[g.group].name: g.weight for g in v.groups}
            wing = "Wing_L_0" if v.co.x > 0 else "Wing_R_0"
            self.assertTrue(set(weights) <= {"upperChest", wing})
            self.assertAlmostEqual(sum(weights.values()), 1, places=6)
            if v.index % 4 == 0:
                self.assertEqual(weights, {"upperChest": 1.0})
            elif v.index % 4 == 3:
                self.assertEqual(weights, {wing: 1.0})
            else:
                self.assertEqual(len(weights), 2)

    def setUp(self):
        self.human = {name: {"node": i + 10} for i, name in enumerate(HEAD + LEGS)}
        self.plan = {
            "collider_groups": {"CG_HeadTorso": HEAD, "CG_Legs": LEGS},
            "springs": [{"name": "Hair", "collider_group": "CG_HeadTorso"},
                        {"name": "Skirt", "collider_group": "CG_Legs"}],
        }
        self.groups = [
            {"name": "CG_HeadTorso", "colliders": [0, 1, 2, 3, 4]},
            {"name": "CG_Legs", "colliders": [5, 6, 7, 8]},
        ]
        self.sb = {
            "colliders": list(self.human.values()),
            "colliderGroups": self.groups,
            "springs": [{"name": "Hair", "colliderGroups": [0]},
                        {"name": "Skirt", "colliderGroups": [1]}],
        }

    def check(self):
        return _check_collider_links(self.sb, self.human, self.plan)

    def test_resolve_reordered_groups_and_members_by_bone(self):
        self.groups.reverse()
        self.groups[0]["colliders"].reverse()
        self.sb["springs"][0]["colliderGroups"] = [1]
        self.sb["springs"][1]["colliderGroups"] = [0]
        self.assertEqual(self.check()[0]["bones"], LEGS[::-1])

    def test_nine_colliders_but_only_hips_referenced(self):
        self.groups[0]["colliders"] = [4]
        with self.assertRaisesRegex(RuntimeError, "CG_HeadTorso.*head"):
            self.check()

    def test_missing_thigh_and_wrong_bone_at_same_count(self):
        for refs in ([5, 6, 8], [5, 6, 4, 8]):
            self.groups[1]["colliders"] = refs
            with self.assertRaisesRegex(RuntimeError, "CG_Legs.*rightUpperLeg"):
                self.check()

    def test_duplicate_or_invalid_indices(self):
        for owner, key in ((self.groups[1], "colliders"), (self.sb["springs"][1], "colliderGroups")):
            original = owner[key]
            for index in (original[0], -1, 9, True):
                owner[key] = original + [index]
                with self.subTest(key=key, index=index), self.assertRaisesRegex(RuntimeError, "references"):
                    self.check()
            owner[key] = original

    def test_wrong_group_and_missing_chain(self):
        self.sb["springs"][1]["colliderGroups"] = [0]
        with self.assertRaisesRegex(RuntimeError, "Skirt.*CG_Legs"):
            self.check()
        self.sb["springs"].pop()
        with self.assertRaisesRegex(RuntimeError, "Missing.*Skirt"):
            self.check()

    def test_extra_group_and_multiple_references(self):
        self.groups.append({"name": "Stop", "colliders": [4]})
        self.plan["springs"][1]["collider_groups"] = ["CG_Legs", "Stop"]
        self.sb["springs"][1]["colliderGroups"] = [2, 1]
        self.assertEqual(self.check()[2]["bones"], ["hips"])

    def test_blender_group_members_survive_collection_growth(self):
        bpy.ops.object.armature_add(enter_editmode=True)
        arm = bpy.context.object
        if not hasattr(arm.data, "vrm_addon_extension"):
            bpy.ops.object.mode_set(mode="OBJECT")
            self.skipTest("Run without --factory-startup and enable the VRM add-on")
        for i, name in enumerate(HEAD + LEGS):
            bone = arm.data.edit_bones.new(name)
            bone.head = (0, 0, i * 0.1)
            bone.tail = (0, 0, i * 0.1 + 0.09)
        bpy.ops.object.mode_set(mode="OBJECT")
        arm.data.vrm_addon_extension.spec_version = "1.0"
        _setup_colliders_and_springs(arm, {}, {}, {})
        sb = arm.data.vrm_addon_extension.spring_bone1
        names = {c.uuid: c.node.bone_name for c in sb.colliders}
        actual = {g.vrm_name: [names.get(r.collider_uuid) for r in g.colliders]
                  for g in sb.collider_groups}
        self.assertEqual(actual, self.plan["collider_groups"])


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
