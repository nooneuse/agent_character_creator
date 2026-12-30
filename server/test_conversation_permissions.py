# SPDX-License-Identifier: Apache-2.0
"""All tests use isolated projects and fake clients."""
import concurrent.futures
import json
import subprocess
import sys
import threading
import unittest
from http.client import HTTPConnection
from unittest.mock import Mock, patch

from mcp.history_stdio import dispatch
from server import test_stage_approvals as fixtures
from server.services import ImageProviderError, InvalidInput, StaleRevision, approvals, jobs, materials_and_assembly, permissions
from server.web_server import ReusableThreadingServer, StudioHandler

WEB = "tripo_web_cn"
API = "tripo_cn"


class ConversationTests(unittest.TestCase):
    def setUp(self):
        self.f = fixtures.AllowanceTests()
        self.f.setUp()
        self.addCleanup(self.f.doCleanups)
        self.rev = 1
        self.root = self.f.root

    def call(self, action, stage="proportion", **args):
        response = approvals.execute(self.f.handler, "demo", dict(action=action, stage=stage,
                                     expected_revision=self.rev, **args))
        self.rev = response["revision"]
        return response

    def grant(self, provider=WEB, stage="proportion", rid="message1", **args):
        return self.call("authorize", stage, provider=provider, request_id=rid, confirmed=True,
                         allow_upload=True, evidence="用户同意本轮方案", **args)["permission"]

    def task(self, op="uv", target="hair", provider=WEB, stage="proportion", **args):
        return self.call("run", stage, provider=provider, target=target, operation=op, confirmed=True, **args)

    def edit(self, g, action, rid, **args):
        return self.call(action, g["stage"], grant_id=g["id"], confirmed=True, request_id=rid,
                         evidence="用户明确要求修改", **args)["permission"]

    def settle(self, g, rid, **args):
        return self.call("settle", g["stage"], grant_id=g["id"], request_id=rid,
                         evidence="offline receipt", **args)["permission"]

    def test_role_channel_without_number_reuses_known_work_across_checkpoints(self):
        g = self.grant(stage="project", preference="网页优先")
        self.assertEqual(g["total"], 0)
        with self.assertRaises(InvalidInput) as needed:
            self.task()
        self.assertEqual(needed.exception.fields["need"], "tasks")
        self.edit(g, "plan", "brief", work={"candidate.head": 1})
        (self.root / "images/head_front.png").touch()
        self.task("candidate", "head", stage="candidates", outputs=4, request_id="batch")
        self.settle(g, "batch", task_ids=["t1"])
        approvals.close_stage(self.root, "candidates", "阶段已定稿")
        self.assertIn("网页优先", approvals.agent_note(self.root, "proportion"))
        self.assertNotIn("网页优先", approvals.agent_note(self.root, "rig"))
        self.edit(g, "plan", "brief2", work={"uv.hair": 1})
        with self.assertRaises(InvalidInput):
            self.edit(g, "plan", "repeat", work={"uv.hair": 1})
        self.assertEqual(self.task()["remaining"], 0)
        self.assertFalse(self.f.client.mock_calls)

    def test_shared_budget_changed_file_and_repeat_preflight(self):
        self.grant(API, limit=3)
        preview = self.call("check", operation="uv", target="hair", provider=API)
        self.f.model.write_bytes(b"edited")
        with self.assertRaises(InvalidInput):
            self.task(provider=API, preview_token=preview["preview_token"])
        self.assertFalse(self.f.client.mock_calls)
        self.assertEqual(self.task(provider=API)["remaining"], 2)
        (self.root / "textures/uv_hair_01.glb").write_bytes(b"UV")
        ref = self.root / "textures/refs/ref_hair_front.png"
        ref.parent.mkdir(exist_ok=True)
        ref.write_bytes(b"edited guide")
        result = self.task("texture", provider=API)
        self.assertEqual(result["remaining"], 1)
        self.assertEqual(result["event"]["task_ids"], ["tex-1"])
        self.assertNotIn("test-key", json.dumps(self.call("list")))
        self.f.client.submit_texture.assert_called_once()
        self.f.client.submit_uv.assert_called_once()

    def test_add_reduce_stop_replay_and_late_receipt(self):
        g = self.grant(limit=1)
        self.assertEqual(self.grant(limit=1)["id"], g["id"])
        with self.assertRaises(InvalidInput):
            self.grant(limit=100)
        self.task(request_id="web")
        self.assertEqual(self.edit(g, "adjust", "a", delta=3)["remaining"], 3)
        self.assertEqual(self.edit(g, "adjust", "a", delta=3)["remaining"], 3)
        self.assertEqual(self.edit(g, "adjust", "b", delta=-2)["remaining"], 1)
        with self.assertRaises(InvalidInput):
            self.edit(g, "adjust", "c", delta=-2)
        self.edit(g, "stop", "stop")
        self.settle(g, "web", no_charge=True, no_order=True)
        with self.assertRaises(InvalidInput):
            self.task()
        with self.assertRaises(InvalidInput):
            self.edit(g, "adjust", "again", delta=3)

    def test_pending_blocks_only_same_work_even_after_revocation(self):
        (self.root / "parts/group_lower_body.glb").write_bytes(b"lower")
        g = self.grant(limit=2)
        self.grant(API, rid="msg2", limit=1)
        self.task(request_id="pending")
        self.task(target="lower_body")
        self.edit(g, "stop", "no")
        with self.assertRaises(InvalidInput):
            self.task(provider=API)
        with self.assertRaises(InvalidInput):
            self.settle(g, "pending", no_order=True)
        self.settle(g, "pending", no_order=True, no_charge=True)
        self.assertEqual(self.task(provider=API)["remaining"], 0)

    def test_stage_one_off_preserves_project_budget(self):
        g = self.grant(stage="project", limit=2)
        special = self.grant(rid="msg2", work={"uv.hair": 1})
        self.assertEqual(self.task(request_id="a")["grant_id"], special["id"])
        self.settle(special, "a", task_ids=["a1"])
        with self.assertRaises(InvalidInput):
            self.task()
        self.assertEqual(self.task(repeat_reason="input corrected")["grant_id"], g["id"])
        self.assertEqual(self.call("list")["permissions"][0]["remaining"], 1)

    def test_no_authority_from_untrusted_fields_or_changed_account(self):
        for params in [dict(confirmed=False), dict(allow_upload=False), dict(evidence=" "),
                       dict(limit=True), dict(operations=["rig"]), dict(unknown=True)]:
            body = dict(provider=WEB, confirmed=True, evidence="user", allow_upload=True, request_id="a", limit=2)
            body.update(params)
            with self.assertRaises(InvalidInput):
                self.call("authorize", **body)
        self.grant(API, limit=1, targets=["hair"])
        with self.assertRaises(InvalidInput):
            self.task(provider=API, options={"provider": WEB})
        self.f.cfg.resolve_provider_key.return_value = "other-key"
        with self.assertRaises(InvalidInput):
            self.task(provider=API)
        self.assertEqual(self.call("list")["permissions"][0]["remaining"], 1)
        self.rev = 5
        with self.assertRaises(StaleRevision):
            self.task(provider=API)
        self.assertFalse(self.f.client.mock_calls)

    def test_budget_and_accounting_are_independent_by_channel(self):
        self.grant(limit=2, cap=15)
        self.grant(API, rid="msg2", limit=2)
        with self.assertRaises(InvalidInput):
            self.task(cost=20, upper_bound=True, cost_source="web")
        self.assertEqual(self.task(cost=10, upper_bound=True, cost_source="web")["spent"], 10)
        self.assertEqual(self.call("list")["permissions"][1]["spent"], 0)

    def test_timeout_and_no_blind_retry(self):
        self.grant(API, limit=2)
        self.f.client.submit_uv.side_effect = TimeoutError("timeout")
        with self.assertRaises(InvalidInput):
            self.task(provider=API)
        with self.assertRaises(InvalidInput):
            self.task(provider=API, repeat_reason="retry")
        self.assertEqual(self.call("list")["permissions"][0]["remaining"], 1)
        self.f.client.submit_uv.assert_called_once()

    def test_preferences_survive_managed_handoff(self):
        self.grant(stage="project", limit=1)
        for p in (WEB, API):
            bundle = materials_and_assembly.texture_agent_bundle(self.f.store, "demo",
                       {"uv_provider": p}, self.f.cfg, managed=True)
            self.assertIn(p, bundle["agent_instruction"])

    def test_cli_and_mcp_same_ledger(self):
        args = ["--projects-root", str(self.f.store.projects_root), "approvals", "authorize",
                "--id", "demo", "--expected-revision", "1", "--data",
                json.dumps(dict(stage="project", provider=WEB, limit=2, allow_upload=True,
                                confirmed=True, request_id="msg42", evidence="user confirmed web twice"))]
        output = subprocess.check_output([sys.executable, "-B", "-m", "server.cli", *args])
        request = dict(method="tools/call", params=dict(name="approvals", arguments=dict(
            id="demo", action="list", expected_revision=1)))
        response = dispatch(self.f.store, request)["result"]
        self.assertEqual(json.loads(response["content"][0]["text"])["permissions"][0],
                         json.loads(output)["permission"])

    def test_stop_one_stage_of_project_preserves_all_other_work(self):
        g = self.grant(stage="project", limit=3)
        self.edit(g, "stop", "stop-textures", only_stage="proportion")
        self.assertTrue(permissions.managed(self.root, "proportion"))
        with self.assertRaises(InvalidInput):
            approvals.check_job(self.root, "uv", API, "", {})
        with self.assertRaises(InvalidInput):
            self.task()
        (self.root / "images/head_front.png").touch()
        self.assertEqual(self.task("candidate", "head", stage="candidates")["remaining"], 2)
        approvals.close_stage(self.root, None, "已恢复历史版本")
        self.assertIn("closed", self.call("list")["permissions"][0])

    def test_manual_order_and_shortfall_exception_share_meter(self):
        self.f.handler.headers = {"X-Studio-Approval": "direct"}
        def direct(rid, group="hair"):
            result = permissions.direct(self.f.handler, "demo", "proportion",
                       dict(stage="uv", group=group, provider=API, expected_revision=self.rev, request_id=rid))
            self.rev = result["revision"]
            return result
        self.assertEqual(direct("studio01")["remaining"], 0)
        self.assertTrue(self.call("list")["permissions"][0]["closed"])
        (self.root / "parts/group_lower_body.glb").write_bytes(b"lower")
        g = self.grant(API, limit=1, targets=["hair"])
        with self.assertRaises(InvalidInput) as missing:
            direct("studio02", "lower_body")
        self.assertEqual(missing.exception.fields["need"], "channel")
        self.f.handler.headers["X-Studio-Approval"] = "once"
        self.assertEqual(direct("studio02", "lower_body")["remaining"], 0)
        self.assertEqual(self.call("list")["permissions"][1]["id"], g["id"])
        self.assertEqual(self.call("list")["permissions"][1]["remaining"], 1)
        self.assertEqual(self.f.client.submit_uv.call_count, 2)

    def test_legacy_cannot_take_or_cancel_new_allowance(self):
        old = self.f.grant("uv.tripo_web_cn")
        grant = self.grant(API, limit=1)
        self.f.submit("uv.tripo_web_cn")
        with self.assertRaises(InvalidInput):
            self.task(provider=API)
        self.call("revoke", grant_id=old["id"])
        self.assertNotIn("closed", self.call("list")["permissions"][0])
        self.call("record", grant_id=old["id"], request_id="req1", no_order=True, no_charge=True, evidence="checked")
        self.assertEqual(self.task(provider=API)["grant_id"], grant["id"])

    def test_project_api_covers_new_inputs_and_all_supported_stages(self):
        self.grant(API, stage="project", limit=5)
        self.task("image", "head_front", API, "refs", options={"prompt": "portrait"})
        (self.root / "images/head_front.png").touch()
        self.task("candidate", "head", API, "candidates", options={"model_seed": 1})
        model = self.root / "candidates/candidate_head_01.fbx"
        model.write_bytes(b"head")
        self.f.store.register_asset("demo", model.stem, model, expected_revision=self.rev)
        self.rev = self.f.store.select_candidates("demo", {"head": model.stem}, expected_revision=self.rev+1)["revision"]
        self.task("segment", "head", API, "groups", options={"segmentation_granularity": "detailed"})
        self.task(provider=API)
        (self.root / "work/rig_input_hairless.glb").write_bytes(b"rig")
        self.assertEqual(self.task("rig", "rig", API, "rig")["remaining"], 0)
        self.assertEqual(len(self.call("list")["permissions"][0]["events"]), 5)

    def test_two_stages_cannot_both_take_last_project_task(self):
        self.grant(stage="project", limit=1)
        (self.root / "images/head_front.png").touch()
        start = threading.Barrier(2)

        def use_last(task):
            start.wait()
            try:
                self.task(**task)
                return True
            except InvalidInput:
                return False

        with concurrent.futures.ThreadPoolExecutor(2) as pool:
            results = list(pool.map(use_last, [{}, dict(op="candidate", target="head", stage="candidates")]))
        self.assertEqual(sum(results), 1)
        after = self.call("list")["permissions"][0]
        self.assertEqual(len(after["events"]), 1)
        self.assertEqual(after["remaining"], 0)

    def test_budget_preview_prevents_changed_cost_and_account_fallback(self):
        self.grant(limit=2, cap=10)
        quote = dict(cost=6, upper_bound=True, cost_source="web")
        check = self.call("check", operation="uv", target="hair", provider=WEB, **quote)
        with self.assertRaises(InvalidInput):
            self.task(**dict(quote, cost=7), preview_token=check["preview_token"])
        self.assertEqual(self.task(**quote, preview_token=check["preview_token"])["spent"], 6)

    def test_web_no_order_releases_legacy_channel_lock(self):
        self.f.grant(rules={"uv.tripo_web_cn": {"limit": 1}, "uv.tripo_cn": {"limit": 1}})
        self.f.submit("uv.tripo_web_cn")
        refunded = self.f.run_action("record", request_id="req1", no_order=True, no_charge=True, evidence="checked")
        self.assertFalse(refunded["grant"]["balances"]["uv.tripo_cn"]["locked"])

    def test_http_normal_candidate_route_consumes_custom_parameters(self):
        (self.root / "images/head_front.png").touch()
        self.grant(API, "project", limit=1)
        server = ReusableThreadingServer(("127.0.0.1", 0), StudioHandler, self.f.store, "/unused", self.f.cfg)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.shutdown)

        def post(route, **data):
            conn = HTTPConnection("127.0.0.1", server.server_port)
            conn.request("POST", "/api/projects/demo/" + route, json.dumps(data), {"Content-Type": "application/json"})
            response = conn.getresponse()
            result = (response.status, json.loads(response.read()))
            conn.close()
            return result

        with patch("server.web_server.TripoV3Client", return_value=self.f.client):
            self.assertEqual(post("approvals", action="authorize", stage="project", expected_revision=1)[0], 400)
            data = dict(role="head", provider=API, model_seed=0, face_limit=18000, expected_revision=1)
            self.assertNotIn("direct_blocked", post("candidates/generate", **data)[1])
            status, result = post("candidates/generate", confirmed=True, **data)
            self.assertEqual(status, 200, result)
            self.assertEqual(result["remaining"], 0)
            self.assertEqual(self.f.client.submit_multiview.call_args.kwargs["face_limit"], 18000)
            self.assertEqual(post("candidates/generate", confirmed=True, **data)[0], 409)
            self.f.client.submit_multiview.assert_called_once()

    def test_legacy_timeout_does_not_take_another_groups_job_at_same_revision(self):
        f = self.f
        (f.root / "parts/group_lower_body.glb").write_bytes(b"lower")
        f.grant(limit=2, targets=["hair", "lower_body"])
        f.client.submit_uv.side_effect = TimeoutError("offline")
        with self.assertRaises(InvalidInput):
            f.submit()
        f.client.submit_uv.side_effect = None
        second = f.submit(target="lower_body", rid="second")["event"]
        self.assertEqual(second["revision"], 1)
        with self.assertRaises(InvalidInput):
            f.run_action("record", request_id="req1", task_ids=second["task_ids"], evidence="wrong order")
        g = f.run_action("record", request_id="req1", no_order=True, no_charge=True, evidence="checked")["grant"]
        self.assertEqual(g["balances"]["uv.tripo_cn"]["remaining"], 1)
        self.assertNotIn("job_id", g["events"][0])
        self.assertEqual(g["events"][1], second)

    def test_direct_job_blocks_only_matching_work_before_reservation_even_on_another_channel(self):
        f = self.f
        job = jobs.run_texture_api(f.handler.provider_jobs, "demo", dict(
            stage="uv", group="hair", provider=API, confirmed=True, expected_revision=self.rev))
        self.rev = job["revision"]
        (f.root / "parts/group_lower_body.glb").write_bytes(b"lower")
        self.grant(API, limit=2)
        self.grant(WEB, rid="web", limit=2)
        for channel in (API, WEB):
            with self.assertRaisesRegex(InvalidInput, "同步"):
                self.task(provider=channel, repeat_reason="not finished")
        self.assertEqual(f.client.submit_uv.call_count, 1)
        self.assertTrue(all(not g["events"] for g in self.call("list")["permissions"]))
        self.task(target="lower_body")
        f.store.update_job("demo", job["job"]["job_id"], "failed", expected_revision=self.rev)
        self.rev += 1
        with self.assertRaises(InvalidInput) as needed:
            self.task()
        self.assertEqual(needed.exception.fields["need"], "repeat")
        self.assertEqual(self.task(repeat_reason="after sync")["remaining"], 0)

    def test_openai_timeout_needs_verified_receipt_and_new_decision(self):
        grant = self.grant("openai", "refs", limit=2)
        client = Mock()
        client.return_value.generate.side_effect = TimeoutError("offline")
        self.f.handler.image_client_factories = {"openai_factory": client}
        args = dict(op="image", target="head_front", provider="openai", stage="refs", options={"prompt": "test"})
        with self.assertRaises(ImageProviderError) as error:
            self.task(**args, request_id="first")
        info = error.exception.fields
        self.rev = info["revision"]
        with self.assertRaises(InvalidInput):
            self.task(**args, repeat_reason="not settled")
        with self.assertRaises(InvalidInput):
            self.settle(grant, "first", task_ids=["wrong"])
        self.assertEqual(self.settle(grant, "first", task_ids=[info["client_request_id"]])["remaining"], 1)
        self.assertEqual(jobs.sync_job(self.f.handler.provider_jobs, "demo", info)["status"], "unknown")
        with self.assertRaises(InvalidInput) as needed:
            self.task(**args)
        self.assertEqual(needed.exception.fields["need"], "repeat")
        client.return_value.generate.side_effect = None
        client.return_value.generate.return_value = (b"image", "second")
        self.assertEqual(self.task(**args, repeat_reason="receipt checked")["remaining"], 0)
        self.assertEqual(client.return_value.generate.call_count, 2)

    def test_account_change_auto_selects_current_key_but_never_substitutes_explicit_id(self):
        old = self.grant(API, work={"uv.hair": 1})
        self.f.cfg.resolve_provider_key.return_value = "new-account"
        new = self.grant(API, rid="reapprove", stage="project", limit=2)
        with self.assertRaisesRegex(InvalidInput, "账号"):
            self.task(provider=API, grant_id=old["id"])
        self.assertEqual(self.call("check", provider=API, operation="uv", target="hair")["grant_id"], new["id"])
        self.f.handler.headers = {"X-Studio-Approval": "direct"}
        result = permissions.direct(self.f.handler, "demo", "proportion", dict(stage="uv", group="hair",
                                    provider=API, request_id="manual", expected_revision=self.rev))
        self.assertEqual(result["grant_id"], new["id"])
        self.rev = result["revision"]
        self.assertEqual(self.call("list")["permissions"][0]["remaining"], 1)

    def test_partial_web_receipts_only_return_proven_unused_tasks(self):
        (self.root / "images/head_front.png").touch()
        g = self.grant(WEB, "project", work={"candidate.head": 4}, cap=50)
        args = dict(op="candidate", target="head", stage="candidates", upper_bound=True, cost_source="quote")
        self.task(**args, cost=40, tasks=4, outputs=4, request_id="batch")
        ids = ["a", "b"]
        partial = self.settle(g, "batch", task_ids=ids, no_order_tasks=1, no_charge=True)
        self.assertEqual(partial["events"][0]["status"], "pending")
        self.assertEqual(partial["remaining"], 1)
        with self.assertRaisesRegex(InvalidInput, "待核账"):
            self.task(**args, cost=1, repeat_reason="not settled")
        for invalid in (dict(no_order=True, no_charge=True), dict(task_ids=ids, no_order_tasks=2),
                        dict(task_ids=ids, no_order_tasks=3, no_charge=True), dict(task_ids=["a", "c"]),
                        dict(task_ids=ids, no_order_tasks=0), dict(task_ids=ids, no_order_tasks=True, no_charge=True)):
            with self.assertRaises(InvalidInput):
                self.settle(g, "batch", **invalid)
        final = self.settle(g, "batch", task_ids=ids, no_order_tasks=2, no_charge=True)
        self.assertEqual(final["events"][0]["status"], "submitted")
        self.assertEqual(final["available_work"]["candidate.head"], 2)
        self.assertEqual(final["spent"], 40)
        with self.assertRaises(InvalidInput):
            self.settle(g, "batch", task_ids=ids, no_order_tasks=2, no_charge=True)
        self.task(**args, cost=10, tasks=2, request_id="next", repeat_reason="remaining work")
        with self.assertRaises(InvalidInput):
            self.settle(g, "next", task_ids=["a", "x"])
        self.assertEqual(self.settle(g, "next", task_ids=["x", "y"])["remaining"], 0)

    def test_legacy_batch_keeps_unresolved_tasks_reserved_after_stop(self):
        f = self.f
        f.stage = "candidates"
        (f.root / "images/head_front.png").touch()
        route = "candidate.tripo_web_cn"
        f.grant(route, "head", limit=4)
        f.submit(route, "head", tasks=4)
        f.run_action("revoke")
        first = f.run_action("record", request_id="req1", evidence="history", task_ids=["order"])["grant"]
        self.assertEqual(first["balances"][route]["remaining"], 0)
        self.assertEqual(first["events"][0]["status"], "pending")
        last = f.run_action("record", request_id="req1", evidence="bill", task_ids=["order", "other"],
                            no_order_tasks=2, no_charge=True)["grant"]
        self.assertEqual(last["balances"][route]["remaining"], 2)
        self.assertEqual(last["events"][0]["status"], "submitted")

    def test_openai_no_order_allows_fresh_attempt_without_false_repeat(self):
        grant = self.grant("openai", "refs", limit=1)
        client = Mock()
        self.f.handler.image_client_factories = {"openai_factory": client}
        client.return_value.generate.side_effect = TimeoutError("offline")
        args = dict(operation="image", target="head_front", provider="openai", stage="refs", options={"prompt": "test"})
        with self.assertRaises(ImageProviderError) as error:
            self.call("run", **args, confirmed=True, request_id="lost")
        self.rev = error.exception.fields["revision"]
        refunded = self.settle(grant, "lost", no_order=True, no_charge=True)
        self.assertEqual(self.call("check", **args)["remaining"], 1)
        # A pre-upgrade refund has a receipt but no job ID.
        del refunded["events"][0]["job_id"]
        permissions.check_prior([refunded], dict(action="check"), "image", "head_front", "new",
                                self.f.store.get_project("demo"))
        client.return_value.generate.assert_called_once()

    def test_partial_web_receipt_can_keep_all_unverified_orders_and_refund_only_later(self):
        (self.root / "images/head_front.png").touch()
        g = self.grant(WEB, "project", limit=4, cap=100)
        self.task("candidate", "head", stage="candidates", tasks=4, request_id="batch",
                  cost=70, cost_source="quote", upper_bound=True)
        partial = self.settle(g, "batch", task_ids=[], no_order_tasks=1, no_charge=True)
        self.assertEqual(partial["remaining"], 1)
        self.assertEqual(partial["spent"], 70)
        self.assertEqual(partial["events"][0]["pending_tasks"], 3)
        final = self.settle(g, "batch", no_order=True, no_charge=True)
        self.assertEqual(final["remaining"], 4)
        self.assertEqual(final["spent"], 0)
        self.assertEqual(final["events"][0]["status"], "no_order")
