# SPDX-License-Identifier: Apache-2.0
"""Offline contracts for Stage 2 reports and Stage 3 source selection."""

from hashlib import sha256
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

from server.project_store import ProjectStore
from server.services import BlenderStepError, InvalidInput, StaleRevision
from server.services.candidate_checks import inspect_candidate
from server.services.jobs import ProviderJobs, download_to_slot
from server.services.parts import compare_parts, parts_group_bundle, segment_agent_bundle, segment_parts


class InputTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name))
        self.store.create_project("test")
        self.project = self.store.project_dir("test")
        self.slot = "candidate_head_01"
        self.path = self.project / "candidates" / (self.slot + ".fbx")
        self.payload = {"provider": "tripo_cn", "role": "head", "expected_revision": 3}
        settings = Mock()
        settings.inspect_providers.return_value = {"tripo_cn": {"configured": True}}
        self.client = Mock()
        self.jobs = ProviderJobs(self.store, settings, tripo=self.client)
        self.client.download_file.side_effect = lambda url, path: path.write_bytes(b"Kaydara FBX Binary")
        download_to_slot(self.jobs, "test", dict(stage="generation", status="success", provider="tripo_cn", job_id="job",
                         provider_task_id="task", output={"model_url": "https://example.test/model.fbx"}), self.slot)
        self.store.select_candidates("test", {"head": self.slot}, expected_revision=2)
        self.client.reset_mock()

    def segment(self, **kwargs):
        return segment_parts(self.jobs, "test", {**self.payload, **kwargs})

    def inspect(self, runner, **kwargs):
        return inspect_candidate(self.store, "test", {**self.payload, "slot": self.slot, **kwargs}, runner)

    def test_compare_parts_is_read_only_and_rechecks_input(self):
        split = self.project / "parts/parts_head_segmented.glb"
        split.write_bytes(b"split")
        before = self.store.get_project("test")
        runner = Mock()

        def compare(script, args, **kwargs):
            self.assertEqual(script.name, "segment_comparison.py")
            self.assertEqual(list(map(Path, args[:2])), [self.path, split])
            work = Path(args[2])
            (work / "report.json").write_text(json.dumps({"source": {"count": 1}, "split": {"count": 1}}))
            (work / "views.bin").write_bytes(bytes(216))
            return SimpleNamespace(returncode=0)

        runner.run.side_effect = compare
        report = compare_parts(self.store, "test", self.payload, runner)
        self.assertNotIn("views", report)
        self.assertEqual(report["slot"], self.slot)
        self.assertEqual(report["modified"], [])
        prompt = parts_group_bundle(self.store, "test", {}, "blender")["agent_instruction"]
        self.assertIn("compare-parts --id test --role head --expected-revision 3", prompt)
        self.assertNotIn("compare-parts --id test --role body", prompt)
        self.assertEqual(report["split_sha256"], sha256(b"split").hexdigest())
        out = compare_parts(self.store, "test", self.payload, runner, views=True)
        self.assertEqual(len(out["views"]), 288)
        self.assertEqual(self.store.get_project("test"), before)
        self.assertFalse(Path(runner.run.call_args.args[1][-1]).exists())

        def changed(*args, **kwargs):
            result = compare(*args, **kwargs)
            split.write_bytes(b"other")
            return result

        runner.run.side_effect = changed
        with self.assertRaisesRegex(InvalidInput, "模型已变化"):
            compare_parts(self.store, "test", self.payload, runner)

    def test_compare_parts_requires_current_pair(self):
        runner = Mock()
        for kwargs in ({"role": "other"}, {"role": "body"}, {"expected_revision": None}, {}):
            with self.assertRaises(InvalidInput):
                compare_parts(self.store, "test", {**self.payload, **kwargs}, runner)
        with self.assertRaises(StaleRevision):
            compare_parts(self.store, "test", {**self.payload, "expected_revision": 1}, runner)
        runner.run.assert_not_called()

    def test_agent_local_uses_selected_bytes_without_cloud_or_mutation(self):
        payload = dict(self.payload, provider="agent_local")
        before = self.store.get_project("test")
        result = segment_agent_bundle(self.jobs, "test", payload)
        self.assertEqual(result["input_check"]["mode"], "local")
        self.assertEqual(result["target_slot"], "parts_head_segmented")
        text = result["agent_instruction"]
        for required in (self.path.name, sha256(self.path.read_bytes()).hexdigest(), "--expected-revision 3",
                         "不上传、不付费", "运动边界", "parts_head_segmented"):
            self.assertIn(required, text)
        self.assertNotIn("https://", text)
        self.assertNotIn("web_url", result)
        self.assertEqual(before, self.store.get_project("test"))
        for invalid in (dict(expected_revision=None), dict(confirmed=True), dict(copy_id="copy"),
                        dict(input_mode="task_id"), dict(role="body"), dict(web_copy_mode="joined")):
            with self.assertRaises(InvalidInput):
                segment_agent_bundle(self.jobs, "test", {**payload, **invalid})
        with self.assertRaises(StaleRevision):
            segment_agent_bundle(self.jobs, "test", dict(payload, expected_revision=2))
        self.path.write_bytes(b"changed")
        with self.assertRaises(InvalidInput):
            segment_agent_bundle(self.jobs, "test", payload)
        self.assertFalse(self.client.mock_calls)

    def test_agent_segment_channels_are_handoffs_only(self):
        for provider in ("tripo_cn", "tripo_global", "tripo_web_global", "manual_web"):
            payload = dict(self.payload, provider=provider, segmentation_granularity="detailed",
                           split_by_connectivity=False)
            with self.assertRaises(InvalidInput):
                segment_agent_bundle(self.jobs, "test", dict(payload, confirmed=True))
            result = segment_agent_bundle(self.jobs, "test", payload)
            self.assertTrue(result["agent_workflow"])
            text = result["agent_instruction"]
            self.assertIn("detailed", text)
            if provider in ("tripo_cn", "tripo_global"):
                self.assertTrue(result["dry_run"])
                self.assertIn("expected_input", text)
                self.assertIn('"split_by_connectivity": false', text)
                self.assertIn("/mesh/segment", text)
            else:
                self.assertIn(result["web_url"], text)
        self.assertFalse(self.client.mock_calls)

    def test_web_brief_keeps_the_quote_separate_from_technical_checks(self):
        before = self.store.get_project("test")
        for provider, site in (("tripo_web_cn", "国内站"), ("tripo_web_global", "国际站"), ("manual_web", "国内站")):
            with self.subTest(provider=provider):
                out = self.segment(provider=provider, confirmed=True)
                prompt = out["agent_instruction"]
                question, = [line for line in prompt.splitlines() if line.startswith("「")]
                first, scope = question.split("？")
                for item in (site, "头部 01", "档位", "1 次", "报价", "上传"):
                    self.assertIn(item, first)
                self.assertIn("兼容副本", scope)
                self.assertIn("费用条件和技术详情", prompt)
                self.assertIn("本地试切", prompt)
                self.assertIn("贴图眼线和立体睫毛", prompt)
                self.assertIn("后续重建", prompt)
                self.assertNotIn("宽袖", prompt)
                self.assertLess(prompt.index("editable-parts.md"), prompt.index(question))
                self.assertIn("网页授权不含 API", prompt)
                for item in ("rev", "SHA", "FBX", "http", "任务号", "40 积分"):
                    self.assertNotIn(item, question)
                for item in ("已有匹配任务", "未创建拆件任务且未扣费", "已授权", "回读通过", "勿重复提交",
                             "报价改变需重新确认", out["input_check"]["input_sha256"]):
                    self.assertIn(item, prompt)
                self.assertNotIn("split_by_connectivity=", prompt)
                self.assertNotIn("impact protect", prompt)
        (self.project / "parts/parts_head_segmented.glb").touch()
        self.assertIn("impact protect", self.segment(provider="manual_web")["agent_instruction"])
        self.assertEqual(self.store.get_project("test"), before)
        self.assertFalse(self.client.mock_calls)

    def test_web_can_delegate_a_missing_copy_without_nominating_the_source_for_upload(self):
        before = self.store.get_project("test")
        for mode in ("triangulated", "joined", "single"):
            with self.subTest(mode=mode):
                out = self.segment(provider="tripo_web_cn", web_copy_mode=mode)
                self.assertIsNone(out["input_check"])
                self.assertEqual(out["copy_request"]["mode"], mode)
                source = out["copy_request"]["source"]
                self.assertEqual(source["input_sha256"], sha256(self.path.read_bytes()).hexdigest())
                prompt = out["agent_instruction"]
                self.assertIn("本地转换源，勿直接上传", prompt)
                self.assertIn("--slot candidate_head_01 --expected-revision 3 --copy " + mode, prompt)
                self.assertNotIn("首选文件", prompt)
        with self.assertRaises(StaleRevision):
            self.segment(provider="manual_web", expected_revision=2, web_copy_mode="single")
        with self.assertRaises(InvalidInput):
            self.segment(provider="manual_web", web_copy_mode="bad")
        api_check = self.segment()["input_check"]
        with self.assertRaises(InvalidInput):
            self.segment(confirmed=True, expected_input=api_check, web_copy_mode="single")
        self.assertEqual(self.store.get_project("test"), before)
        self.assertFalse(self.client.mock_calls)

    def test_web_repair_can_compare_api_input_without_submitting_or_reusing_parent(self):
        parent = self.project / "candidates/candidate_body_01.fbx"
        parent.write_bytes(b"original")
        self.store.register_asset("test", parent.stem, parent, {
            "provider": "tripo_cn", "provider_task_id": "before-repair",
        }, expected_revision=3)
        repaired = self.project / "candidates/candidate_body_02.fbx"
        repaired.write_bytes(b"local hand repair")
        self.store.register_asset("test", repaired.stem, repaired, {
            "source_slot": parent.stem, "source_sha256": sha256(parent.read_bytes()).hexdigest(),
            "repair": "保留修好的双手",
        }, expected_revision=4)
        before = self.store.select_candidates("test", {"body": repaired.stem}, expected_revision=5)
        args = dict(role="body", expected_revision=6)
        web = self.segment(**args, provider="tripo_web_cn", web_copy_mode="single")
        prompt = web["agent_instruction"]
        self.assertIn("身体 02 的单对象三角面副本", prompt)
        self.assertIn("保留修好的双手", prompt)
        self.assertIn("before-repair 仅供追溯", prompt)
        self.assertIn("本地转换源，勿直接上传", prompt)
        self.assertIsNone(web["input_check"])
        preview = self.segment(**args, confirmed=False)
        self.assertTrue(preview["dry_run"])
        self.assertEqual(preview["resolved_input_mode"], "upload_file")
        self.assertEqual(preview["input_check"]["input_sha256"], sha256(repaired.read_bytes()).hexdigest())
        self.assertEqual(preview["estimated_tasks"], 1)
        self.assertEqual(self.store.get_project("test"), before)
        self.assertFalse(self.client.mock_calls)

    def test_reuse_requires_matching_download_and_channel(self):
        out = self.segment()["input_check"]
        self.assertEqual(out["input"], "task")
        self.assertEqual(out["download_sha256"], sha256(self.path.read_bytes()).hexdigest())
        for provider in ("tripo_global", "tripo_web_cn"):
            self.assertEqual(self.segment(provider=provider)["input_check"]["mode"], "upload_file")
        with self.assertRaises(InvalidInput):
            self.segment(provider="tripo_global", input_mode="task_id", confirmed=True)
        self.path.write_bytes(b"edited after preview")
        self.assertEqual(self.segment()["resolved_input_mode"], "upload_file")
        with self.assertRaises(InvalidInput):
            self.segment(confirmed=True, expected_input=out)
        with self.assertRaises(InvalidInput):
            self.segment(input_mode="task_id", confirmed=True)
        self.path.unlink()
        with self.assertRaises(InvalidInput):
            self.segment(confirmed=True)
        self.assertFalse(self.client.mock_calls)

    def test_reregistering_a_repair_with_old_metadata_does_not_revive_task(self):
        meta = self.store.get_project("test")["assets"][self.slot]["source_meta"]
        self.path.write_bytes(b"repair")
        self.store.register_asset("test", self.slot, self.path, meta, expected_revision=3)
        self.assertEqual(self.segment(expected_revision=4)["resolved_input_mode"], "upload_file")
        self.assertFalse(self.client.mock_calls)

    def test_copy_is_bound_to_slot_source_and_verified_bytes(self):
        def build(_, args, **kw):
            dest = Path(args[args.index("--out") + 1])
            (dest / "upload.fbx").write_bytes(b"single")
            (dest / "report.json").write_text(json.dumps({"copy": {
                "winding_verified": True, "mode": "single", "excluded": []}}))
            return SimpleNamespace(returncode=0)

        runner = Mock()
        runner.run.side_effect = build
        out = self.inspect(runner, copy="single")
        copy_id = out["copy_id"]
        self.assertEqual(self.store.get_project("test")["revision"], 3)
        src = self.segment(copy_id=copy_id)["input_check"]
        self.assertEqual(src["mode"], "upload_file")
        web = self.segment(copy_id=copy_id, provider="manual_web", web_copy_mode="single")
        self.assertIsNone(web["copy_request"])
        self.assertEqual(web["input_check"]["copy_mode"], "single")
        bundle = web["agent_instruction"]
        self.assertNotIn("inspect-candidate", bundle)
        with self.assertRaises(InvalidInput):
            self.segment(copy_id=copy_id, provider="manual_web", web_copy_mode="triangulated")
        self.assertIn(src["input_sha256"], bundle)
        self.assertIn(src["input"], bundle)
        with self.assertRaises(InvalidInput):
            self.segment(copy_id=copy_id, input_mode="task_id")
        original = self.path.read_bytes()
        self.path.write_bytes(b"changed")
        with self.assertRaises(InvalidInput):
            self.segment(copy_id=copy_id)
        self.path.write_bytes(original)
        (self.project / src["input"]).write_bytes(b"bad")
        with self.assertRaises(InvalidInput):
            self.segment(copy_id=copy_id, provider="tripo_web_global", web_copy_mode="single")
        with self.assertRaises(InvalidInput):
            self.segment(copy_id=copy_id, confirmed=True)
        self.assertFalse(self.client.mock_calls)

    def test_changed_bytes_and_missing_confirmation_never_upload(self):
        self.path.write_bytes(b"locally edited")
        with self.assertRaises(InvalidInput):
            self.segment(confirmed=True)
        self.assertFalse(self.client.mock_calls)
        check = self.segment()["input_check"]
        api = self.client.return_value
        api.upload_file.side_effect = lambda snapshot: snapshot.read_bytes().decode()
        api.submit_segment.return_value = {"task_id": "segment_result"}
        result = self.segment(confirmed=True, expected_input=check)
        self.assertEqual(api.submit_segment.call_args.kwargs["input"], "locally edited")
        self.assertEqual(result["job"]["params"]["input_check"], check)

    def test_edit_during_upload_cancels_paid_request(self):
        api = self.client.return_value
        check = self.segment(input_mode="upload_file")["input_check"]
        api.upload_file.side_effect = lambda _: self.path.write_bytes(b"edited")
        with self.assertRaises(InvalidInput):
            self.segment(input_mode="upload_file", confirmed=True, expected_input=check)
        api.submit_segment.assert_not_called()

    def test_new_selection_during_upload_preserves_revision_conflict(self):
        api = self.client.return_value
        check = self.segment(input_mode="upload_file")["input_check"]
        api.upload_file.side_effect = lambda _: self.store.select_candidates(
            "test", {"head": self.slot}, expected_revision=3,
        )
        with self.assertRaises(StaleRevision):
            self.segment(input_mode="upload_file", confirmed=True, expected_input=check)
        api.submit_segment.assert_not_called()

    def test_normal_summary_and_sheet_are_published_together(self):
        counts = {"corners": 4, "opposed": 1, "grazing": 2, "unknown": 0}
        def build(_, args, **kw):
            dest = Path(args[args.index("--out") + 1])
            (dest / "report.json").write_text(json.dumps({"objects": [{}], "polygons": 1, "normals": counts}))
            for name in sheets:
                (dest / (name + ".png")).write_bytes(b"image")
            return SimpleNamespace(returncode=0)

        sheets = ["culling", "components", "oblique"]
        runner = Mock()
        runner.run.side_effect = build
        with self.assertRaises(BlenderStepError):
            self.inspect(runner)
        sheets.append("normals")
        result = self.inspect(runner)
        self.assertEqual(result["normals"], counts)
        self.assertTrue((self.project / result["directory"] / "normals.png").is_file())
        self.assertEqual(self.store.get_project("test")["revision"], 3)

    def test_revision_change_during_inspection_discards_result(self):
        def build(_, args, **kw):
            dest = Path(args[args.index("--out") + 1])
            (dest / "report.json").write_text(json.dumps({
                "objects": [{}], "polygons": 1,
                "normals": {"corners": 3, "opposed": 1, "grazing": 0, "unknown": 0},
            }))
            for name in ("culling", "oblique", "components", "normals"):
                (dest / (name + ".png")).write_bytes(b"image")
            self.store.select_candidates("test", {"head": self.slot}, expected_revision=3)
            return SimpleNamespace(returncode=0)

        runner = Mock()
        runner.run.side_effect = build
        with self.assertRaises(StaleRevision):
            self.inspect(runner)
        self.assertFalse(list((self.project / "work/candidate_checks").iterdir()))

    def test_stale_failed_or_unknown_input_never_publishes(self):
        runner = Mock()
        with self.assertRaises(StaleRevision):
            self.inspect(runner, expected_revision=2)
        with self.assertRaises(InvalidInput):
            self.inspect(runner, slot="../head")
        runner.run.assert_not_called()
        runner.run.return_value = SimpleNamespace(returncode=1, stderr="invalid", stdout="")
        with self.assertRaises(BlenderStepError):
            self.inspect(runner)
        self.assertFalse(list((self.project / "work/candidate_checks").iterdir()))
