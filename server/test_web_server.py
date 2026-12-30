# SPDX-License-Identifier: Apache-2.0
"""Unit tests for Stage 7 Web Studio endpoints and release metadata validation."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import stat
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from unittest import mock

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server.project_store import ProjectStore  # noqa: E402
from server.release_service import validate_release_meta  # noqa: E402
from server.settings_store import SettingsStore  # noqa: E402
from server.web_server import ReusableThreadingServer, StudioHandler  # noqa: E402


class TestWebServerRelease(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.tmp.name) / "projects")
        self.settings_store = SettingsStore(Path(self.tmp.name) / "local" / "config.json")
        self.store.create_project("demo", name="Demo Avatar", default_provider="tokenhub")
        self.srv = ReusableThreadingServer(
            ("127.0.0.1", 0),
            StudioHandler,
            self.store,
            blender_bin="/usr/bin/true",
            settings_store=self.settings_store,
        )
        self.port = self.srv.server_address[1]
        self.thread = threading.Thread(target=self.srv.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.srv.shutdown()
        self.srv.server_close()
        self.tmp.cleanup()

    def _request_json(self, path: str, payload: dict | None = None) -> tuple[int, dict]:
        url = f"http://127.0.0.1:{self.port}{path}"
        data = None if payload is None else json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(
            url,
            data=data,
            headers={"Content-Type": "application/json"} if data is not None else {},
            method="POST" if data is not None else "GET",
        )
        try:
            with urllib.request.urlopen(req) as resp:
                return resp.status, json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            return exc.code, json.loads(exc.read().decode("utf-8"))

    def test_studio_serves_local_module_graph(self):
        origin = f"http://127.0.0.1:{self.port}"
        with urllib.request.urlopen(origin + "/") as response:
            html = response.read().decode()
        pending = re.findall(r'<script type="module" src="(/[^"]+)"', html)
        self.assertIn("/app.js", pending)
        imports = re.compile(
            r'''(?:\bfrom\s*|\bimport\s*(?:\(\s*)?)["']((?:\.\.?/|/(?!/))[^"']+\.m?js)["']''')
        seen = set()
        while pending:
            path = pending.pop()
            if path in seen:
                continue
            seen.add(path)
            with self.subTest(module=path), urllib.request.urlopen(origin + path) as response:
                self.assertIn(response.headers.get_content_type(), ("application/javascript", "text/javascript"))
                for ref in imports.findall(response.read().decode()):
                    pending.append(urllib.parse.urljoin(path, ref))
        self.assertIn("/body_probes.js", seen)

    def _confirmed_build(self, path, payload):
        revision = payload["expected_revision"]
        options = {k: v for k, v in payload.items() if k != "expected_revision"}
        status, result = self._request_json("/api/projects/demo/impact", {
            "action": "preview", "operation": path.split("/demo/")[1],
            "expected_revision": revision, "options": options,
        })
        self.assertEqual(status, 200, result)
        return self._request_json(path, dict(payload, impact_token=result["impact"]["token"]))

    def test_validate_release_meta_requires_name_and_authors(self) -> None:
        with self.assertRaises(ValueError):
            validate_release_meta({"name": "", "authors": ["Alice"]})
        with self.assertRaises(ValueError):
            validate_release_meta({"name": "Gemini Chan", "authors": []})
        meta = validate_release_meta(
            {
                "name": "Gemini Chan",
                "authors": "Alice, Bob",
                "references": "zipzippipe",
                "other_license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
                "third_party_licenses": "CC BY-NC-SA 4.0",
            }
        )
        self.assertEqual(meta["authors"], ["Alice", "Bob"])
        self.assertEqual(meta["references"], ["zipzippipe"])
        self.assertEqual(meta["other_license_url"], "https://creativecommons.org/licenses/by-nc-sa/4.0/")
        self.assertEqual(meta["third_party_licenses"], "CC BY-NC-SA 4.0")
        self.assertEqual(meta["version"], "1.0.0")

    def test_project_get_and_export_release_guards(self) -> None:
        status, payload = self._request_json("/api/projects/demo")
        self.assertEqual(status, 200)
        self.assertIn("files", payload)
        self.assertIn("release_meta", payload)
        self.assertIn("release_vrm", payload["files"])
        self.assertIsNone(payload["files"]["release_vrm"])

        # Missing authors -> 400 Bad Request
        st_bad, bad_body = self._request_json(
            "/api/projects/demo/export-release",
            {"name": "Demo Avatar", "authors": [], "expected_revision": 1},
        )
        self.assertEqual(st_bad, 400)
        self.assertIn("authors", bad_body["error"])

        # Stale expected_revision -> 409 Conflict
        st_conflict, conflict_body = self._request_json(
            "/api/projects/demo/export-release",
            {"name": "Demo Avatar", "authors": ["Alice"], "expected_revision": 999},
        )
        self.assertEqual(st_conflict, 409)
        self.assertEqual(conflict_body["current_revision"], 1)

    def test_stage1_to_stage3_endpoints_and_locks(self) -> None:
        # 1. Provider status returns boolean availability without secrets
        st_prov, prov_body = self._request_json("/api/providers/status")
        self.assertEqual(st_prov, 200)
        for key in ("tokenhub", "tripo_cn", "tripo_global", "gemini", "openai", "manual_web"):
            self.assertIn(key, prov_body["providers"])
            self.assertIsInstance(prov_body["providers"][key]["configured"], bool)

        # 2. Create project + duplicate check
        st_cr, cr_body = self._request_json(
            "/api/projects",
            {"id": "alice-01", "name": "Alice", "default_provider": "tripo_cn"},
        )
        self.assertEqual(st_cr, 201)
        self.assertEqual(cr_body["project"]["revision"], 1)
        st_dup, _ = self._request_json("/api/projects", {"id": "alice-01"})
        self.assertEqual(st_dup, 409)

        # 3. Upload reference image & candidate GLB via base64
        tiny_png = base64.b64encode(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR").decode("ascii")
        st_up1, up1 = self._request_json(
            "/api/projects/alice-01/assets/upload",
            {
                "slot": "head_front",
                "filename": "head_front.png",
                "content_base64": f"data:image/png;base64,{tiny_png}",
                "expected_revision": 1,
            },
        )
        self.assertEqual(st_up1, 200)
        self.assertEqual(up1["revision"], 2)

        # 4. Save reference review + stale conflict guard
        st_rr, rr_body = self._request_json(
            "/api/projects/alice-01/ref-review",
            {
                "expected_revision": 2,
                "slots": {"head_front": {"status": "approved", "note": "LGTM"}},
                "defects": [{"slot": "body_back", "severity": "minor", "description": "collar", "resolved": False}],
            },
        )
        self.assertEqual(st_rr, 200)
        self.assertEqual(rr_body["revision"], 3)
        st_rr_stale, _ = self._request_json(
            "/api/projects/alice-01/ref-review",
            {"expected_revision": 2, "slots": {}, "defects": []},
        )
        self.assertEqual(st_rr_stale, 409)

        # 5. Upload candidate model & select it
        fake_glb = base64.b64encode(b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00").decode("ascii")
        st_up2, up2 = self._request_json(
            "/api/projects/alice-01/assets/upload",
            {
                "slot": "candidate_head_01",
                "filename": "candidate_head_01.glb",
                "content_base64": fake_glb,
                "expected_revision": 3,
            },
        )
        self.assertEqual(st_up2, 200)
        self.assertEqual(up2["revision"], 4)

        st_sel, sel_body = self._request_json(
            "/api/projects/alice-01/candidates/select",
            {"expected_revision": 4, "selections": {"head": "candidate_head_01"}},
        )
        self.assertEqual(st_sel, 200)
        self.assertEqual(sel_body["selected"]["head"], "candidate_head_01")
        self.assertEqual(sel_body["revision"], 5)

        # 6. Dual groups save
        st_grp, grp_body = self._request_json(
            "/api/projects/alice-01/groups",
            {
                "expected_revision": 5,
                "texture_groups": {"hair": {"parts": ["head__tripo_part_0"], "part_count": 1}},
                "physics_groups": {"hair_front": {"parts": ["head__tripo_part_0"], "part_count": 1}},
            },
        )
        self.assertEqual(st_grp, 200)
        self.assertEqual(grp_body["revision"], 6)

        # 7. Provider selection & dry-run job preflight (does not bump revision)
        st_sp, sp_body = self._request_json(
            "/api/projects/alice-01/provider",
            {"expected_revision": 6, "provider": "manual_web"},
        )
        self.assertEqual(st_sp, 200)
        self.assertEqual(sp_body["default_provider"], "manual_web")
        self.assertEqual(sp_body["revision"], 7)

        st_dry, dry_body = self._request_json(
            "/api/projects/alice-01/jobs/submit",
            {"stage": "candidates", "provider": "tokenhub", "model": "tripo3d-v3.1-fast", "params": {"quad": True}},
        )
        self.assertEqual(st_dry, 200)
        self.assertTrue(dry_body["dry_run"])
        self.assertEqual(dry_body["revision"], 7)
        self.assertIn("--confirmed", dry_body["cli_command"])

    def test_price_preference_is_local_opt_in_and_survives_partial_saves(self):
        path = self.settings_store.config_path
        path.parent.mkdir(parents=True, exist_ok=True)
        for defaults in ({}, {"agent_price_lookup": "false"}, {"agent_price_lookup": 1}):
            path.write_text(json.dumps({"defaults": defaults}))
            status, data = self._request_json("/api/settings")
            self.assertEqual(status, 200)
            self.assertIs(data["settings"]["defaults"]["agent_price_lookup"], False)
        status, _ = self._request_json("/api/settings", {"defaults": {"agent_price_lookup": True}})
        self.assertEqual(status, 200)
        for invalid in ("false", 1, None, {}):
            status, _ = self._request_json("/api/settings", {"defaults": {"agent_price_lookup": invalid}})
            self.assertEqual(status, 400)
        self._request_json("/api/settings", {"defaults": {"model_provider": "tripo_web_cn"}})
        saved = SettingsStore(path).load()["defaults"]
        self.assertIs(saved["agent_price_lookup"], True)
        self.assertEqual(saved["model_provider"], "tripo_web_cn")
        _, data = self._request_json("/api/projects/demo")
        self.assertIs(data["settings_defaults"]["agent_price_lookup"], True)

    def test_price_preference_reaches_new_briefs_without_granting_permission(self):
        root = self.store.project_dir("demo")
        (root / "images/head_front.png").touch()
        (root / "parts/group_head.glb").touch()
        candidate = root / "candidates/candidate_head_01.fbx"
        candidate.write_bytes(b"head")
        self.store.register_asset("demo", candidate.stem, candidate, expected_revision=1)
        before = self.store.select_candidates("demo", {"head": candidate.stem}, expected_revision=2)

        def post(route, **body):
            status, result = self._request_json("/api/projects/demo/" + route, {"expected_revision": 3, **body})
            self.assertEqual(status, 200, result)
            return result

        for enabled in (False, True, False):
            status, _ = self._request_json("/api/settings", {"defaults": {"agent_price_lookup": enabled}})
            self.assertEqual(status, 200)
            web = dict(provider="tripo_web_cn", role="head")
            candidates = post("candidates/generate", **web)["agent_instruction"]
            segment = post("parts/segment", **web)["agent_instruction"]
            texture = post("textures/agent-bundle", uv_provider="tripo_web_cn")["agent_instruction"]
            rig = post("rig/agent-bundle")["agent_instruction"]
            for prompt in (candidates, segment, texture, rig):
                self.assertIn("只查一次供应商官方定价" if enabled else "不另行搜索价格", prompt)
                self.assertNotIn("主动查价已关闭" if enabled else "主动查价已开启", prompt)
                self.assertIn("无法核实符合用户预算时不提交", prompt)
                self.assertIn("可靠报价", prompt)
            self.assertIn("同价即选最大批次", candidates)
            self.assertIn("网页授权不含 API", segment)
            for text in ("未完成组", "状态不明先核账", "网页授权不含 API", "confirmed=false", "confirmed=true"):
                self.assertIn(text, texture)
            self.assertNotIn("主动查价", post("rig/agent-bundle", inspection_only=True)["agent_instruction"])
            for route, extra in (("candidates/generate", {}), ("parts/segment", {}),
                                 ("textures/run-api", {"group": "head"}), ("rig/run-api", {})):
                preview = post(route, provider="tripo_cn", agent_price_lookup=not enabled, **extra)
                self.assertIs(preview["agent_price_lookup"], enabled)
                self.assertIs(preview["confirmed"], False)
                self.assertTrue(preview["dry_run"])
        self.assertEqual(self.store.get_project("demo"), before)

    def test_settings_center_key_file_and_import_isolation(self) -> None:
        clean_env = {
            k: v
            for k, v in os.environ.items()
            if not k.startswith(("TOKENHUB_", "TRIPO_", "GEMINI_")) and k != "GOOGLE_API_KEY"
        }
        with mock.patch.dict(os.environ, clean_env, clear=True):
            st0, b0 = self._request_json("/api/settings")
            self.assertEqual(st0, 200)
            self.assertFalse(b0["providers"]["tokenhub"]["configured"])
            self.assertFalse(b0["providers"]["tripo_cn"]["configured"])

            # 1. Configure external key file path via POST /api/settings
            ext_key_file = Path(self.tmp.name) / "my_secret_tokenhub.txt"
            secret_th = "th_test_super_secret_value_12345"
            ext_key_file.write_text(secret_th + "\n", encoding="utf-8")

            st_save, b_save = self._request_json(
                "/api/settings",
                {
                    "defaults": {"image_provider": "gemini", "model_provider": "tripo_cn"},
                    "providers": {"tokenhub": {"key_file": str(ext_key_file), "base_url": ""}},
                },
            )
            self.assertEqual(st_save, 200)
            self.assertEqual(b_save["settings"]["defaults"]["image_provider"], "gemini")
            th_info = b_save["providers"]["tokenhub"]
            self.assertTrue(th_info["configured"])
            self.assertEqual(th_info["source"], "config_file")
            self.assertTrue(th_info["file_exists"])
            self.assertEqual(th_info["key_length"], len(secret_th))
            self.assertEqual(self.settings_store.resolve_provider_key("tokenhub"), secret_th)
            # Ensure zero secret leakage in serialized HTTP JSON
            self.assertNotIn(secret_th, json.dumps(b_save))

            # 2. Import key file via POST /api/settings/import-key-file
            secret_tripo = "tsk_imported_super_secret_98765"
            st_imp, b_imp = self._request_json(
                "/api/settings/import-key-file",
                {"provider": "tripo_cn", "filename": "tripo.txt", "content": secret_tripo},
            )
            self.assertEqual(st_imp, 200)
            tr_info = b_imp["providers"]["tripo_cn"]
            self.assertTrue(tr_info["configured"])
            self.assertEqual(tr_info["source"], "config_file")
            self.assertEqual(tr_info["key_length"], len(secret_tripo))
            self.assertNotIn(secret_tripo, json.dumps(b_imp))
            managed_file = self.settings_store.keys_dir / "tripo_cn_key.txt"
            self.assertTrue(managed_file.is_file())
            self.assertEqual(stat.S_IMODE(managed_file.stat().st_mode), 0o600)
            self.assertEqual(self.settings_store.resolve_provider_key("tripo_cn"), secret_tripo)

            # 3. Clear key removes managed file & resets configured=False
            st_clr, b_clr = self._request_json(
                "/api/settings/clear-key",
                {"provider": "tripo_cn", "delete_managed_file": True},
            )
            self.assertEqual(st_clr, 200)
            self.assertFalse(b_clr["providers"]["tripo_cn"]["configured"])
            self.assertFalse(managed_file.exists())

            # 4. Missing key file path reports configured=False, file_exists=False
            missing_fp = Path(self.tmp.name) / "does_not_exist.txt"
            st_miss, b_miss = self._request_json(
                "/api/settings",
                {"providers": {"gemini": {"key_file": str(missing_fp)}}},
            )
            self.assertEqual(st_miss, 200)
            gem_info = b_miss["providers"]["gemini"]
            self.assertFalse(gem_info["configured"])
            self.assertIs(gem_info["file_exists"], False)
            self.assertTrue(gem_info["error"])

    def test_stage1_tripo_image_generate_dry_run_and_sync(self) -> None:
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        src_img = Path(self.tmp.name) / "concept.png"
        src_img.write_bytes(tiny_png)
        self.store.register_asset("demo", "concept_three_view", src_img, expected_revision=1)

        # Dry-run i2i & i2mv must not mutate project revision
        st_d1, b_d1 = self._request_json(
            "/api/projects/demo/images/generate",
            {
                "expected_revision": 2,
                "provider": "tripo_cn",
                "mode": "image_to_image",
                "model": "seedream_v5",
                "target_slot": "head_front",
                "source_slots": ["concept_three_view"],
                "prompt": "front head on pure white",
                "confirmed": False,
            },
        )
        self.assertEqual(st_d1, 200)
        self.assertTrue(b_d1["dry_run"])
        self.assertEqual(b_d1["target_description"], "head_front")

        st_d2, b_d2 = self._request_json(
            "/api/projects/demo/images/generate",
            {
                "expected_revision": 2,
                "provider": "tripo_cn",
                "mode": "image_to_multiview",
                "target_slot": "head",
                "source_slots": ["concept_three_view"],
                "confirmed": False,
            },
        )
        self.assertEqual(st_d2, 200)
        self.assertEqual(b_d2["target_description"], "head_{front,left,back,right}")

        # Configure mock key & mock TripoV3Client for live-like confirmed submit + auto-download sync
        key_file = Path(self.tmp.name) / "tripo.txt"
        key_file.write_text("tsk_dummy_key_for_test\n", encoding="utf-8")
        self.settings_store.save({"providers": {"tripo_cn": {"key_file": str(key_file)}}})

        fake_client = mock.MagicMock()
        fake_client.upload_file.return_value = "file_tok_1"
        fake_client.submit_image_to_image.return_value = {"code": 0, "data": {"task_id": "t_i2i_1"}}
        fake_client.submit_image_to_multiview.return_value = {"code": 0, "data": {"task_id": "t_mv_1"}}
        fake_client.query_task.side_effect = [
            {
                "code": 0,
                "data": {
                    "task_id": "t_i2i_1",
                    "status": "success",
                    "progress": 100,
                    "output": {"generated_image_url": "https://cdn.example/head_front.png"},
                },
            },
            {
                "code": 0,
                "data": {
                    "task_id": "t_mv_1",
                    "status": "success",
                    "progress": 100,
                    "output": {
                        "generate_multiview_image": {
                            "front_view_url": "https://cdn.example/f.png",
                            "left_view_url": "https://cdn.example/l.png",
                            "back_view_url": "https://cdn.example/b.png",
                            "right_view_url": "https://cdn.example/r.png",
                        }
                    },
                },
            },
        ]

        def _fake_download(url: str, dest: Path) -> Path:
            Path(dest).write_bytes(tiny_png)
            return Path(dest)

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("TRIPO_")}
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.TripoV3Client", return_value=fake_client
        ) as cls_mock:
            cls_mock.download_file.side_effect = _fake_download

            st_sub1, b_sub1 = self._request_json(
                "/api/projects/demo/images/generate",
                {
                    "expected_revision": 2,
                    "provider": "tripo_cn",
                    "mode": "image_to_image",
                    "model": "seedream_v5",
                    "target_slot": "head_front",
                    "source_slots": ["concept_three_view"],
                    "prompt": "front head",
                    "confirmed": True,
                },
            )
            self.assertEqual(st_sub1, 200)
            self.assertTrue(b_sub1["confirmed"])
            job1_id = b_sub1["job"]["job_id"]

            st_sync1, b_sync1 = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": job1_id, "auto_download": True}
            )
            self.assertEqual(st_sync1, 200)
            self.assertEqual(b_sync1["status"], "success")
            self.assertIn("head_front", b_sync1["downloaded_slots"])

            st_sub2, b_sub2 = self._request_json(
                "/api/projects/demo/images/generate",
                {
                    "expected_revision": b_sync1["revision"],
                    "provider": "tripo_cn",
                    "mode": "image_to_multiview",
                    "target_slot": "head",
                    "source_slots": ["head_front"],
                    "confirmed": True,
                },
            )
            self.assertEqual(st_sub2, 200)
            job2_id = b_sub2["job"]["job_id"]

            st_sync2, b_sync2 = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": job2_id, "auto_download": True}
            )
            self.assertEqual(st_sync2, 200)
            self.assertEqual(
                sorted(b_sync2["downloaded_slots"].keys()),
                ["head_back", "head_front", "head_left", "head_right"],
            )

    def test_openai_image_generation_and_edit(self) -> None:
        png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        source = Path(self.tmp.name) / "concept.png"
        source.write_bytes(png)
        self.store.register_asset("demo", "concept_three_view", source, expected_revision=1)
        settings = self.settings_store.save({
            "defaults": {"image_provider": "openai"},
            "providers": {"openai": {"base_url": "https://images.example.test/v1/"}},
        })
        self.assertEqual(settings["defaults"]["image_provider"], "openai")

        calls = []

        def fake_open(request, timeout):
            payload = json.loads(request.data)
            calls.append((request, payload))
            response = io.BytesIO(json.dumps({
                "data": [{"b64_json": base64.b64encode(png).decode("ascii")}],
            }).encode("utf-8"))
            response.headers = {"x-request-id": f"req_{len(calls)}"}
            return response

        endpoint = "/api/projects/demo/images/generate"
        payload = {
            "expected_revision": 2,
            "provider": "openai",
            "mode": "image_to_image",
            "target_slot": "head_front",
            "source_slots": ["concept_three_view"],
            "prompt": "Orthographic head front view",
        }
        with mock.patch.dict(os.environ, {"OPENAI_API_KEY": "fake-openai-test-key"}), mock.patch(
            "server.providers.openai_image.urlopen", side_effect=fake_open,
        ):
            status, preview = self._request_json(endpoint, {**payload, "confirmed": "false"})
            self.assertEqual(status, 200)
            self.assertEqual(preview["model"], "gpt-image-2.6-sunburst")
            self.assertEqual(preview["endpoint"], "/v1/images/edits")
            self.assertEqual(preview["estimated_tasks"], 1)
            self.assertEqual(calls, [])

            status, _ = self._request_json(endpoint, {**payload, "mode": "image_to_multiview", "confirmed": True})
            self.assertEqual(status, 400)
            self.assertEqual(calls, [])

            for invalid in ("", "  ", "two models", ["gpt-image-1"], None):
                with self.subTest(invalid_model=invalid):
                    status, _ = self._request_json(endpoint, {**payload, "model": invalid})
                    self.assertEqual(status, 400)
            self.assertEqual(calls, [])
            status, edit = self._request_json(endpoint, {**payload, "model": "gpt-image-1", "confirmed": True})
            self.assertEqual(status, 200, edit)
            request, sent = calls[0]
            self.assertEqual(request.full_url, "https://images.example.test/v1/images/edits")
            self.assertEqual(request.get_header("Authorization"), "Bearer fake-openai-test-key")
            self.assertEqual(sent["images"], [{"image_url": "data:image/png;base64," + base64.b64encode(png).decode()}])
            self.assertEqual(sent["size"], "1024x1536")
            self.assertEqual(sent["model"], "gpt-image-1")
            self.assertEqual(edit["downloaded_slots"], {"head_front": "images/head_front.png"})
            self.assertEqual(edit["job"]["provider_task_id"], "req_1")
            self.assertEqual(
                edit["job"]["params"]["client_request_id"], request.get_header("X-client-request-id"),
            )

            status, _ = self._request_json(endpoint, {**payload, "confirmed": True})
            self.assertEqual(status, 409)
            self.assertEqual(len(calls), 1)
            status, sync = self._request_json("/api/projects/demo/jobs/sync", {"job_id": edit["job"]["job_id"]})
            self.assertEqual(status, 200)
            self.assertEqual(sync["status"], "success")
            self.assertEqual(len(calls), 1)

            status, generated = self._request_json(endpoint, {
                **payload, "expected_revision": edit["revision"], "mode": "text_to_image",
                "target_slot": "concept_three_view", "source_slots": [],
                "model": "studio/illustrator-v2", "confirmed": True,
            })
            self.assertEqual(status, 200, generated)
            request, sent = calls[1]
            self.assertEqual(request.full_url, "https://images.example.test/v1/images/generations")
            self.assertEqual(sent["model"], "studio/illustrator-v2")
            self.assertEqual(sent["size"], "1536x1024")
            self.assertNotIn("images", sent)
            self.assertNotIn("fake-openai-test-key", json.dumps(generated))

    def test_ref_prompts_gemini_and_agent_workflow(self) -> None:
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        src_img = Path(self.tmp.name) / "concept.png"
        src_img.write_bytes(tiny_png)
        self.store.register_asset("demo", "concept_three_view", src_img, expected_revision=1)

        # 1. Per-slot prompt persistence
        st_rp, b_rp = self._request_json(
            "/api/projects/demo/ref-prompts",
            {"slot": "body_front", "prompt": "custom body prompt v1"},
        )
        self.assertEqual(st_rp, 200)
        self.assertEqual(b_rp["ref_prompts"]["body_front"], "custom body prompt v1")
        st_get, b_get = self._request_json("/api/projects/demo")
        self.assertEqual(st_get, 200)
        self.assertEqual(b_get["ref_prompts"]["body_front"], "custom body prompt v1")

        # 2. Manual / Agent instruction workflow (zero credits)
        st_ag, b_ag = self._request_json(
            "/api/projects/demo/images/generate",
            {
                "expected_revision": 2,
                "provider": "manual_web",
                "mode": "image_to_image",
                "target_slot": "head_left",
                "source_slots": ["concept_three_view"],
                "prompt": "profile facing left",
                "confirmed": True,
            },
        )
        self.assertEqual(st_ag, 200)
        self.assertTrue(b_ag["agent_workflow"])
        self.assertIn("--slot head_left", b_ag["agent_instruction"])

        for target in ("head", "body"):
            with self.subTest(multiview_target=target):
                status, bundle = self._request_json(
                    "/api/projects/demo/images/generate",
                    {
                        "expected_revision": 2,
                        "provider": "manual_web",
                        "mode": "image_to_multiview",
                        "target_slot": target,
                        "prompt": "Keep the hairpin" if target == "head" else "",
                        "source_slots": ["concept_three_view"],
                        "confirmed": True,
                    },
                )
                self.assertEqual(status, 200)
                self.assertTrue(bundle["agent_workflow"])
                self.assertEqual(bundle["revision"], 2)
                instruction = bundle["agent_instruction"]
                self.assertIn("生成并登记全部四张", instruction)
                if target == "head":
                    self.assertIn("Keep the hairpin", instruction)
                for view in ("front", "left", "back", "right"):
                    slot = f"{target}_{view}"
                    self.assertIn(
                        f'--slot {slot} --file "<{slot} 生成图路径>" --expected-revision',
                        instruction,
                    )

        # 3. Gemini synchronous generation (mocked client, no secret leakage)
        gem_key = Path(self.tmp.name) / "gem.txt"
        gem_secret = "AIzaTestFakeSecretKey987654"
        gem_key.write_text(gem_secret + "\n", encoding="utf-8")
        self.settings_store.save({"providers": {"gemini": {"key_file": str(gem_key)}}})

        fake_gem = mock.MagicMock()
        fake_gem.generate_image.return_value = (tiny_png, "image/png", "generated cleanly")

        clean_env = {
            k: v for k, v in os.environ.items() if not k.startswith("GEMINI_") and k != "GOOGLE_API_KEY"
        }
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.GeminiImageClient", return_value=fake_gem
        ):
            st_mv, _ = self._request_json(
                "/api/projects/demo/images/generate",
                {
                    "expected_revision": 2,
                    "provider": "gemini",
                    "mode": "image_to_multiview",
                    "target_slot": "head",
                    "source_slots": ["concept_three_view"],
                    "confirmed": True,
                },
            )
            self.assertEqual(st_mv, 400)

            st_gem, b_gem = self._request_json(
                "/api/projects/demo/images/generate",
                {
                    "expected_revision": 2,
                    "provider": "gemini",
                    "mode": "image_to_image",
                    "model": "gemini-2.5-flash-image",
                    "target_slot": "body_front",
                    "source_slots": ["concept_three_view"],
                    "prompt": "clean headless body",
                    "confirmed": True,
                },
            )
            self.assertEqual(st_gem, 200)
            self.assertTrue(b_gem["completed"])
            self.assertEqual(b_gem["status"], "success")
            self.assertIn("body_front", b_gem["downloaded_slots"])
            self.assertNotIn(gem_secret, json.dumps(b_gem))

    def test_stage2_tripo_web_batch_export_and_delete(self) -> None:
        import io
        import zipfile

        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        fake_glb = b"glTF\x02\x00\x00\x00\x0c\x00\x00\x00"

        # 1. Provider switch accepts tripo_web_cn & tripo_web_global
        st_pw, b_pw = self._request_json(
            "/api/projects/demo/provider",
            {"expected_revision": 1, "provider": "tripo_web_cn"},
        )
        self.assertEqual(st_pw, 200)
        self.assertEqual(b_pw["default_provider"], "tripo_web_cn")

        # Register 4 head reference views and test export-views ZIP
        cur_rev = b_pw["revision"]
        for slot in ("head_front", "head_left", "head_back", "head_right"):
            fp = Path(self.tmp.name) / f"{slot}.png"
            fp.write_bytes(tiny_png)
            proj = self.store.register_asset("demo", slot, fp, expected_revision=cur_rev)
            cur_rev = proj["revision"]

        with urllib.request.urlopen(
            f"http://127.0.0.1:{self.port}/api/projects/demo/candidates/export-views?role=head"
        ) as resp:
            self.assertEqual(resp.status, 200)
            self.assertEqual(resp.headers.get("Content-Type"), "application/zip")
            zip_bytes = resp.read()
        with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
            self.assertEqual(
                sorted(zf.namelist()),
                ["1_head_front.png", "2_head_left.png", "3_head_back.png", "4_head_right.png"],
            )

        # 2. Batch upload 4 GLBs + 1 matching preview PNG -> auto numbered candidate_head_01..04
        files_payload = [
            {"filename": f"draft_{i}.glb", "content_base64": base64.b64encode(fake_glb).decode("ascii")}
            for i in range(1, 5)
        ]
        files_payload.append(
            {"filename": "draft_1.png", "content_base64": base64.b64encode(tiny_png).decode("ascii")}
        )
        st_batch, b_batch = self._request_json(
            "/api/projects/demo/candidates/batch-upload",
            {"expected_revision": cur_rev, "role": "head", "files": files_payload},
        )
        self.assertEqual(st_batch, 200)
        self.assertEqual(
            [x["slot"] for x in b_batch["imported"]],
            ["candidate_head_01", "candidate_head_02", "candidate_head_03", "candidate_head_04"],
        )
        by_slot = {c["slot"]: c for c in b_batch["candidates"]}
        self.assertIsNotNone(by_slot["candidate_head_01"]["preview_url"])
        self.assertIsNone(by_slot["candidate_head_02"]["preview_url"])

        # 3. Select candidate_head_03, then delete it and verify stale conflict guard
        rev_after_batch = b_batch["revision"]
        st_sel, b_sel = self._request_json(
            "/api/projects/demo/candidates/select",
            {"expected_revision": rev_after_batch, "selections": {"head": "candidate_head_03"}},
        )
        self.assertEqual(st_sel, 200)
        self.assertEqual(b_sel["selected"]["head"], "candidate_head_03")

        st_del_stale, _ = self._request_json(
            "/api/projects/demo/candidates/delete",
            {"expected_revision": rev_after_batch, "slot": "candidate_head_03"},
        )
        self.assertEqual(st_del_stale, 409)

        st_del, b_del = self._request_json(
            "/api/projects/demo/candidates/delete",
            {"expected_revision": b_sel["revision"], "slot": "candidate_head_03"},
        )
        self.assertEqual(st_del, 200)
        self.assertNotIn("candidate_head_03", [c["slot"] for c in b_del["candidates"]])
        self.assertNotIn("head", b_del["selected"])

    def test_stage2_candidate_generate_web_agent_and_api_sync(self) -> None:
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        fake_fbx = b"Kaydara FBX Binary  \x00\x1a\x00\x00"
        cur_rev = 1
        for slot in ("head_front", "head_left", "head_back", "head_right"):
            fp = Path(self.tmp.name) / f"{slot}.png"
            fp.write_bytes(tiny_png)
            cur_rev = self.store.register_asset("demo", slot, fp, expected_revision=cur_rev)["revision"]

        # 1. Tripo Web 4-for-1 Agent bundle (zero credits)
        st_web, b_web = self._request_json(
            "/api/projects/demo/candidates/generate",
            {
                "expected_revision": cur_rev,
                "provider": "tripo_web_cn",
                "role": "head",
                "quad": True,
                "face_limit": 25000,
                "confirmed": True,
            },
        )
        self.assertEqual(st_web, 200)
        self.assertTrue(b_web["agent_workflow"])
        self.assertEqual(b_web["target_slot"], "candidate_head_01")
        self.assertIn("https://studio.tripo3d.com", b_web["agent_instruction"])
        self.assertIn("projects/demo/images/head_front.png", b_web["agent_instruction"])

        # 2. Tripo API dry-run preflight
        st_dry, b_dry = self._request_json(
            "/api/projects/demo/candidates/generate",
            {
                "expected_revision": cur_rev,
                "provider": "tripo_cn",
                "role": "head",
                "model": "P2-20260801",
                "quad": True,
                "face_limit": 25000,
                "confirmed": False,
            },
        )
        self.assertEqual(st_dry, 200)
        self.assertTrue(b_dry["dry_run"])
        self.assertEqual(b_dry["target_slot"], "candidate_head_01")
        self.assertEqual(len(b_dry["source_slots"]), 4)

        # 3. Mocked confirmed Tripo v3 submit + jobs/sync FBX & preview auto-download
        key_file = Path(self.tmp.name) / "tripo.txt"
        key_file.write_text("tsk_cand_test_key\n", encoding="utf-8")
        self.settings_store.save({"providers": {"tripo_cn": {"key_file": str(key_file)}}})

        fake_v3 = mock.MagicMock()
        fake_v3.upload_file.side_effect = ["tok_f", "tok_l", "tok_b", "tok_r"]
        fake_v3.submit_multiview.return_value = {"code": 0, "data": {"task_id": "mv_task_1"}}
        fake_v3.query_task.return_value = {
            "code": 0,
            "data": {
                "task_id": "mv_task_1",
                "status": "success",
                "progress": 100,
                "output": {
                    "model_url": "https://cdn.example/head.bin",
                    "rendered_image_url": "https://cdn.example/head_prev.png",
                },
            },
        }

        def _dl(url: str, dest: Path) -> Path:
            Path(dest).write_bytes(tiny_png if url.endswith(".png") else fake_fbx)
            return Path(dest)

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("TRIPO_")}
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.TripoV3Client", return_value=fake_v3
        ) as cls_mock:
            cls_mock.download_file.side_effect = _dl

            st_sub, b_sub = self._request_json(
                "/api/projects/demo/candidates/generate",
                {
                    "expected_revision": cur_rev,
                    "provider": "tripo_cn",
                    "role": "head",
                    "model": "P2-20260801",
                    "quad": True,
                    "face_limit": 25000,
                    "confirmed": True,
                },
            )
            self.assertEqual(st_sub, 200)
            self.assertTrue(b_sub["confirmed"])
            jid = b_sub["job"]["job_id"]

            st_sync, b_sync = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": jid, "auto_download": True}
            )
            self.assertEqual(st_sync, 200)
            self.assertEqual(b_sync["status"], "success")
            self.assertEqual(b_sync["downloaded_slots"]["candidate_head_01"], "candidates/candidate_head_01.fbx")
            cands = {c["slot"]: c for c in b_sync["candidates"]}
            self.assertIn("candidate_head_01", cands)
            self.assertIsNotNone(cands["candidate_head_01"]["preview_url"])

    def test_stage3_segment_upload_and_export_groups(self) -> None:
        fake_glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        fake_fbx = b"Kaydara FBX Binary  \x00\x1a\x00\x00"
        cand_h = Path(self.tmp.name) / "head.fbx"
        cand_h.write_bytes(fake_fbx)
        cand_b = Path(self.tmp.name) / "body.fbx"
        cand_b.write_bytes(fake_fbx)

        rev = self.store.register_asset(
            "demo",
            "candidate_head_01",
            cand_h,
            source_meta={"provider": "tripo_web_cn", "provider_task_id": "web_tid_head_1"},
            expected_revision=1,
        )["revision"]
        rev = self.store.register_asset(
            "demo",
            "candidate_body_01",
            cand_b,
            source_meta={"provider": "tripo_cn", "provider_task_id": "api_tid_body_1"},
            expected_revision=rev,
        )["revision"]
        rev = self.store.select_candidates("demo", {"head": "candidate_head_01", "body": "candidate_body_01"}, expected_revision=rev)["revision"]

        # 1. Dry-run auto mode: head comes from tripo_web_cn -> chooses upload_file when targeting tripo_cn; legacy task without a download hash -> local upload.
        st_dh, b_dh = self._request_json(
            "/api/projects/demo/parts/segment",
            {"expected_revision": rev, "provider": "tripo_cn", "role": "head", "confirmed": False},
        )
        self.assertEqual(st_dh, 200)
        self.assertTrue(b_dh["dry_run"])
        self.assertEqual(b_dh["resolved_input_mode"], "upload_file")

        st_db, b_db = self._request_json(
            "/api/projects/demo/parts/segment",
            {"expected_revision": rev, "provider": "tripo_cn", "role": "body", "confirmed": False},
        )
        self.assertEqual(st_db, 200)
        self.assertEqual(b_db["resolved_input_mode"], "upload_file")
        self.assertIn("缺少原任务下载指纹", b_db["input_check"]["reason"])

        # 2. Agent workflow task bundle for tripo_web_cn
        st_web, b_web = self._request_json(
            "/api/projects/demo/parts/segment",
            {"expected_revision": rev, "provider": "tripo_web_cn", "role": "head", "confirmed": True},
        )
        self.assertEqual(st_web, 200)
        self.assertTrue(b_web["agent_workflow"])
        self.assertEqual(b_web["target_slot"], "parts_head_segmented")
        self.assertIn("web_tid_head_1", b_web["agent_instruction"])

        # 3. Confirmed segment API submit + jobs/sync auto-download -> parts_head_segmented.glb
        key_file = Path(self.tmp.name) / "tripo.txt"
        key_file.write_text("tsk_seg_test_key\n", encoding="utf-8")
        self.settings_store.save({"providers": {"tripo_cn": {"key_file": str(key_file)}}})

        fake_v3 = mock.MagicMock()
        fake_v3.upload_file.return_value = "file_tok_head"
        fake_v3.submit_segment.return_value = {"code": 0, "data": {"task_id": "seg_task_1"}}
        fake_v3.query_task.return_value = {
            "code": 0,
            "data": {"task_id": "seg_task_1", "status": "success", "progress": 100, "output": {"pbr_model": "https://cdn.example/seg_head.glb"}},
        }

        def _dl(url: str, dest: Path) -> Path:
            Path(dest).write_bytes(fake_glb)
            return Path(dest)

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("TRIPO_")}
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.TripoV3Client", return_value=fake_v3
        ) as cls_mock:
            cls_mock.download_file.side_effect = _dl
            st_sub, b_sub = self._request_json(
                "/api/projects/demo/parts/segment",
                {"expected_revision": rev, "provider": "tripo_cn", "role": "head", "confirmed": True,
                 "expected_input": b_dh["input_check"]},
            )
            self.assertEqual(st_sub, 200)
            self.assertEqual(b_sub["job"]["stage"], "segment")
            st_sync, b_sync = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": b_sub["job"]["job_id"], "auto_download": True}
            )
            self.assertEqual(st_sync, 200)
            self.assertEqual(b_sync["downloaded_slots"]["parts_head_segmented"], "parts/parts_head_segmented.glb")
            rev = b_sync["revision"]

        # 4. Upload segmented body GLB manually
        st_up, b_up = self._request_json(
            "/api/projects/demo/parts/upload",
            {
                "expected_revision": rev,
                "role": "body",
                "filename": "segmented_body.glb",
                "content_base64": base64.b64encode(fake_glb).decode("ascii"),
            },
        )
        self.assertEqual(st_up, 200)
        self.assertEqual(b_up["path"], "parts/parts_body_segmented.glb")
        rev = b_up["revision"]

        # 4b. Agent visual grouping task bundle (non-mutating)
        st_gb, b_gb = self._request_json(
            "/api/projects/demo/parts/group-bundle",
            {"notes": "猫尾归入 accessories"},
        )
        self.assertEqual(st_gb, 200)
        self.assertTrue(b_gb["agent_workflow"])
        self.assertEqual(b_gb["revision"], rev)
        self.assertIn("猫尾归入 accessories", b_gb["agent_instruction"])
        self.assertIn("groups-set --id demo", b_gb["agent_instruction"])
        self.assertIn(f"--expected-revision {rev}", b_gb["agent_instruction"])
        self.assertIn("rig_groups", b_gb["agent_instruction"])
        self.assertIn("left_sleeve", b_gb["agent_instruction"])
        self.assertIn("waist_chain 可标注 upper_body 或 lower_body", b_gb["agent_instruction"])
        self.assertIn("inspect-parts", b_gb["agent_instruction"])

        # 5. Export groups rejects head+body coordinate collision (400)
        st_col, b_col = self._confirmed_build(
            "/api/projects/demo/parts/export-groups",
            {
                "expected_revision": rev,
                "strict_coords": True,
                "texture_groups": {"accessories": {"parts": ["head__star_pin", "body__tail"]}},
                "physics_groups": {"fixed": {"parts": ["head__star_pin"]}, "swing_tail": {"parts": ["body__tail"]}},
            },
        )
        self.assertEqual(st_col, 400)
        self.assertIn("坐标系", b_col["error"])
        # Fetch latest rev after set_groups saved before collision guard
        _, p_cur = self._request_json("/api/projects/demo")
        rev = p_cur["project"]["revision"]

        # 6. Export groups succeeds with separated coords and flags >80k tri warning
        def _fake_blender_run(cmd, **kwargs):
            pdir = self.store.project_dir("demo")
            (pdir / "parts" / "group_head.glb").write_bytes(fake_glb)
            (pdir / "parts" / "group_upper_body.glb").write_bytes(fake_glb)
            (pdir / "work" / "parts_classified.blend").write_bytes(b"BLENDER")
            (pdir / "parts" / "groups.json").write_text(
                json.dumps(
                    {
                        "texture_groups": {
                            "head": {"parts": ["head__face"], "part_count": 1, "polygons": 12000, "vertices": 7000, "group_glb": "parts/group_head.glb"},
                            "upper_body": {"parts": ["body__coat"], "part_count": 1, "polygons": 92000, "vertices": 50000, "group_glb": "parts/group_upper_body.glb"},
                        },
                        "physics_groups": {"fixed": {"parts": ["head__face", "body__coat"], "part_count": 2}},
                    }
                ),
                encoding="utf-8",
            )
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_blender_run):
            st_exp, b_exp = self._confirmed_build(
                "/api/projects/demo/parts/export-groups",
                {
                    "expected_revision": rev,
                    "strict_coords": True,
                    "texture_groups": {
                        "head": {"parts": ["head__face"]},
                        "upper_body": {"parts": ["body__coat"]},
                    },
                    "physics_groups": {"fixed": {"parts": ["head__face", "body__coat"]}},
                },
            )
        self.assertEqual(st_exp, 200)
        self.assertEqual(len(b_exp["exported"]), 2)
        textures = b_exp["stage4_textures"]
        self.assertTrue(textures["classified_blend_exists"])
        self.assertTrue(textures["groups"]["upper_body"]["group_glb"]["exists"])
        self.assertTrue(any("80,000" in w for w in b_exp["warnings"]))
        self.assertEqual([g["group"] for g in b_exp["part_groups_exported"]], ["head", "upper_body"])

    def test_character_profile_view_prefs_and_part_nudges(self) -> None:
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        fake_glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        concept_fp = Path(self.tmp.name) / "concept.png"
        concept_fp.write_bytes(tiny_png)
        rev = self.store.register_asset("demo", "concept_three_view", concept_fp, expected_revision=1)["revision"]
        seg_h = Path(self.tmp.name) / "seg_h.glb"
        seg_h.write_bytes(fake_glb)
        rev = self.store.register_asset("demo", "parts_head_segmented", seg_h, expected_revision=rev)["revision"]

        # 1. View prefs validation & persistence
        st_bad_vp, _ = self._request_json("/api/projects/demo/view-prefs", {"model_yaw_deg": 45})
        self.assertEqual(st_bad_vp, 400)
        st_ok_vp, b_ok_vp = self._request_json("/api/projects/demo/view-prefs", {"model_yaw_deg": 90})
        self.assertEqual(st_ok_vp, 200)
        self.assertEqual(b_ok_vp["view_prefs"]["model_yaw_deg"], 90)
        _, p_get = self._request_json("/api/projects/demo")
        self.assertEqual(p_get["view_prefs"]["model_yaw_deg"], 90)
        self.assertEqual(p_get["project"]["revision"], rev)

        # 2. Extract bundle works and does not leak hardcoded Gemini-chan traits when empty
        st_eb, b_eb = self._request_json("/api/projects/demo/profile/extract-bundle", {})
        self.assertEqual(st_eb, 200)
        self.assertTrue(b_eb["agent_workflow"])
        self.assertIn("character_profile.json", b_eb["agent_instruction"])
        st_gb0, b_gb0 = self._request_json("/api/projects/demo/parts/group-bundle", {})
        self.assertEqual(st_gb0, 200)
        for legacy in ("丸子头", "星形饰品", "水手领", "猫尾", "百褶裙"):
            self.assertNotIn(legacy, b_gb0["agent_instruction"])

        # 3. Saving character profile dynamically injects traits into Stage 1 & Stage 3 bundles
        st_sp, b_sp = self._request_json(
            "/api/projects/demo/profile",
            {
                "summary": "Cyber-knight elf maiden with silver braids",
                "head_features": "Emerald eyes, twin silver braids, glowing visor clip",
                "body_features": "Cropped white capelet and armored pleated culottes",
                "style_notes": "Clean anime cel shading",
                "grouping_hints": {"accessories": "Twin capelet ribbons -> accessories"},
            },
        )
        self.assertEqual(st_sp, 200)
        self.assertEqual(b_sp["character_profile"]["summary"], "Cyber-knight elf maiden with silver braids")

        st_s1, b_s1 = self._request_json(
            "/api/projects/demo/images/generate",
            {
                "expected_revision": rev,
                "provider": "manual_web",
                "mode": "image_to_image",
                "target_slot": "head_front",
                "source_slots": ["concept_three_view"],
                "prompt": "front orthographic head",
                "confirmed": True,
            },
        )
        self.assertEqual(st_s1, 200)
        self.assertIn("Emerald eyes, twin silver braids", b_s1["agent_instruction"])

        st_gb1, b_gb1 = self._request_json("/api/projects/demo/parts/group-bundle", {})
        self.assertEqual(st_gb1, 200)
        self.assertIn("Cyber-knight elf maiden", b_gb1["agent_instruction"])
        self.assertIn("Twin capelet ribbons -> accessories", b_gb1["agent_instruction"])

        # Clearing profile restores pure generic templates
        st_clr, b_clr = self._request_json(
            "/api/projects/demo/profile",
            {"summary": "", "head_features": "", "body_features": "", "style_notes": "", "grouping_hints": {}},
        )
        self.assertEqual(st_clr, 200)
        self.assertEqual(b_clr["character_profile"], {})
        st_gb2, b_gb2 = self._request_json("/api/projects/demo/parts/group-bundle", {})
        self.assertNotIn("Cyber-knight elf maiden", b_gb2["agent_instruction"])

        # 4. Save groups & export groups preserve sanitized part_nudges
        st_sg, b_sg = self._request_json(
            "/api/projects/demo/groups",
            {
                "expected_revision": rev,
                "texture_groups": {"hair": {"parts": ["head__star"]}},
                "physics_groups": {"fixed": {"parts": ["head__star"]}},
                "part_nudges": {"head__star": [0.02, -0.01, 0.03], "head__zero": [0.0, 0.0, 0.0]},
            },
        )
        self.assertEqual(st_sg, 200)
        self.assertEqual(b_sg["groups"]["part_nudges"], {"head__star": [0.02, -0.01, 0.03]})

    def test_stage4_agent_uv_route_uses_current_imported_glb(self) -> None:
        pdir = self.store.project_dir("demo")
        glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        for group in ("head", "hair"):
            (pdir / "parts" / f"group_{group}.glb").write_bytes(glb)
        refs = pdir / "textures" / "refs"
        refs.mkdir()
        (refs / "ref_head_front.png").write_bytes(b"\x89PNG\r\n\x1a\n")
        job = self.store.record_job_submitted(
            "demo", "uv", "tripo_cn", "default", "old_uv_task", 1,
            {"group": "head", "target_slot": "uv_head_02"}, expected_revision=1,
        )
        src = Path(self.tmp.name) / "old.glb"
        src.write_bytes(glb)
        self.store.register_asset(
            "demo", "uv_head_02", src,
            source_meta={"provider": "tripo_cn", "provider_task_id": "old_uv_task"},
            expected_revision=2,
        )
        self.store.update_job("demo", job["job_id"], "success", expected_revision=3)
        status, imported = self._request_json("/api/projects/demo/textures/upload", {
            "expected_revision": 4, "group": "head", "kind": "uv_glb", "filename": "studio.glb",
            "content_base64": base64.b64encode(glb).decode("ascii"),
        })
        self.assertEqual(status, 200, imported)
        uv = imported["stage4_textures"]["groups"]["head"]["uv_glb"]
        self.assertEqual(uv["path"], "textures/uv_head_01.glb")
        self.assertEqual(uv["provider_task_id"], "")

        bundle_endpoint = "/api/projects/demo/textures/agent-bundle"
        for provider, site in (("tripo_web_cn", "studio.tripo3d.com"), ("tripo_web_global", "studio.tripo3d.ai")):
            with self.subTest(provider=provider):
                status, bundle = self._request_json(bundle_endpoint, {"uv_provider": provider})
                self.assertEqual(status, 200, bundle)
                self.assertEqual(bundle["pending_uv_groups"], ["hair"])
                instruction = bundle["agent_instruction"]
                self.assertIn(site, instruction)
                self.assertIn(f"`stage=texture`、`provider={provider.replace('tripo_web_', 'tripo_')}`", instruction)
                self.assertIn("parts/group_hair.glb", instruction)
                self.assertIn("上传 UV 结果", instruction)
                self.assertIn("require_uv=true", instruction)
                self.assertNotIn("stage=uv", instruction)
                self.assertNotIn("old_uv_task", instruction)
        status, official = self._request_json(bundle_endpoint, {"uv_provider": "tripo_global"})
        self.assertEqual(status, 200, official)
        self.assertIn("`stage=uv`、`provider=tripo_global`", official["agent_instruction"])
        self.assertIn("`stage=texture`、`provider=tripo_global`", official["agent_instruction"])
        self.settings_store.save({"defaults": {"model_provider": "tripo_web_global"}})
        status, bundle = self._request_json(bundle_endpoint, {})
        self.assertEqual(status, 200, bundle)
        self.assertEqual(bundle["uv_provider"], "tripo_global")
        self.assertIn("`stage=texture`、`provider=tripo_global`", bundle["agent_instruction"])
        status, bundle = self._request_json(bundle_endpoint, {"uv_provider": "tripo_cn"})
        self.assertEqual(status, 200, bundle)
        self.assertIn("`stage=texture`、`provider=tripo_cn`", bundle["agent_instruction"])
        status, _ = self._request_json(bundle_endpoint, {"uv_provider": "unknown"})
        self.assertEqual(status, 400)

        run_endpoint = "/api/projects/demo/textures/run-api"
        payload = {
            "expected_revision": imported["revision"], "provider": "tripo_cn",
            "group": "head", "stage": "texture", "reuse_uv": True, "require_uv": True,
        }
        status, preview = self._request_json(run_endpoint, payload)
        self.assertEqual(status, 200, preview)
        self.assertEqual(preview["resolved_input"], "textures/uv_head_01.glb")
        status, missing = self._request_json(run_endpoint, {**payload, "group": "hair", "confirmed": True})
        self.assertEqual(status, 400)
        self.assertIn("缺少已登记的 UV GLB", missing["error"])

        client = mock.MagicMock()
        client.upload_file.side_effect = ["imported_uv_token", "front_ref_token"]
        client.submit_texture.return_value = {"data": {"task_id": "new_texture"}}
        with mock.patch.dict(os.environ, {"TRIPO_CN_API_KEY": "test-key"}), mock.patch(
            "server.web_server.TripoV3Client", return_value=client,
        ):
            status, result = self._request_json(run_endpoint, {**payload, "confirmed": True})
        self.assertEqual(status, 200, result)
        self.assertEqual(client.upload_file.call_args_list[0].args[0], pdir / "textures" / "uv_head_01.glb")
        self.assertEqual(client.submit_texture.call_args.kwargs["input"], "imported_uv_token")

    def test_stage4_materials_guides_texture_api_and_assemble(self) -> None:
        tiny_png = b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR"
        fake_glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        pdir = self.store.project_dir("demo")
        (pdir / "parts").mkdir(parents=True, exist_ok=True)
        (pdir / "work").mkdir(parents=True, exist_ok=True)
        (pdir / "parts" / "group_head.glb").write_bytes(fake_glb)
        (pdir / "parts" / "group_upper_body.glb").write_bytes(fake_glb)
        (pdir / "work" / "parts_classified.blend").write_bytes(b"BLENDER")

        # 1. Save material styles (hybrid MToon + PBR) & clamp limits
        st_ms, b_ms = self._request_json(
            "/api/projects/demo/material-styles",
            {
                "preset": "hybrid_pbr_clothes",
                "groups": {
                    "head": {"mode": "mtoon_matte", "roughness": 0.9, "metallic": 0.0},
                    "upper_body": {"mode": "pbr_gloss", "roughness": 0.01, "metallic": 1.5},
                },
            },
        )
        self.assertEqual(st_ms, 200)
        self.assertEqual(b_ms["material_styles"]["groups"]["upper_body"]["roughness"], 0.04)
        self.assertEqual(b_ms["material_styles"]["groups"]["upper_body"]["metallic"], 1.0)

        # 2. Agent texture bundle (de-characterized, injects profile if saved)
        self._request_json(
            "/api/projects/demo/profile",
            {"summary": "Silver armored valkyrie", "head_features": "Gold visor", "body_features": "Chrome cuirass"},
        )
        st_tb, b_tb = self._request_json("/api/projects/demo/textures/agent-bundle", {})
        self.assertEqual(st_tb, 200)
        self.assertIn("Silver armored valkyrie", b_tb["agent_instruction"])
        self.assertNotIn("丸子头", b_tb["agent_instruction"])

        # 3. Upload ref_front + Dry-run & mocked UV / Texture API + jobs/sync
        st_up_ref, b_up_ref = self._request_json(
            "/api/projects/demo/textures/upload",
            {
                "expected_revision": 1,
                "group": "head",
                "kind": "ref_front",
                "filename": "head_bald.png",
                "content_base64": base64.b64encode(tiny_png).decode("ascii"),
            },
        )
        self.assertEqual(st_up_ref, 200)
        self.assertTrue(b_up_ref["stage4_textures"]["groups"]["head"]["ref_front"])

        st_dry, b_dry = self._request_json(
            "/api/projects/demo/textures/run-api",
            {"expected_revision": 1, "provider": "tripo_cn", "group": "head", "stage": "uv", "confirmed": False},
        )
        self.assertEqual(st_dry, 200)
        self.assertTrue(b_dry["dry_run"])
        self.assertEqual(b_dry["target_slot"], "uv_head_01")

        key_file = Path(self.tmp.name) / "tripo.txt"
        key_file.write_text("tsk_s4_test\n", encoding="utf-8")
        self.settings_store.save({"providers": {"tripo_cn": {"key_file": str(key_file)}}})

        fake_v3 = mock.MagicMock()
        fake_v3.upload_file.return_value = "tok_file"
        fake_v3.submit_uv.return_value = {"code": 0, "data": {"task_id": "uv_tid_1"}}
        fake_v3.submit_texture.return_value = {"code": 0, "data": {"task_id": "tex_tid_1"}}
        fake_v3.query_task.side_effect = [
            {"code": 0, "data": {"task_id": "uv_tid_1", "status": "success", "progress": 100, "output": {"model_url": "https://cdn.example/uv.glb"}}},
            {"code": 0, "data": {"task_id": "tex_tid_1", "status": "success", "progress": 100, "output": {"pbr_model": "https://cdn.example/tex.glb"}}},
        ]

        def _dl(url: str, dest: Path) -> Path:
            Path(dest).write_bytes(fake_glb)
            return Path(dest)

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("TRIPO_")}
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.TripoV3Client", return_value=fake_v3
        ) as cls_mock:
            cls_mock.download_file.side_effect = _dl
            st_uv, b_uv = self._request_json(
                "/api/projects/demo/textures/run-api",
                {"expected_revision": 1, "provider": "tripo_cn", "group": "head", "stage": "uv", "confirmed": True},
            )
            self.assertEqual(st_uv, 200)
            st_sync1, b_sync1 = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": b_uv["job"]["job_id"], "auto_download": True}
            )
            self.assertEqual(st_sync1, 200)
            self.assertEqual(b_sync1["downloaded_slots"]["uv_head_01"], "textures/uv_head_01.glb")

            st_tex, b_tex = self._request_json(
                "/api/projects/demo/textures/run-api",
                {"expected_revision": b_sync1["revision"], "provider": "tripo_cn", "group": "head", "stage": "texture", "confirmed": True},
            )
            self.assertEqual(st_tex, 200)
            # Verified UV task_id reuse!
            fake_v3.submit_texture.assert_called_once()
            self.assertEqual(fake_v3.submit_texture.call_args.kwargs["input"], "uv_tid_1")
            st_sync2, b_sync2 = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": b_tex["job"]["job_id"], "auto_download": True}
            )
            self.assertEqual(st_sync2, 200)
            self.assertEqual(b_sync2["downloaded_slots"]["texture_head_01"], "textures/texture_head_01.glb")
            rev = b_sync2["revision"]

        # Before assembly, newly registered texture_head_01 makes preview_stale=True
        st_pre, b_pre = self._request_json("/api/projects/demo")
        self.assertEqual(st_pre, 200)
        self.assertTrue(b_pre["stage4_textures"]["preview_stale"])

        # 4. Assemble endpoint (1 textured + 1 clay fallback)
        def _fake_asm_run(cmd, **kwargs):
            (pdir / "work" / "character.blend").write_bytes(b"BLENDER_CHAR")
            (pdir / "work" / "character_assembly_base.blend").write_bytes(b"BLENDER_BASE")
            (pdir / "work" / "preview_body.glb").write_bytes(fake_glb)
            (pdir / "work" / "preview_head.glb").write_bytes(fake_glb)
            (pdir / "work" / "assembly_params.json").write_text(json.dumps({"head_scale": 0.7}), encoding="utf-8")
            (pdir / "work" / "proportion_state.json").write_text(
                json.dumps({"pivot_three": [0, 1.3, 0], "metrics": {"heads_tall": 6.2}, "params": {"scale_mul": 1.0}}),
                encoding="utf-8",
            )
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_asm_run):
            st_asm, b_asm = self._confirmed_build(
                "/api/projects/demo/assemble",
                {"expected_revision": rev, "material_styles": b_ms["material_styles"]},
            )
        self.assertEqual(st_asm, 200)
        self.assertEqual(b_asm["textured_groups"], ["head"])
        self.assertEqual(b_asm["clay_fallback_groups"], ["upper_body"])
        self.assertFalse(b_asm["stage4_textures"]["preview_stale"])
        self.assertTrue(b_asm["files"]["body_glb"])
        self.assertTrue(b_asm["files"]["head_glb"])

        # 5. Agent visual proportion calibration bundle & 12-param apply
        st_pb, b_pb = self._request_json(
            "/api/projects/demo/proportion/agent-bundle",
            {"notes": "头略宽可稍微收窄"},
        )
        self.assertEqual(st_pb, 200)
        self.assertTrue(b_pb["agent_workflow"])
        for item in ("head_scale_width", "body_scale_mul", "头略宽可稍微收窄", "expected_revision",
                     "impact_token", "POST /api/projects/demo/proportion"):
            self.assertIn(item, b_pb["agent_instruction"])
        self.assertIn("Silver armored valkyrie", b_pb["agent_instruction"])

        captured_cmds = []

        def _fake_prop_apply(cmd, **kwargs):
            captured_cmds.append(list(cmd))
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_prop_apply):
            st_prop, b_prop = self._confirmed_build(
                "/api/projects/demo/proportion",
                {
                    "expected_revision": b_asm["revision"],
                    "scale_mul": 0.92,
                    "head_scale_width": 0.88,
                    "head_scale_depth": 0.95,
                    "head_scale_height": 1.02,
                    "body_scale_mul": 1.06,
                    "body_scale_width": 0.97,
                    "body_scale_depth": 1.01,
                    "body_scale_height": 1.04,
                    "offset_front_m": -0.015,
                    "offset_up_m": 0.004,
                    "offset_right_m": 0.002,
                    "pitch_deg": -2.5,
                },
            )
        self.assertEqual(st_prop, 200)
        self.assertTrue(captured_cmds)
        cmd_str = " ".join(captured_cmds[0])
        self.assertIn("--head-scale-width 0.88000", cmd_str)
        self.assertIn("--body-scale-mul 1.06000", cmd_str)
        self.assertIn("--body-scale-height 1.04000", cmd_str)

        # Saving proportion must NOT clear textured_groups / trigger false preview_stale
        st_post, b_post = self._request_json("/api/projects/demo")
        self.assertEqual(st_post, 200)
        self.assertFalse(b_post["stage4_textures"]["preview_stale"])

        # 6. Agent neck-fix bundle + CLI re-register without source_meta keeps preview_stale=False
        st_nf, b_nf = self._request_json(
            "/api/projects/demo/proportion/neck-fix-bundle",
            {"notes": "脖子正面有大约 1cm 小缝"},
        )
        self.assertEqual(st_nf, 200)
        self.assertTrue(b_nf["agent_workflow"])
        instruction = b_nf["agent_instruction"]
        for filename in ("work/character.blend", "work/character_assembly_base.blend", "work/proportion_state.json"):
            self.assertIn(filename, instruction)
        for anchor in ("Silver armored valkyrie", "Chrome cuirass", "脖子正面有大约 1cm 小缝",
                       f"rev {b_nf['revision']}", "docs/rework.md", "scratch/", "同机位", "返工副本"):
            self.assertIn(anchor, instruction)
        for command in ("--reset-params", "asset-register", "1.5–3.0 cm", "±25°"):
            self.assertNotIn(command, instruction)
        self.assertIn("覆盖本次修复", instruction)
        for unrelated in ("丸子头", "VRM 验收发布", "实拍特写"):
            self.assertNotIn(unrelated, instruction)

        self.store.register_asset(
            "demo", "work_character_blend", pdir / "work" / "character.blend", expected_revision=b_nf["revision"],
        )
        st_cli, b_cli = self._request_json("/api/projects/demo")
        self.assertEqual(st_cli, 200)
        self.assertFalse(b_cli["stage4_textures"]["preview_stale"])

    def test_inspect_rig_requires_revision_and_has_local_task(self):
        route = "/api/projects/demo/rig/"
        self.assertEqual(self._request_json(route + "inspect", {})[0], 400)
        self.assertEqual(self._request_json(route + "inspect", {"expected_revision": 0})[0], 409)
        status, result = self._request_json(route + "agent-bundle", {"inspection_only": True})
        self.assertEqual(status, 200)
        instruction = result["agent_instruction"]
        self.assertIn("rig_input_meta.json", instruction)
        self.assertNotIn("inspect-rig --id", instruction)
        self.assertNotIn("rig/run-api", instruction)
        self.assertNotIn("rig/build-vrm", instruction)
        self.assertIn("rig_diagnostics.json", instruction)
        self.assertIn("--corrections", instruction)
        self.assertNotIn("springs_and_vrm.py", instruction)

    def test_stage5_rig_and_stage6_expressions_pipeline(self) -> None:
        fake_glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        pdir = self.store.project_dir("demo")
        (pdir / "work").mkdir(parents=True, exist_ok=True)
        (pdir / "exports").mkdir(parents=True, exist_ok=True)
        (pdir / "work" / "character.blend").write_bytes(b"BLENDER_CHAR")

        self._request_json(
            "/api/projects/demo/profile",
            {"summary": "Silver armored valkyrie", "head_features": "Gold visor", "body_features": "Chrome cuirass"},
        )

        # 1. GET project includes stage56_vrm status
        st_get, b_get = self._request_json("/api/projects/demo")
        self.assertEqual(st_get, 200)
        self.assertTrue(b_get["stage56_vrm"]["character_blend_exists"])
        self.assertFalse(b_get["stage56_vrm"]["rig_input_glb_exists"])

        # 2. Export hairless rig input (mocked Blender)
        def _fake_export_rig_input(cmd, **kwargs):
            (pdir / "work" / "rig_input_hairless.glb").write_bytes(fake_glb)
            (pdir / "work" / "rig_input_meta.json").write_text(json.dumps({"target_bbox": [1, 1, 1]}), encoding="utf-8")
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_export_rig_input):
            st_exp, b_exp = self._request_json("/api/projects/demo/rig/export-input", {"expected_revision": b_get["project"]["revision"]})
        self.assertEqual(st_exp, 200)
        self.assertTrue(b_exp["stage56_vrm"]["rig_input_glb_exists"])

        # 3. Rig Agent bundle (de-characterized, injects profile)
        st_rb, b_rb = self._request_json("/api/projects/demo/rig/agent-bundle", {"notes": "注意长发摆动"})
        self.assertEqual(st_rb, 200)
        self.assertTrue(b_rb["agent_workflow"])
        self.assertIn("Silver armored valkyrie", b_rb["agent_instruction"])
        for term in ("rig/export-input", "rig/run-api", "confirmed=false", "confirmed=true", "provider_task_id",
                     "expected_revision", "impact_token", "rig/build-vrm", "docs/rework.md", "静止左右横拖"):
            self.assertIn(term, b_rb["agent_instruction"])
        self.assertNotIn("--background", b_rb["agent_instruction"])
        self.assertIn("注意长发摆动", b_rb["agent_instruction"])
        self.assertNotIn("丸子头", b_rb["agent_instruction"])

        # 4. Rig Safe Dry-Run + API submit + jobs/sync FBX download
        st_rd, b_rd = self._request_json(
            "/api/projects/demo/rig/run-api",
            {"expected_revision": b_get["project"]["revision"], "provider": "tripo_cn", "confirmed": False},
        )
        self.assertEqual(st_rd, 200)
        self.assertTrue(b_rd["dry_run"])
        self.assertEqual(b_rd["target_slot"], "rig_tripo_vrm")

        key_file = Path(self.tmp.name) / "tripo_rig.txt"
        key_file.write_text("tsk_rig_test\n", encoding="utf-8")
        self.settings_store.save({"providers": {"tripo_cn": {"key_file": str(key_file)}}})

        fake_v3 = mock.MagicMock()
        fake_v3.upload_file.return_value = "tok_rig"
        fake_v3.submit_rig.return_value = {"code": 0, "data": {"task_id": "rig_tid_1"}}
        fake_v3.query_task.return_value = {
            "code": 0,
            "data": {"task_id": "rig_tid_1", "status": "success", "progress": 100, "output": {"fbx_url": "https://cdn.example/rig.fbx"}},
        }

        def _dl_fbx(url: str, dest: Path) -> Path:
            Path(dest).write_bytes(b"Kaydara FBX binary  ")
            return Path(dest)

        clean_env = {k: v for k, v in os.environ.items() if not k.startswith("TRIPO_")}
        with mock.patch.dict(os.environ, clean_env, clear=True), mock.patch(
            "server.web_server.TripoV3Client", return_value=fake_v3
        ) as cls_mock:
            cls_mock.download_file.side_effect = _dl_fbx
            st_ra, b_ra = self._request_json(
                "/api/projects/demo/rig/run-api",
                {"expected_revision": b_get["project"]["revision"], "provider": "tripo_cn", "confirmed": True},
            )
            self.assertEqual(st_ra, 200)
            fake_v3.submit_rig.assert_called_once()
            st_rs, b_rs = self._request_json(
                "/api/projects/demo/jobs/sync", {"job_id": b_ra["job"]["job_id"], "auto_download": True}
            )
            self.assertEqual(st_rs, 200)
            self.assertEqual(b_rs["downloaded_slots"]["rig_tripo_vrm"], "work/rig_tripo_vrm.fbx")
            rev = b_rs["revision"]

        # 5. Manual FBX upload + build-vrm (mocked Blender transfer + springs_and_vrm)
        st_up, b_up = self._request_json(
            "/api/projects/demo/rig/upload-fbx",
            {
                "expected_revision": rev,
                "filename": "custom_rig.fbx",
                "content_base64": base64.b64encode(b"Kaydara FBX manual").decode("ascii"),
            },
        )
        self.assertEqual(st_up, 200)
        self.assertEqual(b_up["path"], "work/rig_tripo_vrm.fbx")
        rev = b_up["revision"]

        rig_cmds = []

        def _fake_build_vrm(cmd, **kwargs):
            rig_cmds.append(list(cmd))
            if "rig_and_weight.py" in " ".join(cmd):
                (pdir / "work" / "character_rigged.blend").write_bytes(b"BLENDER_RIGGED")
                (pdir / "work" / "rig_weight_report.json").write_text(json.dumps({"unweighted": 0}), encoding="utf-8")
            elif "springs_and_vrm.py" in " ".join(cmd):
                (pdir / "work" / "character_vrm_ready.blend").write_bytes(b"BLENDER_VRM_READY")
                (pdir / "exports" / "avatar_preview.vrm").write_bytes(fake_glb)
                (pdir / "work" / "springs.json").write_text(json.dumps({"springs": []}), encoding="utf-8")
                (pdir / "work" / "vrm_preview_check.json").write_text(
                    json.dumps({"humanoid_bone_count": 52, "bound_expression_count": 0}), encoding="utf-8"
                )
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_build_vrm):
            st_bv, b_bv = self._confirmed_build("/api/projects/demo/rig/build-vrm", {"expected_revision": rev})
        self.assertEqual(st_bv, 200)
        self.assertEqual(len(rig_cmds), 2)
        self.assertTrue(b_bv["stage56_vrm"]["vrm_ready_blend_exists"])
        self.assertTrue(b_bv["stage56_vrm"]["preview_vrm_exists"])
        self.assertIn("Demo Avatar (Preview)", " ".join(rig_cmds[1]))
        rev = b_bv["revision"]

        # 6. Expressions Agent bundle & local build (creates pre_expressions backup!)
        st_eb, b_eb = self._request_json("/api/projects/demo/expressions/agent-bundle", {"notes": "微笑自然一点"})
        self.assertEqual(st_eb, 200)
        instruction = b_eb["agent_instruction"]
        self.assertEqual(b_eb["revision"], rev)
        for anchor in (
            "projects/demo/work/character_vrm_ready.blend", "projects/demo/exports/avatar_preview.vrm",
            ".agents/skills/vrm-facial-expressions/SKILL.md", "Gold visor", "微笑自然一点",
            "首次制作", "局部返工", "同版 VRM", "跳过全量生成", "13 个预设绑定",
            "独立验收", "docs/expression-review.md", "agent_review.mjs self", "不继承上下文",
            "封存第一印象", "不得转发本任务包", "原评审定向复验", "关键项未验证", "审美偏差",
            "expression-style.md", "眼窝线", "刘海", "嘴角", "眨眼滑杆", "结构性错误", "原有缺陷", "复验", "验收通过后登记",
            "表情结构检查", "面部参照", "鼻尖", "分件着色", "原材质", "眼线测量", "采样落点", "原件对照", "同位分层", "侧脸轮廓", "原貌轮廓", "闭眼与眼角", "睁眼对照", "眼线走势", "肤色连续性",
            "睁眼、眨眼和笑眼", "自问", "静止唇缝", "口腔明暗", "远侧下眼睑", "眼睑截断眼线",
            "四个对角极限", "完全睁眼", "半眨眼", "虹膜", "眼睑", "眼白", "回正",
            "work_character_vrm_ready", "export_avatar_preview", "--expected-revision",
        ):
            self.assertIn(anchor, instruction)
        # The brief is shared by first builds and local edits. Keep runnable recipes in the skill.
        self.assertNotIn("--python", instruction)
        self.assertNotIn("--migrate-legacy-eyeliner", instruction)

        def _fake_expr_build(cmd, **kwargs):
            Path(cmd[cmd.index("--blend") + 1]).write_bytes(b"BLENDER_EXPRESSIONS")
            Path(cmd[cmd.index("--out-vrm-check-json") + 1]).write_text(
                json.dumps({"humanoid_bone_count": 52, "bound_expression_count": 13}), encoding="utf-8"
            )
            Path(cmd[cmd.index("--out-vrm") + 1]).write_bytes(fake_glb)
            Path(cmd[cmd.index("--out-qa-image") + 1]).write_bytes(b"QA")
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_expr_build):
            st_ex, b_ex = self._confirmed_build("/api/projects/demo/expressions/build", {"expected_revision": rev})
        self.assertEqual(st_ex, 200)
        self.assertEqual((pdir / "work" / "character_vrm_pre_expressions.blend").read_bytes(), b"BLENDER_VRM_READY")
        self.assertEqual((pdir / "work" / "character_vrm_ready.blend").read_bytes(), b"BLENDER_EXPRESSIONS")
        self.assertTrue(b_ex["stage56_vrm"]["pre_expressions_backup_exists"])
        self.assertEqual(b_ex["stage56_vrm"]["vrm_check"]["bound_expression_count"], 13)
        self.assertEqual(b_ex["stage56_vrm"]["vrm_check"]["vrm_path"], str(pdir / "exports" / "avatar_preview.vrm"))

    def test_failed_expression_build_preserves_project_and_preview(self) -> None:
        pdir = self.store.project_dir("demo")
        ready = pdir / "work" / "character_vrm_ready.blend"
        backup = pdir / "work" / "character_vrm_pre_expressions.blend"
        preview = pdir / "exports" / "avatar_preview.vrm"
        ready.write_bytes(b"refined eyelids")
        preview.write_bytes(b"previous VRM")
        (pdir / "work" / "vrm_preview_check.json").write_text('{"bound_expression_count": 13}')
        (pdir / "work" / "expressions_13_grid.png").write_bytes(b"previous QA")
        project = self.store.register_asset("demo", "work_character_vrm_ready", ready, expected_revision=1)
        project = self.store.register_asset("demo", "export_avatar_preview", preview, expected_revision=project["revision"])

        def snapshot():
            return {p.relative_to(pdir): p.read_bytes() for p in pdir.rglob("*") if p.is_file() and ".history" not in p.parts}

        for failure in ("first build", "rebuild", "missing VRM", "missing report"):
            with self.subTest(failure=failure):
                if failure != "first build":
                    backup.write_bytes(b"before expressions")
                before = snapshot()

                def fail_build(cmd, **kwargs):
                    blend = Path(cmd[cmd.index("--blend") + 1])
                    self.assertEqual(blend.read_bytes(), backup.read_bytes() if backup.exists() else ready.read_bytes())
                    blend.write_bytes(b"partial edits")
                    if failure != "missing VRM":
                        Path(cmd[cmd.index("--out-vrm") + 1]).write_bytes(b"new VRM")
                    if failure != "missing report":
                        Path(cmd[cmd.index("--out-vrm-check-json") + 1]).write_text("{}")
                    return mock.Mock(returncode=int(failure in ("first build", "rebuild")), stdout="", stderr="failed")

                with mock.patch("server.web_server.subprocess.run", side_effect=fail_build) as run:
                    status, _ = self._confirmed_build(
                        "/api/projects/demo/expressions/build", {"expected_revision": project["revision"]}
                    )
                self.assertEqual(status, 500)
                cmd = run.call_args.args[0]
                self.assertEqual(cmd[cmd.index("--python") - 2:cmd.index("--python")], ["--python-exit-code", "1"])
                self.assertEqual(self.store.get_project("demo"), project)
                self.assertEqual(snapshot(), before)
                self.assertTrue(list((pdir / ".history/snapshots").glob("*.json")))

    def test_project_preview_routes_to_newer_registered_vrm(self) -> None:
        pdir = self.store.project_dir("demo")
        preview = pdir / "exports" / "avatar_preview.vrm"
        preview.write_bytes(b"previous VRM")
        os.utime(preview, (1_700_000_000, 1_700_000_000))
        candidate = Path(self.tmp.name) / "eyelid-polish.vrm"
        candidate.write_bytes(b"accepted candidate")
        registered = self.store.register_asset("demo", "export_avatar_preview", candidate, expected_revision=1)

        status, payload = self._request_json("/api/projects/demo")
        self.assertEqual(status, 200)
        rel = registered["assets"]["export_avatar_preview"]["path"]
        self.assertEqual(payload["files"]["vrm_filename"], Path(rel).name)
        self.assertEqual(payload["files"]["vrm_preview"], f"/api/projects/demo/files/{rel}")
        with urllib.request.urlopen(f"http://127.0.0.1:{self.port}{payload['files']['vrm_preview']}") as resp:
            self.assertEqual(resp.read(), candidate.read_bytes())

    def test_material_groups_and_non_destructive_reapply(self) -> None:
        fake_glb = b"glTF\x02\x00\x00\x00\x10\x00\x00\x00JSON{}"
        pdir = self.store.project_dir("demo")
        (pdir / "work").mkdir(parents=True, exist_ok=True)
        (pdir / "exports").mkdir(parents=True, exist_ok=True)
        (pdir / "textures").mkdir(parents=True, exist_ok=True)

        # 1. Save 3-dimensional groups including 9-group material_groups
        st_grp, b_grp = self._request_json(
            "/api/projects/demo/groups",
            {
                "expected_revision": 1,
                "texture_groups": {
                    "head": {"parts": ["head__face"], "part_count": 1},
                    "upper_body": {"parts": ["body__sweater", "body__arm", "body__ribbon"], "part_count": 3},
                },
                "material_groups": {
                    "head": {"parts": ["head__face"], "part_count": 1},
                    "upper_clothes": {"parts": ["body__sweater"], "part_count": 1},
                    "upper_skin": {"parts": ["body__arm"], "part_count": 1},
                    "upper_accessories": {"parts": ["body__ribbon"], "part_count": 1},
                },
                "physics_groups": {"fixed": {"parts": ["head__face", "body__sweater", "body__arm", "body__ribbon"], "part_count": 4}},
            },
        )
        self.assertEqual(st_grp, 200)
        self.assertIn("upper_skin", b_grp["groups"]["material_groups"])
        rev = b_grp["revision"]

        # 2. Save 9-group material_styles & verify legacy upper_body fallback
        st_ms, b_ms = self._request_json(
            "/api/projects/demo/material-styles",
            {
                "preset": "hybrid_pbr_clothes",
                "groups": {
                    "head": {"mode": "mtoon_matte", "roughness": 0.9, "metallic": 0.0},
                    "upper_clothes": {"mode": "pbr_gloss", "roughness": 0.34, "metallic": 0.06},
                    "upper_skin": {"mode": "mtoon_matte", "roughness": 0.9, "metallic": 0.0},
                    "upper_accessories": {"mode": "pbr_gloss", "roughness": 0.16, "metallic": 0.85},
                },
            },
        )
        self.assertEqual(st_ms, 200)
        self.assertEqual(b_ms["material_styles"]["groups"]["upper_skin"]["mode"], "mtoon_matte")
        self.assertEqual(b_ms["material_styles"]["groups"]["upper_accessories"]["metallic"], 0.85)
        self.assertIn("lower_skin", b_ms["material_styles"]["groups"])

        # Legacy upper_body -> upper_clothes mirroring when split key is absent
        (pdir / "work" / "material_styles.json").write_text(
            json.dumps({"preset": "custom", "groups": {"upper_body": {"mode": "pbr_gloss", "roughness": 0.25, "metallic": 0.4}}}),
            encoding="utf-8",
        )
        st_get, b_get = self._request_json("/api/projects/demo")
        self.assertEqual(st_get, 200)
        self.assertEqual(b_get["material_styles"]["groups"]["upper_clothes"]["mode"], "pbr_gloss")
        self.assertEqual(b_get["material_styles"]["groups"]["upper_skin"]["mode"], "mtoon_matte")

        # 3. Non-destructive reapply onto character.blend + character_vrm_ready.blend
        (pdir / "work" / "character.blend").write_bytes(b"BLENDER_CHAR")
        (pdir / "work" / "character_assembly_base.blend").write_bytes(b"BLENDER_BASE")
        (pdir / "work" / "character_vrm_ready.blend").write_bytes(b"BLENDER_VRM_READY")
        rel_vrm = pdir / "exports" / "avatar.vrm"
        rel_vrm.write_bytes(fake_glb)
        os.utime(rel_vrm, (1_700_000_000, 1_700_000_000))

        cmds = []

        def _fake_reapply(cmd, **kwargs):
            cmds.append(list(cmd))
            s = " ".join(cmd)
            if "reapply_materials.py" in s and "--out-vrm" in cmd:
                prev_vrm = pdir / "exports" / "avatar_preview.vrm"
                prev_vrm.write_bytes(fake_glb)
                os.utime(prev_vrm, (1_700_000_100, 1_700_000_100))
                (pdir / "work" / "vrm_preview_check.json").write_text(
                    json.dumps({"humanoid_bone_count": 52, "bound_expression_count": 13}), encoding="utf-8"
                )
            elif "apply_proportion.py" in s:
                (pdir / "work" / "preview_body.glb").write_bytes(fake_glb)
                (pdir / "work" / "preview_head.glb").write_bytes(fake_glb)
            return mock.MagicMock(returncode=0, stdout="ok", stderr="")

        with mock.patch("server.web_server.subprocess.run", side_effect=_fake_reapply):
            st_re, b_re = self._confirmed_build(
                "/api/projects/demo/materials/reapply",
                {
                    "expected_revision": rev,
                    "target": "both",
                    "material_styles": b_ms["material_styles"],
                },
            )
        self.assertEqual(st_re, 200)
        self.assertEqual(b_re["updated_targets"], ["character", "vrm"])
        self.assertEqual(len(cmds), 4)  # character.blend + base.blend + export-preview + vrm_ready.blend
        self.assertNotIn("--overwrite-base", " ".join(cmds[2]))
        self.assertIn("--groups-json", " ".join(cmds[3]))
        self.assertIn("--out-vrm", " ".join(cmds[3]))
        # Newer avatar_preview.vrm takes preview precedence over older avatar.vrm after hot-swap
        self.assertEqual(b_re["files"]["vrm_filename"], "avatar_preview.vrm")
        self.assertTrue(b_re["stage4_textures"]["vrm_ready_blend_exists"])

    def test_create_project_default_provider_and_release_meta_draft(self) -> None:
        # 1. Create project without default_provider -> falls back to settings default ("tripo_web_cn")
        self.settings_store.save({"defaults": {"model_provider": "tripo_web_cn"}})
        st_cr, b_cr = self._request_json(
            "/api/projects",
            {"id": "gemini-chan", "name": "Gemini酱"},
        )
        self.assertEqual(st_cr, 201)
        self.assertEqual(b_cr["project"]["default_provider"], "tripo_web_cn")

        # 2. Save draft release_meta (even with empty authors) -> persisted and returned on GET
        st_rm, b_rm = self._request_json(
            "/api/projects/gemini-chan/release-meta",
            {
                "name": "Gemini酱",
                "version": "1.0.0",
                "authors": "",
                "other_license_url": "https://creativecommons.org/licenses/by-nc-sa/4.0/",
                "third_party_licenses": "CC BY-NC-SA 4.0",
            },
        )
        self.assertEqual(st_rm, 200)
        self.assertEqual(b_rm["release_meta"]["name"], "Gemini酱")
        self.assertEqual(b_rm["release_meta"]["authors"], [])
        self.assertEqual(
            b_rm["release_meta"]["other_license_url"],
            "https://creativecommons.org/licenses/by-nc-sa/4.0/",
        )
        st_get, b_get = self._request_json("/api/projects/gemini-chan")
        self.assertEqual(st_get, 200)
        self.assertEqual(b_get["release_meta"]["third_party_licenses"], "CC BY-NC-SA 4.0")


if __name__ == "__main__":
    unittest.main()
