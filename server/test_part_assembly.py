# SPDX-License-Identifier: Apache-2.0
import tempfile
import unittest
from unittest.mock import patch

from server.project_store import ProjectStore, _sha256_file
from server.services import BlenderStepError, InvalidInput, StaleRevision, impact, part_assembly, rework
from server.test_rework import vrm


class AssemblyTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.scene = self.root / impact.READY
        self.preview = self.root / rework.PREVIEW
        self.scene.write_bytes(b"BLENDER original")
        self.preview.write_bytes(vrm("original"))
        self.body = dict(expected_revision=1, packages=["AA=="], plan={"target": _sha256_file(self.preview)})

    def prepare(self, **args):
        return part_assembly.prepare(self.store, "demo", {**self.body, **args}, None)

    @patch("server.services.part_assembly._build")
    def test_only_reviewed_pair_can_be_accepted(self, build):
        def simulate(tmp, files, plan, packages, runner):
            (files / impact.READY).write_bytes(b"BLENDER updated")
            (files / rework.PREVIEW).write_bytes(vrm("updated"))
        build.side_effect = simulate
        result = self.prepare()
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")
        self.assertEqual(self.preview.read_bytes(), vrm("original"))
        self.assertIn("rework=", result["viewer"])
        self.assertIn("compare.html", result["comparison"])
        args = dict(action="accept", expected_revision=1, token=result["token"], workspace=result["workspace"])
        with self.assertRaises(InvalidInput):
            rework.execute(self.store, "demo", dict(args, token="old"))
        accepted = rework.execute(self.store, "demo", args)
        self.assertEqual(accepted["revision"], 2)
        self.assertTrue(accepted["backup"]["id"])
        self.assertEqual(self.scene.read_bytes(), b"BLENDER updated")
        self.assertEqual(self.preview.read_bytes(), vrm("updated"))

    @patch("server.services.part_assembly._build")
    def test_conflicts_and_failures_leave_no_partial_task(self, build):
        with self.assertRaises(StaleRevision):
            self.prepare(expected_revision=0)
        with self.assertRaises(InvalidInput):
            self.prepare(plan={"target":"changed"})
        with self.assertRaises(InvalidInput):
            self.prepare(packages=[])
        build.assert_not_called()
        build.side_effect = BlenderStepError("failed")
        with self.assertRaises(BlenderStepError):
            self.prepare()
        self.assertEqual(list((self.root / ".rework").iterdir()), [])
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")

    def test_detect_material_and_collider_changes_after_export(self):
        def stats(shape, mats):
            return {"nodes":[{"mesh":0}],"materials":mats,"extensions":{
                "VRMC_vrm":{"humanoid":{"humanBones":{"hips":{"node":0}}}},
                "VRMC_springBone":{"springs":[{"joints":[{},{}],"colliderGroups":[0]}],
                   "colliderGroups":[{"colliders":[0]}],"colliders":[{"node":0,"shape":{shape:{}}}]}}}
        docs = [(stats("sphere", [{"extensions":{"VRMC_materials_mtoon":{}}}]), b""),
                (stats("capsule", []), b"")]
        with patch("server.services.skirt_weights._glb", side_effect=docs):
            with self.assertRaisesRegex(InvalidInput, "MToon.*物理链"):
                part_assembly._check(self.preview, self.preview)
