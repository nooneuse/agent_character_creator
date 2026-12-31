# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, review_policy as policy


class PolicyTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        for name in ("one", "two"):
            self.store.create_project(name)
        self.root = self.store.project_dir("one")

    def call(self, action, **options):
        return policy.execute(self.store, "one", dict(action=action, expected_revision=1, **options))

    def test_matrix_and_priorities(self):
        for kind in policy.CHECKS:
            for mode in policy.MODES:
                with self.subTest(task=kind, mode=mode):
                    plan = self.call("plan", task=kind, review_mode=mode, method="bogus", technicalClear=True)["review"]
                    separate = mode == "fine" or (mode == "standard" and kind in
                                                  ("hair_rebuild", "face_topology", "expressions"))
                    self.assertEqual("independent" if separate else "self", plan["method"])
                    self.assertEqual(3 if kind == "rig" else 1, plan["schema"])
                    self.assertEqual("once", plan["source"])
                    self.assertNotIn("technicalClear", plan)
                    self.assertTrue(plan["readonly"])
        for wrong in [None, "", True, "other", []]:
            with self.assertRaises(InvalidInput):
                self.call("plan", task="hair_rebuild", review_mode=wrong)
        self.assertEqual(self.call("get")["mode"], "standard")

    def test_pose_priority_brief_stays_in_rig_review(self):
        for mode in policy.MODES:
            with self.subTest(mode=mode):
                result = self.call("plan", task="rig", review_mode=mode)
                self.assertTrue(result["review"]["readonly"])
                for cue in ("全身快查", "胸背腰腹", "实际交付机位", "全身关键姿态", "局部返工复查目标和联动区", "姿态优先级", "P00", "站立、半蹲、完全下蹲", "双向过渡"):
                    self.assertIn(cue, result["agent_instruction"])
                self.assertIn("抽帧不能证明连续运动通过", result["agent_instruction"])
                prompt = result["agent_instruction"]
                self.assertIn("openP00", prompt)
                self.assertIn("p00FollowUp", prompt)
                self.assertNotIn("正式验收的 files", prompt)
                self.assertIn("只读复检不派修", prompt)
                self.assertNotIn("自行派单", prompt)
                self.assertLess(prompt.index("先单看本稿"), prompt.index("同帧查退步"))
                self.assertEqual("recheck" in prompt, mode == "fine")
                self.assertEqual("hostForm" in prompt, mode == "fine")
                self.assertNotIn("另请新上下文制作员", prompt)
        self.assertNotIn("姿态优先级", self.call("plan", task="expressions")["agent_instruction"])

    def test_preference_cas_and_issued_snapshot(self):
        initial = self.call("plan", task="expressions")["review"]
        self.assertEqual(initial, self.call("plan", task="expressions")["review"])
        self.call("save", mode="quick", rig_mode="quick", preference_version=0)
        for wrong in [0, True, 2]:
            with self.assertRaises(InvalidInput):
                self.call("save", mode="fine", preference_version=wrong)
        with self.assertRaises(StaleRevision):
            policy.execute(self.store, "one", dict(action="save", mode="fine", expected_revision=2, preference_version=1))
        self.assertEqual(self.store.get_project("one")["revision"], 1)
        self.assertEqual(policy.preferences(self.store.project_dir("two"))["mode"], "standard")
        self.assertEqual(self.call("plan", task="expressions")["review"]["method"], "self")
        self.assertEqual(self.call("plan", task="rig", review_mode="fine")["review"]["method"], "independent")
        self.assertEqual(self.call("plan", task="rig")["review"]["method"], "self")
        saved = self.root / "work/agent-reviews" / initial["key"] / "plan.json"
        self.assertEqual(json.loads(saved.read_text())["method"], "independent")

    def test_rig_default_separate_from_other_stages_and_one_time_overrides(self):
        def project_task(task):
            return self.call("plan", task=task)["review"]
        self.assertEqual("fine", self.call("get")["rig_mode"])
        self.assertEqual("independent", project_task("rig")["method"])
        self.assertEqual("standard", project_task("release")["mode"])
        self.assertEqual("self", self.call("plan", task="rig", review_mode="standard")["review"]["method"])
        self.assertEqual("fine", project_task("rig")["mode"])
        with self.assertRaises(InvalidInput):
            self.call("save", mode="standard", rig_mode=None, preference_version=0)
        self.call("save", mode="fine", rig_mode="standard", preference_version=0)
        self.assertEqual("self", project_task("rig")["method"])
        self.assertEqual("independent", project_task("release")["method"])
        self.call("save", mode="quick", preference_version=1)
        self.assertEqual("standard", project_task("rig")["mode"])
        legacy = self.root / ".review/preferences.json"
        legacy.write_text(json.dumps(dict(mode="quick", preference_version=3)))
        self.assertEqual("quick", project_task("rig")["mode"])

    def test_cli_and_mcp_use_same_project_setting(self):
        cli = [sys.executable, "-m", "server.cli", "--projects-root", str(self.root.parent),
               "review", "save", "--id", "one", "--expected-revision", "1", "--preference-version", "0",
               "--mode", "quick", "--rig-mode", "fine"]
        self.assertEqual(json.loads(subprocess.check_output(cli))["rig_mode"], "fine")
        request = dict(id=1, method="tools/call", params=dict(name="review", arguments=dict(
            id="one", action="plan", task="rig", expected_revision=1)))
        reply = subprocess.check_output([sys.executable, "mcp/history_stdio.py",
                                         "--projects-root", str(self.root.parent)], input=json.dumps(request).encode())
        plan = json.loads(json.loads(reply)["result"]["content"][0]["text"])["review"]
        self.assertEqual(plan["method"], "independent")
        self.assertEqual(self.call("status", key=plan["key"])["report"], {"state": "new"})

    def test_links_and_untrusted_paths(self):
        (self.root / ".review").symlink_to(self.store.project_dir("two"))
        with self.assertRaises(InvalidInput):
            self.call("save", mode="quick", preference_version=0)
        for key, workspace in [("../", None), ("0"*64, ".."), ("0"*64, None)]:
            with self.assertRaises(InvalidInput):
                self.call("status", key=key, workspace=workspace)
