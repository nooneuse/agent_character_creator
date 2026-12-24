# SPDX-License-Identifier: Apache-2.0
"""Offline contracts for provider billing, task recovery and the public CLI."""

import hashlib
import io
import json
import runpy
import shlex
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, call, patch
from urllib.error import HTTPError

from server.project_store import ProjectStore, RevisionConflictError
from server.services import ImageProviderError, InvalidInput, candidates, jobs, parts, references
from server.web_server import StudioHandler


class ProviderJobTests(unittest.TestCase):
    def setUp(self):
        network = patch("socket.socket.connect", side_effect=AssertionError("Unexpected network access"))
        network.start()
        self.addCleanup(network.stop)
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ProjectStore(self.root)
        self.store.create_project("demo", default_provider="tripo_cn")
        self.dir = self.store.project_dir("demo")
        self.settings = Mock()
        self.settings.inspect_providers.return_value = {
            p: {"configured": True, "capabilities": ["3d"], "env_var": "TEST_KEY"}
            for p in ("tripo_cn", "tripo_global", "tokenhub", "openai", "gemini", "manual_web")
        }
        self.settings.resolve_provider_key.return_value = "test-key"
        self.settings.resolve_provider_base_url.return_value = "https://provider.test"
        self.tripo = Mock()
        self.client = self.tripo.return_value
        self.tokenhub = Mock()
        self.jobs = jobs.ProviderJobs(self.store, self.settings, tripo=self.tripo, tokenhub=self.tokenhub)
        self.lock = threading.Lock()

    def project(self):
        return self.store.get_project("demo")

    def file(self, rel, content=b"data"):
        path = self.dir / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(content)
        return path

    def prepare_stage_inputs(self):
        for side in ("front", "left", "back", "right"):
            self.file(f"images/head_{side}.png")
        candidate = self.file("candidates/candidate_head_01.fbx")
        self.store.register_asset(
            "demo", candidate.stem, candidate, {"provider": "tripo_cn", "provider_task_id": "chosen",
                                     "download_sha256": hashlib.sha256(candidate.read_bytes()).hexdigest()},
            expected_revision=1,
        )
        self.store.select_candidates("demo", {"head": candidate.stem}, expected_revision=2)
        self.file("parts/group_hair.glb")
        self.file("work/rig_input_hairless.glb")

    def test_previews_do_not_construct_clients_upload_or_submit(self):
        self.prepare_stage_inputs()
        for operation, fields, expected in (
            (jobs.submit_job, {}, {"stage": "candidates", "input_revision": 3, "model": "v3.1-20260211"}),
            (candidates.generate_candidate, {}, {"estimated_tasks": 1, "target_slot": "candidate_head_02"}),
            (parts.segment_parts, {}, {"estimated_tasks": 1, "resolved_input_mode": "task_id"}),
            (jobs.run_texture_api, {"group": "hair"}, {"estimated_tasks": 1, "resolved_input": "parts/group_hair.glb"}),
            (jobs.run_rig_api, {}, {"model": "v3.0-20260909", "resolved_input": "work/rig_input_hairless.glb"}),
        ):
            for confirmation in (False, "false", 1):
                with self.subTest(operation=operation.__name__, confirmation=confirmation):
                    preview = operation(self.jobs, "demo", {**fields, "confirmed": confirmation})
                    self.assertIs(preview["confirmed"], False)
                    self.assertIs(preview["dry_run"], True)
                    self.assertEqual(preview["provider"], "tripo_cn")
                    self.assertEqual({key: preview[key] for key in expected}, expected)
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.tripo.mock_calls + self.tokenhub.mock_calls, [])

    def test_generic_submission_model_priority_and_id_precedence(self):
        self.client.submit_multiview.return_value = {"task_id": "outer", "data": {"task_id": "accepted"}}
        params = {"model": "nested", "inputs": ["front"]}
        result = jobs.submit_job(self.jobs, "demo", {
            "provider": "tripo_global", "model": "top", "params": params, "confirmed": True,
        })
        self.tripo.assert_called_once_with(region="global", api_key="test-key", base_url="https://provider.test")
        self.client.submit_multiview.assert_called_once_with(model="top", inputs=["front"])
        job = self.project()["jobs"][result["job"]["job_id"]]
        self.assertEqual((result["revision"], job["input_revision"], job["provider_task_id"]), (2, 1, "accepted"))
        self.assertEqual(job["params"], params)

        self.tokenhub.return_value.submit_generation.return_value = {"id": "primary", "data": {"task_id": "nested"}}
        result = jobs.submit_job(self.jobs, "demo", {"provider": "tokenhub", "confirmed": True})
        self.tokenhub.return_value.submit_generation.assert_called_once_with(model="tripo3d-v3.1-fast")
        self.assertEqual(result["job"]["provider_task_id"], "primary")

    def test_stage_submissions_upload_order_params_and_ledger(self):
        self.prepare_stage_inputs()
        self.client.upload_file.side_effect = lambda p: p.name
        for method in ("submit_multiview", "submit_segment", "submit_uv", "submit_texture", "submit_rig"):
            getattr(self.client, method).return_value = {"data": {"task_id": method}}

        cand = candidates.generate_candidate(self.jobs, "demo", {"confirmed": True, "model_seed": 0})
        sides = ("front", "left", "back", "right")
        self.assertEqual(self.client.method_calls, [
            *[call.upload_file(self.dir / f"images/head_{s}.png") for s in sides],
            call.submit_multiview(inputs=[{s: f"head_{s}.png"} for s in sides], model="P2-20260801",
                                  quad=True, face_limit=25000, texture=True, pbr=True, extra={"model_seed": 0}),
        ])
        self.assertEqual(cand["job"]["params"]["target_slot"], "candidate_head_02")
        preview = parts.segment_parts(self.jobs, "demo", {})
        seg = parts.segment_parts(self.jobs, "demo", {
            "confirmed": True, "expected_input": preview["input_check"], "expected_revision": preview["revision"],
        })
        self.client.submit_segment.assert_called_once_with(
            input="chosen", model="v2.0-20260430", segmentation_granularity="balanced", split_by_connectivity=True,
        )
        self.assertEqual(seg["job"]["params"]["input_mode"], "task_id")

        uv = jobs.run_texture_api(self.jobs, "demo", {"group": "hair", "confirmed": True})
        self.client.submit_uv.assert_called_once_with(input="group_hair.glb", bake=True)
        self.store.register_asset(
            "demo", "uv_hair_01", self.file("textures/uv_hair_01.glb"),
            {"provider": "tripo_cn", "provider_task_id": "submit_uv"}, expected_revision=uv["revision"],
        )
        for side in ("front", "back"):
            self.file(f"textures/refs/ref_hair_{side}.png")
        tex = jobs.run_texture_api(self.jobs, "demo", {"group": "hair", "stage": "texture", "confirmed": True})
        self.client.submit_texture.assert_called_once_with(
            input="submit_uv", model="v3.5-20260815", texture_prompt={"images": [
                {"front": "ref_hair_front.png"}, {"back": "ref_hair_back.png"},
            ]}, texture_quality="detailed", pbr=True, texture_alignment="original_image",
        )
        rig = jobs.run_rig_api(self.jobs, "demo", {"confirmed": True, "expected_revision": tex["revision"]})
        self.client.submit_rig.assert_called_once_with(
            input="rig_input_hairless.glb", model="v3.0-20260909", rig_type="biped", spec="vrm", out_format="fbx",
        )
        self.assertEqual([job["job"]["provider_task_id"] for job in (cand, seg, uv, tex, rig)],
                         ["submit_multiview", "submit_segment", "submit_uv", "submit_texture", "submit_rig"])
        self.assertEqual(self.project()["revision"], 9)

    def test_accepted_request_is_not_resubmitted_after_ledger_conflict(self):
        self.prepare_stage_inputs()
        for operation, body, method, error in (
            (jobs.submit_job, {}, "submit_multiview", InvalidInput),
            (candidates.generate_candidate, {}, "submit_multiview", InvalidInput),
            (parts.segment_parts, {"expected_input": parts.segment_parts(self.jobs, "demo", {})["input_check"]},
             "submit_segment", InvalidInput),
            (jobs.run_texture_api, {"group": "hair"}, "submit_uv", InvalidInput),
            (jobs.run_rig_api, {}, "submit_rig", RevisionConflictError),
        ):
            with self.subTest(operation=operation.__name__):
                submit = getattr(self.client, method)
                submit.reset_mock()
                submit.return_value = {"task_id": "accepted"}
                with patch.object(self.store, "record_job_submitted", side_effect=RevisionConflictError("stale")) as record:
                    with self.assertRaisesRegex(error, "stale"):
                        operation(self.jobs, "demo", {**body, "confirmed": True, "expected_revision": 3})
                    submit.assert_called_once()
                    record.assert_called_once()
        self.assertEqual(self.project()["jobs"], {})

    def test_sync_historical_jobs_download_by_stage_without_submitting(self):
        self.file("candidates/candidate_head_04.glb")
        stages = {
            "generation": ("pbr_model", "candidates/candidate_head_05.fbx"),
            "segment": ("segmented_model", "parts/parts_head_segmented.glb"),
            "uv": ("model", "textures/uv_head_01.glb"),
            "texture": ("base_model", "textures/texture_head_01.glb"),
            "rig": ("rig_model", "work/rig_tripo_vrm.fbx"),
        }
        # Reopen a historical manifest with only ledger IDs and no params/target_slot.
        project = self.project()
        for stage in stages:
            project["jobs"][stage] = {
                "job_id": stage, "provider": "tripo_cn", "provider_task_id": f"old-{stage}",
                "model": "old-model", "stage": stage, "status": "submitted", "output": {},
            }
        self.store.manifest_path("demo").write_text(json.dumps(project))
        self.tripo.download_file.side_effect = lambda url, path: path.write_bytes(b"Kaydara FBX Binary")
        for idx, (stage, (key, rel)) in enumerate(stages.items(), start=1):
            with self.subTest(stage=stage):
                url = f"https://cdn.test/{stage}"
                self.client.query_task.return_value = {"data": {"status": "success", "output": {key: {"url": url}}}}
                _, result = jobs.sync_job(self.jobs, "demo", {"job_id": stage})
                slot = Path(rel).stem
                self.assertEqual(result["downloaded_slots"], {slot: rel})
                self.assertEqual(result["progress"], 100)
                self.assertEqual(result["revision"], 1 + 3 * idx)
                asset = self.project()["assets"][slot]
                self.assertEqual(asset["source_meta"]["provider_task_id"], f"old-{stage}")
                if stage == "generation":
                    self.assertEqual(asset["source_meta"]["download_sha256"], asset["sha256"])
                self.assertTrue((self.dir / rel).is_file())
                self.assertEqual(self.client.method_calls[-1], call.query_task(f"old-{stage}"))
        self.assertEqual(len(self.client.method_calls), len(stages))
        self.assertEqual(self.tripo.download_file.call_count, len(stages))

    def test_tripo_image_repeated_sync_preserves_download_and_revision_baseline(self):
        body = {"mode": "text_to_image", "prompt": "portrait", "provider": "tripo_cn"}
        self.assertTrue(references.generate_image(self.jobs, "demo", body, self.lock)["dry_run"])
        self.tripo.assert_not_called()
        self.client.submit_text_to_image.return_value = {"data": {"task_id": "img-1"}}
        submitted = references.generate_image(self.jobs, "demo", {**body, "confirmed": True}, self.lock)
        self.assertEqual(submitted["revision"], 2)
        job_id = submitted["job"]["job_id"]
        self.client.query_task.return_value = {"data": {"status": "success", "output": {"image_url": "https://cdn.test/i"}}}
        self.tripo.download_file.side_effect = lambda url, path: path.write_bytes(b"\x89PNG")
        for rev in (5, 8):
            _, result = jobs.sync_job(self.jobs, "demo", {"job_id": job_id})
            self.assertEqual(result["revision"], rev)
            self.assertEqual(result["downloaded_slots"], {"head_front": "images/head_front.png"})
        self.assertEqual(self.client.query_task.call_args_list, [call("img-1"), call("img-1")])
        self.assertEqual(self.tripo.download_file.call_count, 2)
        _, latest = jobs.sync_job(self.jobs, "demo", {"job_id": job_id, "auto_download": False})
        self.assertEqual((latest["revision"], latest["downloaded_slots"]), (9, {}))
        self.assertEqual(self.tripo.download_file.call_count, 2)
        self.client.submit_text_to_image.assert_called_once_with(
            prompt="portrait", model="seedream_v5", negative_prompt=None, aspect_ratio="3:4",
        )

    def test_model_suffix_prefers_header_then_url_then_quad(self):
        for header, url, quad, expected in (
            (b"glTF", "mesh.fbx", True, ".glb"), (b"Kaydara FBX Binary", "mesh.glb", False, ".fbx"),
            (b"other", "mesh.GLTF?sig=1", True, ".gltf"), (b"other", "mesh.OBJ", True, ".obj"),
            (b"other", "mesh.bin", True, ".fbx"), (b"other", "mesh", False, ".glb"),
        ):
            with self.subTest(header=header, url=url, quad=quad):
                path = self.file("work/output.bin", header)
                self.assertEqual(jobs.detect_model_suffix(path, f"https://cdn.test/{url}", {"quad": quad}), expected)

    def test_side_view_checks_are_scoped_to_requested_reference_images(self):
        self.file("images/concept_three_view.png")
        for target, mode in (("head_left", "image_to_image"), ("body_right", "image_to_image"),
                             ("head", "image_to_multiview"), ("body", "image_to_multiview"),
                             ("head_front", "image_to_image"), ("body_back", "image_to_image")):
            with self.subTest(target=target):
                bundle = references.generate_image(self.jobs, "demo", {
                    "provider": "manual_web", "mode": mode, "confirmed": True, "target_slot": target,
                    "source_slots": ["concept_three_view"], "prompt": "keep pose",
                }, self.lock)
                instructions, prompt = bundle["agent_instruction"].split("## 提示词")
                self.assertEqual("下颌" in instructions, target in ("head_left", "head"))
                self.assertEqual("A-Pose" in instructions, target in ("body_right", "body"))
                self.assertIn("keep pose", prompt)
        self.assertEqual(self.project()["revision"], 1)

    def test_manual_bundle_and_gemini_record_after_image(self):
        source = self.file("images/head_front.png")
        body = {"mode": "image_to_image", "prompt": "side view", "source_slots": ["head_front"], "target_slot": "head_left"}
        manual = references.generate_image(self.jobs, "demo", {
            **body, "provider": "manual_web", "confirmed": True,
        }, self.lock)
        self.assertTrue(manual["agent_workflow"])
        self.assertIn("--slot head_left", manual["agent_instruction"])
        self.assertEqual(self.project()["revision"], 1)

        def generate(**kwargs):
            self.assertEqual(self.project()["jobs"], {})
            self.assertEqual(kwargs["reference_paths"], [source])
            return b"\xff\xd8\xff", "image/jpeg", "done"

        factory = Mock()
        factory.return_value.generate_image.side_effect = generate
        body["provider"] = "gemini"
        self.assertEqual(references.generate_image(self.jobs, "demo", body, self.lock, gemini_factory=factory)["estimated_tasks"], 1)
        factory.assert_not_called()
        _, result = references.generate_image(self.jobs, "demo", {**body, "confirmed": True}, self.lock, gemini_factory=factory)
        self.assertEqual(result["job"]["output"], {"text": "done", "_downloaded_slots": {"head_left": "images/head_left.jpg"}})
        self.assertEqual(result["revision"], 4)
        factory.return_value.generate_image.assert_called_once()
        self.tripo.assert_not_called()

    def test_openai_reserves_request_under_shared_lock_and_sync_is_read_only(self):
        for failure in (TimeoutError(), HTTPError("https://provider.test", 503, "unavailable", {"x-request-id": "remote-id"}, None)):
            with self.subTest(failure=failure):
                factory = Mock()
                client = factory.return_value
                revision = self.project()["revision"]
                body = {"provider": "openai", "mode": "text_to_image", "prompt": "portrait", "expected_revision": revision}
                preview = references.generate_image(self.jobs, "demo", body, self.lock, openai_factory=factory)
                self.assertEqual(preview["endpoint"], "/v1/images/generations")
                factory.assert_not_called()
                original = self.store.record_job_submitted

                def reserve(*args, **kwargs):
                    self.assertTrue(self.lock.locked())
                    return original(*args, **kwargs)

                def generate(request):
                    self.assertTrue(self.lock.locked())
                    self.assertEqual(request, client.build_request.return_value)
                    request_id = client.build_request.call_args.args[-1]
                    self.assertTrue(any(j["params"]["client_request_id"] == request_id and j["status"] == "submitted"
                                        for j in self.project()["jobs"].values()))
                    raise failure

                client.generate.side_effect = generate
                with patch.object(self.store, "record_job_submitted", side_effect=reserve) as record:
                    with self.assertRaises(ImageProviderError) as error:
                        references.generate_image(self.jobs, "demo", {**body, "confirmed": True}, self.lock, openai_factory=factory)
                    record.assert_called_once()
                fields = error.exception.fields
                state = self.project()
                job = state["jobs"][fields["job_id"]]
                self.assertEqual(job["params"]["client_request_id"], fields["client_request_id"])
                self.assertEqual(job["provider_task_id"], "remote-id" if isinstance(failure, HTTPError) else "")
                self.assertEqual((job["status"], fields["revision"]), ("unknown", revision + 2))
                self.assertEqual(jobs.sync_job(self.jobs, "demo", {"job_id": job["job_id"]}),
                                 {"status": "unknown", "job": job, "downloaded_slots": {}, "revision": revision + 2})
                self.assertEqual(state, self.project())
                client.generate.assert_called_once()
                self.tripo.assert_not_called()

    def test_openai_http_error_fields_and_conflict_before_remote_call(self):
        handler = object.__new__(StudioHandler)
        handler.server = SimpleNamespace(store=self.store, settings_store=self.settings, openai_image_submit_lock=self.lock)
        body = {"provider": "openai", "mode": "text_to_image", "prompt": "portrait", "confirmed": True,
                "expected_revision": 1}
        handler._read_json_body = Mock(return_value=body)
        handler._send_json = Mock()
        with patch("server.web_server.OpenAIImageClient") as factory:
            client = factory.return_value
            with patch.object(self.store, "record_job_submitted", side_effect=RevisionConflictError("changed")):
                handler._handle_generate_image("demo")
                handler._send_json.assert_called_once_with(409, {"error": "changed", "current_revision": 1})
                client.generate.assert_not_called()

            client.generate.side_effect = TimeoutError()
            handler._handle_generate_image("demo")
            code, fields = handler._send_json.call_args.args
            self.assertEqual(code, 502)
            self.assertEqual(set(fields), {"error", "client_request_id", "job_id", "revision"})
            self.assertEqual(self.project()["jobs"][fields["job_id"]]["params"]["client_request_id"], fields["client_request_id"])
            self.assertEqual(fields["revision"], 3)
            client.generate.assert_called_once()

    def test_sync_conflict_preserves_newer_project_and_does_not_download(self):
        job = self.store.record_job_submitted("demo", "candidates", "tripo_cn", "old", "accepted", 1, {},
                                              expected_revision=1)

        def query(task_id):
            self.store.set_default_provider("demo", "tokenhub", expected_revision=2)
            return {"data": {"status": "success", "output": {"model": "https://cdn.test/m.glb"}}}

        self.client.query_task.side_effect = query
        with self.assertRaises(RevisionConflictError):
            jobs.sync_job(self.jobs, "demo", {"job_id": job["job_id"]})
        self.client.query_task.assert_called_once_with("accepted")
        self.tripo.download_file.assert_not_called()
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.project()["jobs"][job["job_id"]]["status"], "submitted")

    def cli(self, *args):
        output = io.StringIO()
        argv = ["server.cli", "--projects-root", str(self.root), *args]
        with patch.object(sys, "argv", argv), redirect_stdout(output), \
             patch("server.providers.tripo_v3.TripoV3Client", self.tripo), \
             patch("server.providers.tokenhub.TokenHubClient", self.tokenhub):
            try:
                runpy.run_module("server.cli", run_name="__main__")
            except SystemExit as exc:
                code = exc.code
            else:
                code = 0
        return code, json.loads(output.getvalue()) if output.getvalue() else None

    def test_candidate_agent_api_matches_dry_run_without_upload_or_submit(self):
        self.prepare_stage_inputs()
        for provider in ("tripo_cn", "tripo_global", "tokenhub"):
            payload = dict(expected_revision=3, provider=provider, role="head", face_limit=18000,
                           texture=False, pbr=False, quad=False, model_seed=0, public_urls=["https://invalid/private"])
            bundle = candidates.agent_bundle(self.jobs, "demo", payload)
            text = bundle["agent_instruction"]
            request = json.loads(next(line for line in text.splitlines() if line.startswith("{")))
            self.assertFalse(request["confirmed"])
            self.assertEqual(request["model_seed"], 0)
            self.assertEqual(request["provider"], provider)
            self.assertEqual(request["face_limit"], 18000)
            self.assertNotIn("private", json.dumps(bundle))
            self.assertIn("不适用阶段预授权", text)
            self.assertEqual("public_urls" in text, provider == "tokenhub")
            self.assertEqual(candidates.generate_candidate(self.jobs, "demo", request)["params"], bundle["params"])
            self.assertNotIn("整批总积分", text)
            self.assertEqual(bundle["target_slot"], "candidate_head_02")
            with self.assertRaises(InvalidInput):
                candidates.agent_bundle(self.jobs, "demo", dict(payload, confirmed=True))
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.project()["jobs"], {})
        self.tripo.assert_not_called()
        self.tokenhub.assert_not_called()

    def test_agent_handoff_uses_current_route_and_only_supported_approval_template(self):
        self.prepare_stage_inputs()
        req = dict(provider="tripo_global", expected_revision=3)
        def prompt(**opts):
            return candidates.agent_bundle(self.jobs, "demo", {**req, **opts})["agent_instruction"]
        self.assertIn("route=candidate.tripo_global", prompt())
        for opts in (dict(model_seed=0), dict(texture=False), dict(pbr=False), dict(quad=False),
                     dict(face_limit=18000), dict(model="v3.1-20260211"), dict(provider="tokenhub")):
            self.assertIn("不适用阶段预授权", prompt(**opts))
        self.assertIn("同价即选最大批次", prompt(provider="tripo_web_global"))
        self.assertIn("studio.tripo3d.com", prompt(provider="manual_web"))
        with self.assertRaises(RevisionConflictError):
            prompt(expected_revision=2)
        with self.assertRaises(InvalidInput):
            prompt(expected_revision=None)
        self.tripo.assert_not_called()

    def test_candidate_cli_preview_replays_parameters_without_submitting(self):
        self.prepare_stage_inputs()
        preview = candidates.generate_candidate(self.jobs, "demo", dict(
            provider="tripo_cn", role="head", model_seed=12, expected_revision=3))
        args = shlex.split(preview["cli_command"])
        self.assertNotIn("--confirmed", args)
        code, report = self.cli(*args[3:])
        self.assertEqual(code, 0)
        self.assertFalse(report["confirmed"])
        self.assertEqual(report["params"], preview["params"])
        self.assertEqual(report["input_revision"], 3)
        self.assertEqual(self.project()["jobs"], {})
        self.tripo.assert_not_called()

    def test_tripo_web_bundle_reuses_batch_comparison_but_checks_each_submission(self):
        self.prepare_stage_inputs()
        for provider in ("tripo_web_cn", "tripo_web_global", "manual_web"):
            with self.subTest(provider=provider):
                bundle = candidates.generate_candidate(self.jobs, "demo", dict(
                    provider=provider, role="head", face_limit=18000, expected_revision=3, confirmed=True))
                prompt = bundle["agent_instruction"]
                self.assertIn("face_limit=18000", prompt)
                self.assertIn("整批总积分", prompt)
                self.assertIn("与单个候选同价", prompt)
                self.assertIn("用户已指定数量时直接用该数量", prompt)
                self.assertIn("首次只比 1 个与最大批次", prompt)
                self.assertIn("同价即选最大批次", prompt)
                self.assertIn("更贵时再看中间档", prompt)
                self.assertIn("沿用已验证的数量和报价", prompt)
                self.assertIn("比价只决定推荐数量", prompt)
                self.assertIn("已获准的批次无需再问", prompt)
                self.assertNotIn("与各档", prompt)
                self.assertIn("只提交一批", prompt)
                self.assertIn("实际任务数、候选数量和总积分", prompt)
                self.assertIn("费用条件和主要设置在同一消息下方", prompt)
                self.assertIn("获准后才上传、生成", prompt)
                self.assertIn("切换头身无需重复比价", prompt)
                self.assertIn("生成前核对一次数量、各模型设置和总积分", prompt)
                self.assertIn("报价不明不提交", prompt)
                self.assertIn("方案或报价变化时重新确认", prompt)
                self.assertIn("先找回原任务", prompt)
                self.assertNotIn("仅扣 1 份", prompt)
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.project()["jobs"], {})
        self.tripo.assert_not_called()
        self.tokenhub.assert_not_called()

    def test_manual_handoff_commands_register_only_requested_slots_and_reject_replay(self):
        self.prepare_stage_inputs()
        request = dict(provider="tripo_web_global", role="head", expected_revision=3, confirmed=True)
        image = references.generate_image(self.jobs, "demo", dict(
            request, provider="manual_web", mode="image_to_image", target_slot="head_left",
            source_slots=["head_front"], prompt="Keep the badge"), self.lock)
        self.assertIn("保护 refs 阶段", image["agent_instruction"])
        web = candidates.generate_candidate(self.jobs, "demo", request)
        self.assertIn("印花是否误生成实体", web["agent_instruction"])
        self.assertIn("立体饰件是否变平", web["agent_instruction"])
        segment = parts.segment_parts(self.jobs, "demo", request)
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.project()["jobs"], {})
        self.tripo.assert_not_called()
        self.tokenhub.assert_not_called()

        def command(bundle, file):
            lines = [s for s in bundle["agent_instruction"].splitlines()
                     if s.startswith("python3 -m server.cli asset-register ")]
            self.assertEqual(len(lines), 1)
            args = shlex.split(lines[0])[3:]
            args[args.index("--file") + 1] = str(self.file("work/" + file))
            return args

        # Execute the commands as issued, including revision and destination.
        code, result = self.cli(*command(image, "new left.png"))
        self.assertEqual((code, result["slot"], result["revision"]), (0, "head_left", 4))
        for old in (web, segment):
            with self.assertRaises(RevisionConflictError):
                self.cli(*command(old, "stale.glb"))
        self.assertEqual(self.project()["revision"], 4)
        request["expected_revision"] = 4
        web = candidates.generate_candidate(self.jobs, "demo", request)
        _, result = self.cli(*command(web, "new head.glb"))
        self.assertEqual((result["slot"], result["revision"]), ("candidate_head_02", 5))
        self.assertEqual(self.project()["selected"]["head"], "candidate_head_01")
        segment = parts.segment_parts(self.jobs, "demo", dict(request, expected_revision=5))
        self.assertEqual(segment["selected_slot"], "candidate_head_01")
        _, result = self.cli(*command(segment, "segments.glb"))
        self.assertEqual((result["slot"], result["revision"]), ("parts_head_segmented", 6))
        self.assertEqual(self.project()["jobs"], {})

    def test_cli_submit_defaults_and_caller_model_then_sync_without_download(self):
        args = ("job-submit", "--id", "demo", "--stage", "candidates", "--provider", "tripo_global",
                "--params", '{"model":"from-params"}')
        config = self.root / "cli-config.json"
        with patch.dict("os.environ", ACC_CONFIG_FILE=str(config)):
            for enabled in (False, True):
                if enabled:
                    config.write_text(json.dumps({"defaults": {"agent_price_lookup": True}}))
                code, preview = self.cli(*args)
                self.assertEqual((code, preview), (0, {
                    "confirmed": False, "project_id": "demo", "input_revision": 1, "stage": "candidates",
                    "provider": "tripo_global", "model": "tripo-3d-p2", "params": {"model": "from-params"},
                    "agent_price_lookup": enabled,
                }))
        self.tripo.assert_not_called()
        resp = {"data": {"task_id": "cli-task"}}
        self.client.submit_multiview.return_value = resp
        code, result = self.cli(*args, "--confirmed")
        self.assertEqual((code, set(result), result["raw_response"]), (0, {"job", "confirmed", "raw_response"}, resp))
        self.client.submit_multiview.assert_called_once_with(model="from-params")
        self.tripo.assert_called_once_with(region="global")
        sync = {"data": {"status": "success", "output": {"model_url": "https://cdn.test/model"}}}
        self.client.query_task.return_value = sync
        code, result = self.cli("job-sync", "--id", "demo", "--job-id", result["job"]["job_id"])
        self.assertEqual((code, set(result), result["raw_response"]), (0, {"job", "raw_response"}, sync))
        self.assertEqual(result["job"]["output"], sync["data"]["output"])
        self.client.query_task.assert_called_once_with("cli-task")
        self.tripo.download_file.assert_not_called()
        self.assertEqual(self.project()["revision"], 3)
        self.assertEqual(self.cli("job-sync", "--id", "demo", "--job-id", "missing"), ("Job 'missing' not found", None))

    def test_cli_wait_polls_registers_selected_slot_and_returns_terminal_exit_code(self):
        submitted = self.store.record_job_submitted("demo", "candidates", "tokenhub", "saved-model", "remote", 1, {})
        job_id = submitted["job_id"]
        cli_args = ("job-wait-download", "--id", "demo", "--target", f"{job_id}:candidate_body_07", "--poll-seconds", "0")
        output = {"rigged_model_url": "https://cdn.test/m.glb", "uv_render_url": "https://cdn.test/uv",
                  "rendered_image": {"url": "https://cdn.test/preview"}}
        query = self.tokenhub.return_value.query_task
        query.side_effect = [{"status": "running"}, {"data": {"status": "success", "output": output}}, {"status": "failed"}]
        self.tripo.download_file.side_effect = lambda url, path: path.write_bytes(b"Kaydara FBX Binary" if url.endswith("glb") else b"png")
        code, result = self.cli(*cli_args)
        self.assertEqual((code, result["project_id"]), (0, "demo"))
        item = result["results"][job_id]
        self.assertEqual(item["model_asset"]["path"], "candidates/candidate_body_07.fbx")
        self.assertEqual(item["preview_asset"]["path"], "candidates/candidate_body_07_tripo_preview.png")
        self.assertEqual(item["uv_atlas_asset"]["path"], "candidates/candidate_body_07_uv_atlas.png")
        self.assertEqual([c.args[0] for c in self.tripo.download_file.call_args_list],
                         ["https://cdn.test/m.glb", "https://cdn.test/preview", "https://cdn.test/uv"])
        self.assertEqual(query.call_args_list, [call("saved-model", "remote")] * 2)
        self.assertEqual(self.cli(*cli_args), (1, {"project_id": "demo", "results": {
            job_id: {"job_id": job_id, "status": "failed", "output": {}},
        }}))
        self.assertEqual(self.tripo.download_file.call_count, 3)
        query.side_effect = None
        query.return_value = {"status": "running"}
        with self.assertRaisesRegex(TimeoutError, "Timed out waiting for jobs"):
            self.cli(*cli_args, "--timeout-seconds", "0")
        self.assertEqual(self.tripo.download_file.call_count, 3)
