# SPDX-License-Identifier: Apache-2.0
import base64
import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.project_store import ProjectStore
from server.services import BlenderStepError, InvalidInput, StaleRevision
from server.services.texture_check import inspect_texture


class TestTextureCheck(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.refs = self.root / "textures/refs"
        self.refs.mkdir(exist_ok=True, parents=True)
        (self.root / "parts/group_head.glb").write_bytes(b"model")
        (self.root / "parts/group_hair.glb").write_bytes(b"hair")
        self.runner = Mock()
        self.runner.run.side_effect = self.render
        self.body = dict(group="head", expected_revision=1)

    def render(self, script, args, **kwargs):
        self.assertEqual(script.name, "texture_check.py")
        self.assertTrue(kwargs["factory_startup"])
        folder = Path(args[0])
        self.inputs = json.loads((folder / "input.json").read_text())
        views = {}
        for side in ("front", "back"):
            (folder / f"{side}-projection.png").write_bytes(b"png")
            views[side] = {"warnings": [], "images": ["projection"]}
        (folder / "report.json").write_text(json.dumps(dict(warnings=[], views=views)))
        return subprocess.CompletedProcess(args, 0)

    def inspect(self):
        return inspect_texture(self.store, "demo", self.body, self.runner)

    def test_no_reference_read_only(self):
        before = self.store.get_project("demo")
        report = self.inspect()
        self.assertEqual(report["texture_views"], [])
        self.assertTrue(report["warnings"])
        self.assertNotIn("reference_front", self.inputs)
        self.assertEqual(base64.b64decode(report["views"]["front"]["images"]["projection"]), b"png")
        self.assertEqual(report["sources"]["model"]["path"], "parts/group_head.glb")
        self.assertEqual(self.store.get_project("demo"), before)
        self.assertFalse(Path(self.runner.run.call_args.args[1][0]).exists())

    def test_texture_views_and_reference_priority(self):
        for name in ("head_front.jpg", "head_back.png", "hair_front.png", "hair_front.jpg"):
            (self.refs / ("ref_" + name)).touch()
        report = self.inspect()
        self.assertIn("reference_back", report["sources"])
        self.assertEqual(report["texture_views"], ["front"])
        self.body["group"] = "hair"
        self.assertEqual(self.inspect()["texture_views"], ["front"])
        self.assertTrue(self.inputs["reference_front"].endswith("ref_hair_front.png"))
        (self.refs / "ref_hair_back.webp").touch()
        self.assertEqual(self.inspect()["texture_views"], ["front", "back"])

    def test_uv_inputs_are_opt_in_and_checked_again_after_render(self):
        uv = self.root / "textures/uv_head_01.glb"
        uv.write_bytes(b"before")
        (self.root / "textures/texture_head_01.glb").touch()
        self.assertNotIn("uv", self.inspect()["sources"])
        self.body["uv_source"] = "unknown"
        with self.assertRaises(InvalidInput):
            self.inspect()
        self.body["uv_source"] = "uv"
        sources = self.inspect()["sources"]
        self.assertIn("uv", sources)
        self.assertNotIn("texture", sources)

        def change(*args, **kwargs):
            uv.write_bytes(b"after")
            return self.render(*args, **kwargs)
        self.runner.run.side_effect = change
        with self.assertRaisesRegex(InvalidInput, "重新检查"):
            self.inspect()

    def test_reject_unknown_group_and_stale_revision(self):
        for group in ("../head", "", "missing", None):
            self.body["group"] = group
            with self.assertRaises(InvalidInput):
                self.inspect()
        self.body = dict(group="head")
        with self.assertRaises(InvalidInput):
            self.inspect()
        self.body["expected_revision"] = 3
        with self.assertRaises(StaleRevision):
            self.inspect()
        self.runner.run.assert_not_called()

    def test_reject_change_during_inspection_even_at_same_revision(self):
        def change(*args, **kwargs):
            (self.refs / "ref_head_front.png").write_bytes(b"new")
            return self.render(*args, **kwargs)
        self.runner.run.side_effect = change
        with self.assertRaisesRegex(InvalidInput, "重新检查"):
            self.inspect()

    def test_old_reference_is_an_advisory_for_that_side(self):
        ref = self.refs / "ref_hair_front.png"
        ref.touch()
        os.utime(ref, (1, 1))
        self.body["group"] = "hair"
        report = self.inspect()
        self.assertEqual(report["texture_views"], ["front"])
        self.assertIn("参考图早于", report["views"]["front"]["warnings"][0])
        self.assertEqual(report["views"]["back"]["warnings"], [])

    def test_revision_change_during_render(self):
        def change(*args, **kwargs):
            self.store.set_groups("demo", {}, {}, expected_revision=1)
            return self.render(*args, **kwargs)
        self.runner.run.side_effect = change
        with self.assertRaises(StaleRevision):
            self.inspect()

    def test_timeout(self):
        self.runner.run.side_effect = subprocess.TimeoutExpired("blender", 180)
        with self.assertRaisesRegex(BlenderStepError, "超时"):
            self.inspect()
