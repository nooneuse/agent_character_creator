# SPDX-License-Identifier: Apache-2.0
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from mcp.history_stdio import dispatch
from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, impact, permissions, rework, workflow
from server.settings_store import SettingsStore
from server.test_rework import vrm


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.settings = SettingsStore(self.root.parent / "settings.json")
        self.seq = 0
        self.rev = 1
        self.report = dict(changes="调整帽檐", checks="核对正面和侧面", issues="后侧待查", recommendation="补看背面")

    def call(self, action, **kw):
        if action not in workflow.READ:
            kw.setdefault("sequence", self.seq)
        kw.setdefault("expected_revision", self.rev)
        res = workflow.execute(self.store, "demo", dict(action=action, **kw), settings=self.settings)
        self.seq = res["sequence"]
        return res

    def prepare(self, operation="refs", **kw):
        return self.call("prepare", operation=operation, goal="保留帽子", **kw)["task"]["id"]

    def test_recovery_across_hosts_and_revision_change(self):
        self.assertEqual(self.call("status")["suggestion"]["stage"], "refs")
        self.assertFalse((self.root / workflow.DIRECTORY).exists())
        self.call("remember", goal="舞台装", decisions="红帽子", pending="选色")
        self.assertEqual(self.call("status")["suggestion"]["kind"], "decision")
        self.call("remember", pending="")
        task = self.prepare()
        first = self.call("status")
        self.assertIsNone(first["latest"])
        self.assertEqual(first["active"]["state"], "prepared")
        self.assertIn(f"--projects-root {self.root.parent} asset-register", self.call("resume")["agent_instruction"])
        self.call("assign", task=task, worker="worker-1")
        with self.assertRaises(InvalidInput):
            self.prepare()
        with self.assertRaises(InvalidInput):
            self.call("remember", sequence=0, goal="旧窗口")
        with self.assertRaises(StaleRevision):
            self.call("status", expected_revision=0)
        self.assertFalse((self.root / "work/ref_prompts.json").exists())
        path = self.root / "images/concept_three_view.png"
        path.write_bytes(b"first")
        self.rev = self.store.register_asset("demo", "concept_three_view", path, expected_revision=1)["revision"]
        resumed = json.loads(subprocess.check_output([sys.executable, "-B", "-m", "server.cli",
            "--projects-root", str(self.root.parent), "workflow", "resume", "--expected-revision", "2", "--id", "demo"]))
        self.assertTrue(resumed["revision_changed"])
        self.assertEqual(resumed["task"]["worker"], "worker-1")
        self.assertEqual(resumed["memory"]["decisions"], "红帽子")
        delivery = self.call("deliver", task=task, files=["images/concept_three_view.png"], **self.report)["task"]
        self.assertEqual((delivery["input_revision"], delivery["output_revision"]), (1, 2))
        self.assertEqual(delivery["review_state"], "new")
        self.call("feedback", task=task, comment="帽檐窄一些")
        reply = dispatch(self.store, {"method": "tools/call", "params": {"name": "workflow",
                        "arguments": dict(action="status", id="demo", expected_revision=2)}})
        result = json.loads(reply["result"]["content"][0]["text"])
        self.assertEqual(result["suggestion"]["kind"], "feedback")
        self.assertNotIn("agent_instruction", result)
        retry = self.prepare(parent=task)
        self.assertEqual(self.call("resume")["feedback"], ["帽檐窄一些"])
        self.call("cancel", task=retry, reason="停止本轮")
        self.assertEqual(self.call("status")["feedback"][0]["task"], task)
        path.write_bytes(b"external edit")
        latest = self.call("status")["latest"]
        self.assertFalse(latest["files_current"])
        self.assertNotIn("url", latest)
        with self.assertRaises(InvalidInput):
            self.prepare(parent=task)
        self.call("resolve", task=task, decision="不再改旧稿")
        self.assertFalse(self.call("status")["feedback"])
        self.assertEqual(self.store.get_project("demo")["revision"], 2)

    def test_workspace_round_trip_never_promotes(self):
        (self.root / impact.READY).write_bytes(b"BLENDER original")
        (self.root / rework.PREVIEW).write_bytes(vrm("initial"))
        base = self.prepare("rig")
        self.call("assign", task=base, worker="maker")
        self.call("deliver", task=base, files=sorted(rework.PAIR), **self.report)
        self.call("feedback", task=base, comment="改善袖口")
        with self.assertRaises(InvalidInput):
            self.prepare("rig", parent=base)
        draft = rework.execute(self.store, "demo", dict(action="create", expected_revision=1, stage="rig",
                               paths=sorted(rework.PAIR), goal="袖口", preserve="表情"))
        workspace = draft["task"]["workspace"]
        self.assertEqual(self.call("status")["workspaces"][0]["workspace"], workspace)
        child = self.prepare("rig", parent=base, workspace=workspace)
        self.assertIn(str(Path(draft["directory"]) / "files"), self.call("resume")["agent_instruction"])
        self.call("assign", task=child, worker="maker")
        folder = Path(draft["directory"]) / "files"
        (folder / impact.READY).write_bytes(b"BLENDER changed")
        (folder / rework.PREVIEW).write_bytes(vrm("changed"))
        result = self.call("deliver", task=child, **self.report)["task"]
        self.assertIn(workspace, result["viewer"])
        self.assertIn("comparison", result)
        self.assertEqual(result["review"]["method"], "independent")
        self.assertEqual(result["review_state"], "new")
        self.assertEqual((self.root / rework.PREVIEW).read_bytes(), vrm("initial"))
        (folder / rework.PREVIEW).write_bytes(vrm("different"))
        with self.assertRaises(InvalidInput):
            self.call("feedback", task=child, comment="继续")

    def test_readiness_and_bundles_without_provider_calls(self):
        for r in ("head", "body"):
            for v in ("front", "left", "back", "right"):
                (self.root / f"images/{r}_{v}.png").write_bytes(b"image")
        self.assertEqual(self.call("status")["suggestion"]["stage"], "candidates")
        with patch("server.services.jobs.ProviderJobs.submit_task", side_effect=AssertionError):
            for provider in ("tripo_web_cn", "tripo_cn"):
                task = self.prepare("candidates", options=dict(role="head", provider=provider))
                self.assertIn("head_front", self.call("resume")["agent_instruction"])
                self.call("cancel", task=task, reason="改方案")
        for r in ("head", "body"):
            slot = f"candidate_{r}_01"
            path = self.root / f"candidates/{slot}.glb"
            path.write_bytes(b"model")
            self.rev = self.store.register_asset("demo", slot, path, expected_revision=self.rev)["revision"]
        self.assertEqual(self.call("status")["suggestion"]["kind"], "decision")
        self.rev = self.store.select_candidates("demo", dict(head="candidate_head_01", body="candidate_body_01"),
                                                 expected_revision=self.rev)["revision"]
        self.assertEqual(self.call("status")["suggestion"]["stage"], "groups")
        for op, options in (("segment", dict(role="head", provider="agent_local")), ("rig", {}),
                            ("expressions", {}), ("vrm", {})):
            task = self.prepare(op, options=options)
            self.assertIn("SKILL.md", self.call("resume")["agent_instruction"])
            self.call("cancel", task=task, reason="停止")
        path.write_bytes(b"external")
        self.assertEqual(self.call("status")["suggestion"]["kind"], "inspect")
        self.assertFalse(self.store.get_project("demo")["jobs"])

    def test_pending_jobs_grants_and_candidate_stage(self):
        permissions.local(self.store, "demo", dict(action="authorize", stage="project", provider="tripo_web_cn",
            expected_revision=1, limit=2, allow_upload=True, confirmed=True, request_id="message1",
            evidence="这两次可在网页端上传"))
        self.store.record_job_submitted("demo", "generation", "tripo_cn", "model", "remote", 1,
                                        {"public_urls": ["private"]}, expected_revision=1)
        self.rev = 2
        info = self.call("status")
        self.assertEqual(info["suggestion"]["kind"], "reconcile")
        self.assertEqual(info["channels"][0]["remaining"], 2)
        self.assertNotIn("private", str(info))
        self.assertNotIn("evidence", info["channels"][0])
        self.assertNotIn("accounts", info["channels"][0])
        (self.root / "images/head_front.png").write_bytes(b"front")
        self.prepare("candidates", options=dict(role="head", provider="tripo_web_cn"))
        self.assertIn("余 2/2", self.call("resume")["agent_instruction"])
        self.assertEqual(self.call("status")["channels"], info["channels"])

    def test_assembly_briefs_and_stale_preview(self):
        for role in ("head", "body"):
            (self.root / f"parts/parts_{role}_segmented.glb").write_bytes(b"parts")
        self.assertEqual(self.call("status")["suggestion"]["operation"], "groups")
        groups = self.prepare("groups")
        self.call("cancel", task=groups, reason="已在 Studio 中完成")
        (self.root / impact.CLASSIFIED).write_bytes(b"BLENDER")
        (self.root / "parts/group_hair.glb").write_bytes(b"group")
        info = self.call("status")
        self.assertIn("hair", info["texture"]["missing"])
        self.assertEqual(info["suggestion"]["operation"], "texture")
        texture = self.prepare("texture", options={"uv_provider": "tripo_web_global"})
        self.call("cancel", task=texture, reason="先核对组装")
        (self.root / impact.CHAR).write_bytes(b"BLENDER")
        (self.root / "work/assembly_params.json").write_text('{"textured_groups":["hair"]}')
        self.assertTrue(self.call("status")["texture"]["preview_stale"])
        self.assertEqual(self.call("status")["suggestion"]["kind"], "inspect")
        self.prepare("proportion")
        self.assertIn("proportion_state.json", self.call("resume")["agent_instruction"])

    def test_copy_does_not_resume_commands_targeting_original(self):
        task = self.prepare()
        copied = ProjectStore(self.root.parent / "elsewhere")
        shutil.copytree(self.root, copied.project_dir("demo"))
        self.store = copied
        self.assertTrue(self.call("status")["active"]["relocated"])
        with self.assertRaises(InvalidInput):
            self.call("resume")
        with self.assertRaises(InvalidInput):
            self.call("assign", task=task, worker="new")
        self.call("cancel", task=task, reason="项目目录已变")
        self.prepare()
        self.assertIn(str(copied.project_dir("demo")), self.call("resume")["agent_instruction"])

    def test_no_submission_or_invalid_files(self):
        for options in (dict(confirmed=True), dict(grant_id="id"), dict(public_urls=["private"])):
            with self.assertRaises(InvalidInput):
                self.prepare("candidates", options=options)
        task = self.prepare()
        self.call("assign", task=task, worker="host-local")
        (self.root / "work/shortcut").symlink_to(self.root / "project.json")
        for f in ("work/shortcut", "work/missing", "work/../project.json", "/tmp/absolute", ".workflow/journal.json"):
            with self.assertRaises(InvalidInput):
                self.call("deliver", task=task, files=[f], **self.report)
        self.assertEqual(self.call("status")["active"]["state"], "assigned")
        (self.root / workflow.DIRECTORY / "journal.json").write_text("{}")
        with self.assertRaises(InvalidInput):
            self.call("remember", goal="覆盖")
