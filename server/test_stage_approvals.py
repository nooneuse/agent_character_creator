# SPDX-License-Identifier: Apache-2.0
"""Offline stage approval tests. Never use the user's configuration or contact providers."""
import concurrent.futures
import json
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, approvals, history
from server.services.jobs import ProviderJobs
from server.settings_store import SettingsStore
from server.web_server import ReusableThreadingServer, StudioHandler


class AllowanceTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.model = self.root / "parts/group_hair.glb"
        self.model.write_bytes(b"hair")
        self.cfg = SettingsStore(Path(tmp.name) / "test.json")
        self.cfg.resolve_provider_key = Mock(return_value="test-key")
        self.cfg.inspect_providers = Mock(return_value={p: {"configured": True}
                                                       for p in (*approvals.TRIPO, *approvals.EXTRA_IMAGES)})
        self.client = Mock()
        self.client.upload_file.return_value = "token"
        self.client.submit_uv.return_value = {"task_id": "uv-1"}
        self.client.submit_texture.return_value = {"task_id": "tex-1"}
        self.client.submit_segment.return_value = {"task_id": "seg-1"}
        self.client.submit_multiview.return_value = {"task_id": "candidate-1"}
        self.client.submit_rig.return_value = {"task_id": "rig-1"}
        self.client.submit_text_to_image.return_value = {"task_id": "ref-1"}
        self.handler = SimpleNamespace(store=self.store, settings_store=self.cfg,
            server=SimpleNamespace(openai_image_submit_lock=threading.Lock()), image_client_factories={},
            provider_jobs=ProviderJobs(self.store, self.cfg, tripo=Mock(return_value=self.client)))
        self.stage = "proportion"
        self.rev = 1
        self.gid = None

    def run_action(self, action, **kwargs):
        body = {"stage": self.stage, "action": action, "expected_revision": self.rev, "grant_id": self.gid, **kwargs}
        return approvals.execute(self.handler, "demo", body)

    def grant(self, route="uv.tripo_cn", target="hair", limit=1, **options):
        plan = self.run_action("status")["plan"]
        args = dict(plan_token=plan["token"], targets=[target], rules={route: {"limit": limit}},
                    confirmed=True, allow_upload=True)
        args.update(options)
        g = self.run_action("grant", **args)["grant"]
        self.gid = g["id"]
        return g

    def preview(self, route="uv.tripo_cn", target="hair", rid="req1", **kwargs):
        body = dict(route=route, target=target, request_id=rid, **kwargs)
        preview = self.run_action("preview", **body)
        return dict(body, preview_token=preview["preview_token"], confirmed=True)

    def submit(self, *args, **kwargs):
        result = self.run_action("submit", **self.preview(*args, **kwargs))
        self.rev = result["revision"]
        return result

    def test_rig_preparation_is_local_and_only_exported_model_can_be_authorized(self):
        self.stage = "rig"
        work = self.root / "work"
        missing = self.run_action("status")["plan"]
        self.assertFalse(missing["can_prepare_rig"])
        self.assertEqual(missing["inputs"], {})

        (work / "character.blend").write_bytes(b"assembled")
        before = self.run_action("status")["plan"]
        self.assertTrue(before["can_prepare_rig"])
        self.assertEqual(before["inputs"], {})
        with self.assertRaises(InvalidInput):
            self.grant("rig.tripo_cn", "rig")

        (work / "rig_input_hairless.glb").write_bytes(b"hairless")
        ready = self.run_action("status")
        self.assertNotIn("can_prepare_rig", ready["plan"])
        self.assertEqual(ready["plan"]["inputs"]["rig"]["model"]["path"], "work/rig_input_hairless.glb")
        self.assertEqual(ready["grants"], [])
        self.assertFalse((self.root / approvals.FILE).exists())
        self.assertFalse(self.client.mock_calls)
        with self.assertRaises(InvalidInput):
            self.grant("rig.tripo_cn", "rig", plan_token=before["token"])

    def test_grant_requires_exact_scope_revision_and_explicit_consent(self):
        for opt in (dict(allow_upload=False), dict(confirmed=1), dict(plan_token="stale"),
                    dict(targets=["head"]), dict(limit=True), dict(limit=0), dict(limit=101),
                    dict(rules={"rig.tripo_cn": {"limit": 1}})):
            with self.assertRaises(InvalidInput):
                self.grant(**opt)
        self.grant()
        for opt in (dict(route="uv.tripo_global"), dict(target="body"), dict(route="texture.tripo_cn")):
            with self.assertRaises(InvalidInput):
                self.preview(**opt)
        with self.assertRaises(InvalidInput):
            self.run_action("revoke", stage="groups")
        with self.assertRaises(StaleRevision):
            self.run_action("revoke", expected_revision=2)
        self.store.create_project("other")
        with self.assertRaises(InvalidInput):
            approvals.execute(self.handler, "other", dict(stage=self.stage, action="revoke",
                                                         grant_id=self.gid, expected_revision=1))
        self.assertEqual(self.client.method_calls, [])
        self.assertNotIn("test-key", (self.root / approvals.FILE).read_text())

    def test_input_or_account_change_prevents_even_upload(self):
        self.grant()
        args = self.preview()
        self.model.write_bytes(b"new")
        with self.assertRaises(InvalidInput):
            self.run_action("submit", **args)
        self.model.write_bytes(b"hair")
        self.cfg.resolve_provider_key.return_value = "another"
        with self.assertRaises(InvalidInput):
            self.run_action("submit", **args)
        self.assertEqual(self.client.method_calls, [])

    def test_batch_approval_is_bound_to_each_input_and_charged_per_task(self):
        from server.services import texture_batches
        rows = {}
        for key, name in (("batch1", "刘海"), ("batch2", "后发")):
            rows[key] = dict(group=key, parent="hair", name=name, parts=[name])
            (self.root / f"textures/{key}.glb").write_bytes(key.encode())
        with patch.object(texture_batches, "active", return_value=rows):
            grant = self.grant(targets=list(rows))
            self.assertEqual(grant["labels"]["batch1"], "hair / 刘海")
            self.assertNotIn("hair", grant["inputs"])
            self.assertRaises(InvalidInput, self.preview, target="hair")
            self.submit(target="batch1")
            self.client.upload_file.assert_called_once_with(self.root / "textures/batch1.glb")
            with self.assertRaises(InvalidInput):
                self.preview(target="batch2", rid="second")
            self.client.submit_uv.assert_called_once()

    def test_only_previewed_payload_can_be_submitted_and_replayed_once(self):
        self.grant(limit=2)
        args = self.preview()
        for changes in (dict(confirmed=False), dict(request_id="req2"), dict(preview_token="old")):
            with self.assertRaises(InvalidInput):
                self.run_action("submit", **{**args, **changes})
        self.assertEqual(self.client.method_calls, [])
        result = self.run_action("submit", **args)
        self.assertEqual(result["event"]["task_ids"], ["uv-1"])
        self.assertIn(result["event"]["job_id"], self.store.get_project("demo")["jobs"])
        self.rev = result["revision"]
        with self.assertRaises(InvalidInput):
            self.preview()
        self.assertEqual(self.run_action("status")["grants"][0]["balances"]["uv.tripo_cn"]["remaining"], 1)
        self.run_action("revoke")
        with self.assertRaises(InvalidInput):
            self.preview(rid="req2")
        self.client.submit_uv.assert_called_once()

    def test_two_calls_competing_for_last_task(self):
        self.grant()
        first, second = self.preview(), self.preview(rid="req2")
        start = threading.Barrier(2)

        def spend(body):
            start.wait()
            try:
                self.run_action("submit", **body)
                return True
            except (InvalidInput, StaleRevision):
                return False

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            self.assertEqual(sum(pool.map(spend, (first, second))), 1)
        self.client.upload_file.assert_called_once()
        self.client.submit_uv.assert_called_once()

    def test_unknown_result_blocks_other_tasks_and_survives_restart(self):
        self.grant(limit=2)
        self.client.submit_uv.side_effect = TimeoutError("offline")
        with self.assertRaises(InvalidInput):
            self.submit()
        self.handler.store = ProjectStore(self.store.projects_root)
        with self.assertRaises(InvalidInput):
            self.preview(rid="second")
        self.run_action("revoke")
        self.assertIsNone(self.run_action("status")["plan"])
        with self.assertRaises(InvalidInput):
            self.run_action("grant", confirmed=True, allow_upload=True, plan_token="stale")
        self.run_action("record", request_id="req1", evidence="receipt", task_ids=["id-from-history"])
        self.assertTrue(self.grant())
        self.client.submit_uv.assert_called_once()

    def test_web_batch_counts_tasks_and_outputs_separately_and_requires_reconciliation(self):
        self.stage = "candidates"
        (self.root / "images/head_front.png").touch()
        key = "candidate.tripo_web_cn"
        self.grant(key, "head")
        with self.assertRaises(InvalidInput):
            self.preview(key, "head", tasks=2, outputs=4)
        result = self.submit(key, "head", tasks=1, outputs=4)
        self.assertEqual(result["event"]["outputs"], 4)
        self.assertEqual(result["grant"]["balances"][key]["remaining"], 0)
        self.run_action("record", request_id="req1", task_ids=["a","b","c","d"], evidence="web history")
        with self.assertRaises(InvalidInput):
            self.preview(key, "head", "second")
        self.assertEqual(self.client.method_calls, [])

    def test_web_rejection_then_authorized_api_only_for_same_group(self):
        web, api = "texture.tripo_web_cn", "texture.tripo_cn"
        self.grant(rules={web: {"limit": 1}, api: {"limit": 1}}, allow_switch=True)
        with self.assertRaises(InvalidInput):
            self.preview(web)
        (self.root / "textures/uv_hair_01.glb").write_bytes(b"UV")
        ref = self.root / "textures/refs/ref_hair_front.png"
        ref.parent.mkdir(exist_ok=True)
        ref.write_bytes(b"reference")
        self.submit(web)
        with self.assertRaises(InvalidInput):
            self.run_action("record", request_id="req1", no_order=True, evidence="unclear")
        out = self.run_action("record", request_id="req1", no_order=True, no_charge=True, evidence="web rejected")
        self.assertEqual(out["grant"]["balances"][web]["remaining"], 1)
        ref.write_bytes(b"changed")
        with self.assertRaises(InvalidInput):
            self.preview(api, rid="second")
        ref.write_bytes(b"reference")
        result = self.submit(api, rid="second")
        self.assertEqual(result["grant"]["balances"][api]["remaining"], 0)
        self.client.submit_texture.assert_called_once()
        self.assertEqual(self.client.upload_file.call_count, 2)

    def test_no_implicit_switch_or_unverified_budget(self):
        web, api = "uv.tripo_web_cn", "uv.tripo_cn"
        self.grant(rules={web: {"limit": 3, "cap": 30}, api: {"limit": 1}})
        quote = dict(cost=20, cost_source="checkout", upper_bound=True)
        for options in ({}, dict(cost=1), dict(quote, cost=31), dict(quote, upper_bound=False)):
            with self.assertRaises(InvalidInput):
                self.preview(web, **options)
        self.submit(web, **quote)
        self.run_action("record", request_id="req1", task_ids=["uv"], evidence="web history")
        with self.assertRaises(InvalidInput):
            self.preview(web, rid="second", **quote)
        with self.assertRaises(InvalidInput):
            self.preview(api, rid="second")

    def test_explicit_acceptance_closes_grant(self):
        (self.root / "work/character.blend").touch()
        self.grant()
        history.execute(self.store, "demo", dict(action="save", stage=self.stage, expected_revision=1))
        with self.assertRaises(InvalidInput):
            self.preview()
        self.assertEqual(self.run_action("status")["grants"][0]["reason"], "阶段已定稿")

    def test_other_stage_api_inputs(self):
        self.stage = "refs"
        self.grant("image.tripo_cn", "head_front")
        self.submit("image.tripo_cn", "head_front", prompt="front view")
        self.run_action("revoke")
        (self.root / "images/head_front.png").touch()
        self.stage = "candidates"
        self.grant("candidate.tripo_cn", "head")
        self.submit("candidate.tripo_cn", "head")
        self.run_action("revoke")
        model = self.root / "candidates/candidate_head_01.fbx"
        model.write_bytes(b"candidate")
        self.store.register_asset("demo", model.stem, model, expected_revision=self.rev)
        self.rev = self.store.select_candidates("demo", {"head": model.stem}, expected_revision=self.rev+1)["revision"]
        self.stage = "groups"
        self.grant("segment.tripo_cn", "head")
        self.submit("segment.tripo_cn", "head")
        self.run_action("revoke")
        (self.root / "work/rig_input_hairless.glb").touch()
        self.stage = "rig"
        self.grant("rig.tripo_cn", "rig")
        self.submit("rig.tripo_cn", "rig")
        for method in ("submit_text_to_image", "submit_multiview", "submit_segment", "submit_rig"):
            getattr(self.client, method).assert_called_once()

    def test_http_bundle_and_guarded_manual_submission(self):
        server = ReusableThreadingServer(("127.0.0.1", 0), StudioHandler, self.store, "/unused", self.cfg)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def post(route, body, **headers):
            conn = HTTPConnection("127.0.0.1", server.server_port)
            conn.request("POST", "/api/projects/demo/" + route, json.dumps(body),
                         {"Content-Type": "application/json", **headers})
            res = conn.getresponse()
            value = json.loads(res.read())
            conn.close()
            return res.status, value

        action = dict(action="grant", expected_revision=1, stage=self.stage, confirmed=True)
        self.assertEqual(post("approvals", action)[0], 400)
        self.grant()
        status, bundle = post("textures/agent-bundle", {})
        self.assertEqual(status, 200)
        self.assertIn(self.gid, bundle["agent_instruction"])
        self.assertIn("docs/stage-approval.md", bundle["agent_instruction"])
        status, blocked = post("textures/run-api", dict(group="hair", confirmed=True))
        self.assertEqual(status, 400)
        self.assertIn("预授权", blocked["error"])
        self.assertEqual(post("textures/run-api", dict(group="hair", confirmed=False))[0], 200)
        self.assertNotIn("textures/run-api", bundle["agent_instruction"])
        self.run_action("revoke")
        status, _ = post("textures/run-api", dict(group="hair", confirmed=True, grant_id=self.gid))
        self.assertEqual(status, 400)
        self.assertIn("textures/run-api", post("textures/agent-bundle", {})[1]["agent_instruction"])

    def test_old_plan_cannot_authorize_another_account_or_changed_input(self):
        plan = self.run_action("status")["plan"]
        grant = dict(confirmed=True, allow_upload=True, plan_token=plan["token"],
                     targets=["hair"], rules={"uv.tripo_cn": {"limit": 1}})
        self.cfg.resolve_provider_key.return_value = "different"
        with self.assertRaises(InvalidInput):
            self.run_action("grant", **grant)
        self.cfg.resolve_provider_key.return_value = "test-key"
        self.model.write_bytes(b"changed")
        with self.assertRaises(InvalidInput):
            self.run_action("grant", **grant)
        self.grant()
        self.model.unlink()
        self.assertEqual(self.run_action("status")["grants"][0]["id"], self.gid)
        self.run_action("revoke")

    def test_reject_extra_parameters_or_duplicate_in_flight(self):
        self.grant(limit=2)
        for option in (dict(model="custom"), dict(copy_id="x"), dict(tasks=2), dict(params={})):
            with self.assertRaises(InvalidInput):
                self.preview(**option)
        event = self.submit()["event"]
        with self.assertRaises(InvalidInput):
            self.preview(rid="next", repeat_reason="retry")
        self.store.update_job("demo", event["job_id"], "failed", expected_revision=self.rev)
        self.rev += 1
        with self.assertRaises(InvalidInput):
            self.preview(rid="next")
        self.preview(rid="next", repeat_reason="confirmed failure")
        self.client.submit_uv.assert_called_once()

    def test_restore_keeps_consumption_and_closes_grant(self):
        scene = self.root / "work/character.blend"
        scene.write_bytes(b"before")
        args = dict(stage=self.stage, expected_revision=self.rev)
        snap = history.execute(self.store, "demo", dict(args, action="save"))["saved"]
        scene.write_bytes(b"after")
        self.grant("uv.tripo_web_cn", limit=2)
        self.submit("uv.tripo_web_cn")
        self.run_action("record", request_id="req1", task_ids=["one"], evidence="confirmed")
        args["snapshot"] = snap["id"]
        token = history.execute(self.store, "demo", dict(args, action="compare"))["token"]
        self.rev = history.execute(self.store, "demo", dict(args, action="restore", token=token))["revision"]
        self.assertEqual(scene.read_bytes(), b"before")
        old = self.run_action("status")["grants"][0]
        self.assertEqual(old["reason"], "已恢复历史版本")
        self.assertEqual(len(old["events"]), 1)
        with self.assertRaises(InvalidInput):
            self.preview("uv.tripo_web_cn", rid="again")

    def test_synchronous_image_providers(self):
        self.stage = "refs"
        gemini, openai = Mock(), Mock()
        self.handler.image_client_factories = dict(gemini_factory=gemini, openai_factory=openai)
        gemini.return_value.generate_image.return_value = (b"gemini", "image/png", "")
        openai.return_value.generate.return_value = (b"openai", "request-1")
        for provider, slot in (("gemini", "head_front"), ("openai", "body_front")):
            route = "image." + provider
            self.grant(route, slot)
            result = self.submit(route, slot, prompt="front")
            event = result["event"]
            self.assertTrue(event["task_ids"][0])
            self.assertEqual(self.store.get_project("demo")["jobs"][event["job_id"]]["status"], "success")
            self.run_action("revoke")
