# SPDX-License-Identifier: Apache-2.0
import json
import math
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, texture_advice
from server.services.materials_and_assembly import texture_agent_bundle
from server.settings_store import SettingsStore


class Advice(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        self.settings = SettingsStore(Path(tmp.name) / "settings.json")
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.areas = {"dress": .48, "lace": .02, "hands": .05, "coat": .45}
        self.project = self.store.set_groups(
            "demo", {"upper_body": {"parts": list(self.areas)}}, {"fixed": {"parts": ["coat", "hands"]},
            "swing_skirt": {"parts": ["dress", "lace"]}}, expected_revision=1,
            material_groups={"skin": {"parts": ["hands"]}, "clothes": {"parts": ["coat", "dress", "lace"]}})
        self.body = dict(group="upper_body", expected_revision=2)
        self.model = self.root / "parts/group_upper_body.glb"
        self.model.write_bytes(b"glb")
        (self.root / "work/parts_classified.blend").touch()
        self.runner = Mock()
        self.runner.run.side_effect = self.run_measure

    def run_measure(self, script, args, **kwargs):
        self.assertEqual(script.name, "texture_batches.py")
        stage = Path(args[0])
        inputs = json.loads((stage / "input.json").read_bytes())["measure"]
        self.assertEqual([v["group"] for v in inputs], ["upper_body"])
        (stage / "result.json").write_text(json.dumps({"upper_body": self.areas}))
        return Mock(returncode=0)

    def inspect(self, **params):
        return texture_advice.advice(self.store, "demo", {**self.body, **params}, self.runner)

    def test_measurements_and_deduplication(self):
        r = self.inspect()
        self.assertAlmostEqual(r["density"], math.sqrt(.65)*4.096)
        self.assertEqual([o["label"] for o in r["options"]], ["swing_skirt", "skin"])
        self.assertAlmostEqual(r["options"][0]["rest_gain"], math.sqrt(2)-1)
        self.assertAlmostEqual(r["options"][0]["gain"], math.sqrt(2)-1)
        self.assertIn("沿用整组", r["options"][1]["hint"])
        self.assertIn("仅做本地分析", r["agent_instruction"])
        self.assertIn('"revision": 2', r["agent_instruction"])
        self.assertEqual(self.project, self.store.get_project("demo"))
        self.assertFalse((self.root / "textures/texturePlan.json").exists())

    def test_both_entry_points_agree_and_skip_existing_work(self):
        text = texture_advice.summary("upper_body", self.inspect())
        for managed in [True, False]:
            prompt = texture_agent_bundle(self.store, "demo", {}, self.settings,
                                          managed=managed, runner=self.runner)["agent_instruction"]
            self.assertIn(text, prompt)
            self.assertIn("停用旧清单", prompt)
        self.runner.reset_mock()
        (self.root / "textures/uv_upper_body_01.glb").write_bytes(b"uv")
        prompt = texture_agent_bundle(self.store, "demo", {}, self.settings, runner=self.runner)
        self.assertNotIn("首次分图判断", prompt["agent_instruction"])
        self.runner.run.assert_not_called()
        self.assertIn("已有文件 uv", self.inspect()["agent_instruction"])

    def test_missing_or_unmatched_areas_do_not_invent_gains(self):
        self.runner.run.side_effect = subprocess.TimeoutExpired("Blender", 90)
        r = self.inspect()
        self.assertIn("warning", r)
        self.assertNotIn("density", r)
        self.assertIn("hands", r["agent_instruction"])
        prompt = texture_agent_bundle(self.store, "demo", {}, self.settings, runner=self.runner)
        self.assertIn("面积未核实", prompt["agent_instruction"])
        self.assertEqual(prompt["pending_uv_groups"], ["upper_body"])
        for areas in [{}, {"dress": .5}, dict(self.areas, coat=0), dict(self.areas, lace=float("nan"))]:
            self.assertIn("warning", texture_advice.estimate(self.project["groups"], "upper_body", areas))

    def test_scope_conflicts_and_changed_source(self):
        with self.assertRaises(StaleRevision):
            self.inspect(expected_revision=1)
        for changes in [dict(expected_revision=True), dict(group="../upper_body"), dict(group=None)]:
            with self.assertRaises(InvalidInput):
                self.inspect(**changes)
        self.runner.run.assert_not_called()

        def mutate(*args, **kwargs):
            self.model.write_bytes(b"changed")
            return self.run_measure(*args, **kwargs)
        self.runner.run.side_effect = mutate
        with self.assertRaisesRegex(InvalidInput, "已更新"):
            self.inspect()
