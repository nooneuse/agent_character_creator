# SPDX-License-Identifier: Apache-2.0
"""Contracts at the Web Studio HTTP boundary."""

import json
import os
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import Mock, patch

from server.http_api import routes
from server.project_store import ProjectStore
from server.services import InvalidInput
from server.settings_store import SettingsStore
from server.web_server import ReusableThreadingServer, StudioHandler


class TestRouteTable(unittest.TestCase):
    def test_registered_endpoints(self):
        self.assertEqual(set(routes.GET_ROUTES), {"/api/projects", "/api/settings", "/api/providers/status"})
        self.assertEqual(set(routes.PROJECT_GET_ROUTES), {(), ("candidates", "export-views"), ("files", "*")})
        self.assertEqual({"/".join(parts) for parts in routes.POST_ROUTES}, {
            "api/projects", "api/settings", "api/settings/import-key-file", "api/settings/clear-key",
        })
        self.assertEqual(set(routes.PROJECT_POST_ROUTES), {
            "approvals", "history", "notebook", "poses", "review", "impact", "rework", "proportion", "proportion/inspection", "proportion/agent-bundle", "proportion/neck-fix-bundle", "export-release",
            "release-meta", "release-textures", "ref-review", "ref-prompts", "profile/extract-bundle", "profile",
            "view-prefs", "assets/upload", "images/mirror", "images/generate", "candidates/select",
            "candidates/inspect", "candidates/agent-bundle", "candidates/generate", "candidates/batch-upload", "candidates/delete", "groups",
            "parts/prepare", "parts/compare", "parts/agent-bundle", "parts/segment", "parts/upload", "parts/group-bundle", "parts/export-groups",
            "textures/advice", "textures/batches", "textures/inspect", "textures/guides", "textures/agent-bundle", "textures/run-api", "textures/upload",
            "material-styles", "materials/reapply", "assemble", "rig/export-input", "rig/agent-bundle",
            "rig/run-api", "rig/upload-fbx", "rig/plan", "rig/inspect", "rig/skirt-weights", "rig/skirt-dynamics", "rig/build-vrm", "expressions/agent-bundle",
            "expressions/build", "provider", "jobs/submit", "jobs/sync",
        })
        for route in routes.PROJECT_POST_ROUTES.values():
            self.assertTrue(callable(getattr(StudioHandler, route.method)))

    def test_request_body_limits(self):
        default_limit = 40 * 1024 * 1024
        upload_limit = 120 * 1024 * 1024
        large_uploads = {"candidates/batch-upload", "parts/prepare", "parts/upload", "textures/upload", "rig/upload-fbx"}
        for route in routes.POST_ROUTES.values():
            self.assertEqual(route.body_limit, default_limit)
        for suffix, route in routes.PROJECT_POST_ROUTES.items():
            expected = upload_limit if suffix in large_uploads else default_limit
            self.assertEqual(route.body_limit, 65536 if suffix == "approvals" else expected, suffix)

        # Stub the input stream so a read at the exact limit needs only a two-byte JSON fixture.
        for path, limit in (("/api/settings", default_limit), ("/api/projects/demo/parts/upload", upload_limit)):
            for length in (limit, limit + 1):
                with self.subTest(path=path, length=length):
                    handler = object.__new__(StudioHandler)
                    handler.path = path
                    handler.headers = {"Content-Length": str(length)}
                    handler.rfile = Mock()
                    handler.rfile.read.return_value = b"[]"
                    handler._send_json = Mock()
                    handler.do_POST()
                    if length == limit:
                        handler.rfile.read.assert_called_once_with(length)
                        handler._send_json.assert_called_once_with(400, {"error": "JSON body must be an object"})
                    else:
                        handler.rfile.read.assert_not_called()
                        handler._send_json.assert_called_once_with(400, {"error": "Invalid request body length"})


class TestHTTPBoundary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        store = ProjectStore(self.root / "projects")
        store.create_project("demo")
        self.project_dir = store.project_dir("demo")
        self.server = ReusableThreadingServer(
            ("127.0.0.1", 0), StudioHandler, store, "original-blender", SettingsStore(self.root / "config.json"),
        )
        self.addCleanup(self.server.server_close)
        thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join)
        self.addCleanup(self.server.shutdown)

    def request(self, method, path, body=None):
        conn = HTTPConnection(*self.server.server_address, timeout=5)
        try:
            conn.request(method, path, body=body, headers={"Content-Type": "application/json"})
            response = conn.getresponse()
            return response.status, response.headers, response.read()
        finally:
            conn.close()

    def test_review_preferences_and_expression_handoff(self):
        def post(route, **fields):
            status, _, raw = self.request("POST", "/api/projects/demo/" + route,
                                          json.dumps(dict(expected_revision=1, **fields)).encode())
            self.assertEqual(status, 200, raw)
            return json.loads(raw)

        rig = post("rig/agent-bundle")
        self.assertEqual(rig["review"]["mode"], "fine")
        self.assertEqual(rig["review"]["method"], "independent")
        self.assertIn("hostForm", rig["agent_instruction"])
        self.assertEqual(rig["review"]["rigArt"], {"extraLimit": 2})
        trial = post("rig/agent-bundle", trial=True, rig_art_extra_limit=0)
        self.assertNotIn("review", trial)
        self.assertIn("extraLimit=0", trial["agent_instruction"])
        larger = post("rig/agent-bundle", rig_art_extra_limit=5)
        self.assertEqual(larger["review"]["rigArt"], {"extraLimit": 5})
        self.assertEqual(larger["review"]["key"], rig["review"]["key"])
        current = post("review", action="status", key=rig["review"]["key"])
        self.assertEqual(current["review"]["rigArt"], {"extraLimit": 5})
        self.assertIn("extraLimit=5", larger["agent_instruction"])
        self.assertNotIn("rigArt", post("review", action="plan", task="rig")["review"])
        default = post("review", action="plan", task="rig")["review"]
        separate = post("review", action="plan", task="rig", new_group=True)["review"]
        self.assertNotEqual(default["key"], separate["key"])
        self.assertEqual(separate, post("review", action="plan", task="rig", key=separate["key"])["review"])
        post("review", action="save", preference_version=0, mode="quick", rig_mode="standard")
        self.assertEqual(post("rig/agent-bundle")["review"]["method"], "self")
        self.assertEqual(post("rig/agent-bundle", review_mode="fine")["review"]["method"], "independent")
        from server.test_expression_art import confirmed_art
        confirmed_art(self.server.store.project_dir("demo"))
        route = "expressions/agent-bundle"
        result = post(route, method="independent")
        self.assertEqual(result["review"]["method"], "self")
        self.assertNotIn("独立验收", result["agent_instruction"])
        self.assertIn("眼线测量", result["agent_instruction"])
        once = post(route, review_mode="standard")
        self.assertIn("独立验收", once["agent_instruction"])
        self.assertEqual(once["review"]["source"], "once")
        self.assertEqual(result["review"], post(route)["review"])
        self.assertEqual(post("review", action="get")["preference_version"], 1)
        self.assertNotIn("review", post("rig/agent-bundle", inspection_only=True))

    def test_segment_handoff_only_includes_cloud_approval_on_cloud_routes(self):
        store = self.server.store
        model = self.root / "head.fbx"
        model.write_bytes(b"demo")
        store.register_asset("demo", "candidate_head_01", model, expected_revision=1)
        store.select_candidates("demo", {"head": "candidate_head_01"}, expected_revision=2)

        def post(provider, **options):
            payload = dict(provider=provider, role="head", expected_revision=3, **options)
            status, _, raw = self.request("POST", "/api/projects/demo/parts/agent-bundle", json.dumps(payload).encode())
            return status, json.loads(raw)

        with patch("server.services.approvals.agent_note", return_value="STAGE GRANT") as note, \
             patch("server.services.notebook.brief", return_value="PROJECT NOTE"), \
             patch("server.services.jobs.ProviderJobs.client") as client:
            status, reply = post("agent_local")
            self.assertEqual(status, 200)
            self.assertIn("PROJECT NOTE", reply["agent_instruction"])
            note.assert_not_called()
            for channel in ("tripo_web_global", "tripo_cn"):
                status, reply = post(channel)
                self.assertEqual(status, 200)
                self.assertTrue(reply["agent_instruction"].startswith("STAGE GRANT"))
                self.assertEqual(note.call_args.args[1], "groups")
                self.assertEqual(post(channel, confirmed=True)[0], 400)
            client.assert_not_called()
        self.assertEqual(store.get_project("demo")["revision"], 3)

    def test_candidate_handoff_is_separate_from_submission_and_uses_stage_notes(self):
        (self.project_dir / "images/head_front.png").touch()
        def post(route, **fields):
            payload = dict(provider="tripo_cn", role="head", expected_revision=1, **fields)
            status, _, raw = self.request("POST", "/api/projects/demo/" + route, json.dumps(payload).encode())
            return status, json.loads(raw)

        with patch("server.services.approvals.agent_note", return_value="STAGE GRANT") as note, \
             patch("server.services.notebook.brief", return_value="PROJECT NOTE"), \
             patch("server.services.jobs.ProviderJobs.client") as client:
            status, reply = post("candidates/agent-bundle")
            self.assertEqual(status, 200)
            self.assertTrue(reply["agent_instruction"].startswith("STAGE GRANT"))
            self.assertIn("PROJECT NOTE", reply["agent_instruction"])
            self.assertEqual(note.call_args.args[1], "candidates")
            self.assertEqual(post("candidates/agent-bundle", confirmed=True)[0], 400)
            with patch("server.services.approvals.check_direct", side_effect=InvalidInput("active")):
                self.assertEqual(post("candidates/generate")[1]["direct_blocked"], "active")
                self.assertEqual(post("candidates/generate", confirmed=True)[0], 400)
            client.assert_not_called()

    def test_candidate_default_saves_operator_and_channel_together(self):
        def save(provider, **extra):
            payload = dict(provider=provider, expected_revision=1, **extra)
            status, _, raw = self.request("POST", "/api/projects/demo/provider", json.dumps(payload).encode())
            return status, json.loads(raw)
        self.assertEqual(save("tripo_web_global", candidate_mode="studio")[0], 400)
        self.assertEqual(save("tripo_cn", candidate_mode="invalid")[0], 400)
        status, saved = save("tripo_global", candidate_mode="agent")
        self.assertEqual(status, 200)
        self.assertEqual(saved["candidate_mode"], "agent")
        self.assertEqual(save("tripo_cn")[0], 409)
        project = json.loads(self.request("GET", "/api/projects/demo")[2])["project"]
        self.assertEqual((project["default_provider"], project["candidate_mode"]), ("tripo_global", "agent"))

    def test_unknown_routes_and_missing_project(self):
        for method, path in (
            ("GET", "/api/unknown"), ("POST", "/api/projects/demo/unknown"),
            ("GET", "/api/settings/"), ("GET", "/api/projects/demo/files"),
        ):
            with self.subTest(method=method, path=path):
                # The unknown POST must return 404 even with malformed JSON.
                status, _, raw = self.request(method, path + "?v=1", b"{" if method == "POST" else None)
                self.assertEqual(status, 404)
                self.assertEqual(json.loads(raw), {"error": f"Unknown route: {path}"})

        status, _, detail = self.request("GET", "/api/projects/missing")
        self.assertEqual(status, 404)
        self.assertIn("Project 'missing' not found", json.loads(detail)["error"])
        status, _, proportion = self.request("POST", "/api/projects/missing/proportion", b"{}")
        self.assertEqual(status, 400)
        self.assertEqual(json.loads(proportion), json.loads(detail))

    def test_texture_advice_has_no_write_or_approval_side_effects(self):
        self.server.store.set_groups("demo", {"head": {"parts": ["face", "ears"]}}, {}, expected_revision=1)
        (self.project_dir / "parts/group_head.glb").write_bytes(b"model")
        url = "/api/projects/demo/textures/advice"
        self.assertEqual(self.request("POST", url, b'{"group":"head"}')[0], 400)
        self.assertEqual(self.request("POST", url, b'{"group":"head","expected_revision":1}')[0], 409)
        status, _, raw = self.request("POST", url, b'{"group":"head","expected_revision":2}')
        self.assertEqual(status, 200)
        plan = json.loads(raw)
        self.assertIn("warning", plan)
        self.assertIn("face", plan["agent_instruction"])
        self.assertEqual(self.server.store.get_project("demo")["revision"], 2)
        self.assertFalse((self.project_dir / "textures/texturePlan.json").exists())

    def test_texture_preview_rejects_stale_or_missing_source_and_invalid_drafts(self):
        url = "/api/projects/demo/release-textures"
        for revision, expected in [(2, 409), (1, 400)]:
            status, _, _ = self.request("POST", url, json.dumps({
                "action": "preview", "texture_compression": {"mode": "quality"}, "expected_revision": revision,
            }).encode())
            self.assertEqual(status, expected)
        status, _, _ = self.request("POST", "/api/projects/demo/release-meta",
                                    b'{"texture_compression":{"mode":"unknown"}}')
        self.assertEqual(status, 400)
        self.assertFalse((self.project_dir / "work/release_meta.json").exists())

    def test_release_overwrite_requires_current_preview_and_protection(self):
        release = self.project_dir / "exports/avatar.vrm"
        release.write_bytes(b"previous release")
        url = "/api/projects/demo/export-release"
        with patch("server.web_server.run_release_export", return_value={"ok": True}) as export:
            status, _, raw = self.request("POST", url, b'{"expected_revision":1}')
            self.assertEqual(status, 400)
            plan = json.loads(raw)["impact"]
            self.assertEqual(plan["overwrite"], ["exports/avatar.vrm"])
            self.assertFalse((self.project_dir / ".history").exists())
            release.write_bytes(b"edited")
            body = dict(expected_revision=1, impact_token=plan["token"])
            status, _, raw = self.request("POST", url, json.dumps(body).encode())
            self.assertEqual(status, 400)
            export.assert_not_called()
            body["impact_token"] = json.loads(raw)["impact"]["token"]
            status, _, raw = self.request("POST", url, json.dumps(body).encode())
            self.assertEqual(status, 200)
            self.assertEqual(len(json.loads(raw)["protection"]), 1)
            export.assert_called_once()

    def test_shared_studio_assets(self):
        for name in ("flow_guide.js", "stage_guide.js", "stage_guide.css", "theme.css", "theme.js"):
            status, _, payload = self.request("GET", "/" + name)
            self.assertEqual(status, 200)
            self.assertEqual(payload, (StudioHandler.web_root / name).read_bytes())

    def test_expression_inspection_modules(self):
        for path, marker in [("/vrm_guide.js", b"createVrmGuide"),
                             ("/expression_inspection.js", b"setupExpressionInspection"),
                             ("/expression_details.js", b"drawLashSheet"),
                             ("/lash_course.js", b"drawCourse"),
                             ("/face_guides.js", b"drawFaceGuides"),
                             ("/skin_review.js", b"drawSkinSheet"),
                             ("/surface_scan.js", b"scanSurface"),
                             ("/motion_delta.js", b"compareMotion"),
                             ("/motion_screen.js", b"motionScreen"),
                             ("/motion_material.js", b"materialReview"),
                             ("/motion_uv.js", b"motionUV"),
                             ("/uv_lookup.js", b"reverseFace"),
                             ("/uv_region.js", b"coverFace"),
                             ("/uv_review.js", b"regionReview"),
                             ("/lash_metrics.js", b"measureLashes"),
                             ("/face_contour.js", b"compareProfiles"),
                             ("/contour_view.js", b"contourView"),
                             ("/eye_checks.js", b"eyeCases"),
                             ("/eye_capture.js", b"eyeCapture"),
                             ("/eye_review.js", b"eyeReview"),
                             ("/expression_checks.js", b"isolatedPatches")]:
            status, _, script = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertIn(marker, script)

    def test_trial_route_and_agent_instructions(self):
        status, _, script = self.request("GET", "/rig_trials.js")
        self.assertEqual(status, 200)
        self.assertIn(b"setupRigTrials", script)
        status, _, script = self.request("GET", "/regression_view.js")
        self.assertEqual(status, 200)
        self.assertIn(b"createVisibility", script)
        status, _, raw = self.request("POST", "/api/projects/demo/rig/agent-bundle", b'{"trial": true}')
        self.assertEqual(status, 200)
        instruction = json.loads(raw)["agent_instruction"]
        self.assertNotIn("review", json.loads(raw))
        self.assertIn("/api/projects/demo/rig/plan", instruction)
        self.assertNotIn("复查后继续 `rig/build-vrm`", instruction)
        status, _, raw = self.request("POST", "/api/projects/demo/rig/plan", b'{"action":"list"}')
        self.assertEqual(status, 400)
        self.assertIn("expected_revision", json.loads(raw)["error"])

    def test_pose_library_http_revision_and_schema(self):
        def post(action, data, rev=1):
            body = dict(action=action, data=data, expected_revision=rev)
            status, _, raw = self.request("POST", "/api/projects/demo/poses", json.dumps(body).encode())
            return status, json.loads(raw)

        self.assertEqual(self.request("GET", "/poses.js")[0], 200)
        pending = dict(kind="pending", area="右髋", source="user", priority="P1", note="待定位")
        self.assertEqual(post("add", pending, 0)[0], 409)
        self.assertEqual(post("add", dict(pending, path="../x"))[0], 400)
        status, added = post("add", pending)
        self.assertEqual(status, 200)
        self.assertEqual(post("list", {})[1]["entries"][0]["id"], added["entry"])

    def test_notebook_brief_targets_only_selected_stages(self):
        def post(path, **args):
            status, _, raw = self.request("POST", "/api/projects/demo/" + path, json.dumps(args).encode())
            self.assertEqual(status, 200, raw)
            return json.loads(raw)

        self.assertEqual(self.request("GET", "/notebook.js")[0], 200)
        note = dict(subject="虹膜", check="换片后检查下缘", targets=["expressions"])
        with patch("server.services.impact._observe") as observe:
            post("notebook", action="add", stage="proportion", expected_revision=1, note=note)
            self.assertNotIn(note["check"], post("rig/agent-bundle", inspection_only=True)["agent_instruction"])
            observe.assert_not_called()
        from server.test_expression_art import confirmed_art
        confirmed_art(self.server.store.project_dir("demo"))
        self.assertIn(note["check"], post("expressions/agent-bundle")["agent_instruction"])

    def test_bundle_history_follows_the_requested_work(self):
        def bundle(path, **payload):
            status, _, data = self.request("POST", "/api/projects/demo/" + path, json.dumps(payload).encode())
            self.assertEqual(status, 200, data)
            return json.loads(data)["agent_instruction"]

        root = self.project_dir
        (root / "images/head_front.png").touch()
        (root / "parts/parts_head_segmented.glb").touch()
        self.assertNotIn("## 覆盖保护", bundle("parts/group-bundle"))
        (root / "parts/group_hair.glb").touch()
        self.assertIn("## 覆盖保护", bundle("parts/group-bundle"))
        self.assertNotIn("## 覆盖保护", bundle("textures/agent-bundle"))
        (root / "work/character.blend").touch()
        self.assertIn("## 覆盖保护", bundle("textures/agent-bundle"))
        self.assertNotIn("## 覆盖保护", bundle("rig/agent-bundle"))
        (root / "exports/avatar_preview.vrm").touch()
        full = bundle("rig/agent-bundle")
        self.assertIn("## 覆盖保护", full)
        self.assertIn("rig/build-vrm", full)
        self.assertIn("补齐匹配的输入", full)
        self.assertIn("POST /api/projects/demo/rig/inspect", full)

        # No full-project hash scan on a new draw, a review, or a repair on copies.
        with patch("server.services.impact._observe") as observe:
            image = bundle("images/generate", provider="manual_web", mode="image_to_image", confirmed=True,
                           source_slots=["head_front"], target_slot="head_left", prompt="Keep the fringe")
            candidate = bundle("candidates/generate", provider="tripo_web_cn", role="head")
            review = bundle("rig/agent-bundle", inspection_only=True)
            repair = bundle("proportion/neck-fix-bundle")
            observe.assert_not_called()
        self.assertIn("自行修正", image)
        self.assertNotIn("impact protect", image)
        self.assertIn("只提交一批", candidate)
        self.assertNotIn("rig/build-vrm", review)
        self.assertNotIn("rig/run-api", review)
        self.assertIn("返工副本", repair)
        for brief in (image, candidate, review, repair):
            self.assertNotIn("## 覆盖保护", brief)
        self.assertFalse((root / ".history").exists())

    def test_rework_copy_and_stale_inspection(self):
        path = self.project_dir / "work/character.blend"
        path.write_bytes(b"BLENDER original")
        def post(action, rev=1, **args):
            body = dict(expected_revision=rev, action=action, **args)
            status, _, raw = self.request("POST", "/api/projects/demo/rework", json.dumps(body).encode())
            return status, json.loads(raw)
        status, task = post("create", stage="proportion", paths=["work/character.blend"], goal="neck", preserve="hair")
        self.assertEqual(status, 200)
        self.assertNotIn("impact protect", task["agent_instruction"])
        key = task["task"]["workspace"]
        (Path(task["directory"]) / "files/work/character.blend").write_bytes(b"BLENDER edited")
        self.assertEqual(post("inspect", rev=2, workspace=key)[0], 409)
        self.assertEqual(post("accept", workspace=key, token=task["token"])[0], 400)
        self.assertEqual(path.read_bytes(), b"BLENDER original")
        _, latest = post("inspect", workspace=key)
        change = dict(add={"skin": ["neck"]}, reason="adjust seam")
        args = dict(workspace=key, token=latest["token"], feedback="join")
        self.assertEqual(post("continue", **args, scope_change=change)[0], 400)
        status, amended = post("continue", **args, scope_change=dict(change, confirmed=True))
        self.assertEqual((status, amended["task"]["expected"]), (200, change["add"]))
        self.assertEqual(post("accept", workspace=key, token=latest["token"])[0], 400)
        status, result = post("accept", workspace=key, token=amended["token"])
        self.assertEqual((status, result["revision"]), (200, 2))
        self.assertEqual(path.read_bytes(), b"BLENDER edited")

    def test_stage_history_conflicts_and_restore_preview(self):
        target = self.project_dir / "work/character.blend"
        target.write_bytes(b"first")
        def request(action, **extra):
            body = dict(action=action, stage="proportion", expected_revision=1)
            body.update(extra)
            status, _, data = self.request("POST", "/api/projects/demo/history", json.dumps(body).encode())
            return status, json.loads(data)

        self.assertEqual(request("save", expected_revision=None)[0], 400)
        self.assertEqual(request("save", expected_revision=0)[0], 409)
        key = request("save")[1]["saved"]["id"]
        target.write_bytes(b"second")
        status, diff = request("compare", snapshot=key)
        self.assertEqual(status, 200)
        self.assertEqual(diff["changes"][0]["action"], "replace")
        self.assertEqual(request("restore", snapshot=key)[0], 400)
        status, restored = request("restore", snapshot=key, token=diff["token"])
        self.assertEqual((status, restored["revision"]), (200, 2))
        self.assertEqual(target.read_bytes(), b"first")
        self.assertEqual(request("restore", snapshot=key, token=diff["token"])[0], 409)
        self.assertEqual(request("list", expected_revision=2)[1]["records"][0]["before"], key)

    def test_assembly_inspection_modules(self):
        for path in ("assembly_inspection.js", "neck_fit.js", "neck_inspection.js",
                     "visual_inspection.js", "normal_scan.js", "normal_inspection.js", "segment_comparison.js"):
            status, _, payload = self.request("GET", "/" + path)
            self.assertEqual(status, 200)
            self.assertEqual(payload, (StudioHandler.web_root / path).read_bytes())

    def test_static_comparison_serves_verified_versions_and_modules(self):
        for path in ("compare.html", "compare.css", "compare.js", "comparison_core.js",
                     "comparison_models.js", "assembly_preview.js", "observe.html", "observe.css",
                     "observe.mjs", "observe_render.mjs", "observe_mesh.mjs", "observation.mjs"):
            status, _, payload = self.request("GET", "/" + path)
            self.assertEqual(status, 200)
            self.assertEqual(payload, (StudioHandler.web_root / path).read_bytes())

        def post(action, **args):
            body = dict(action=action, stage="groups", expected_revision=1, **args)
            status, _, raw = self.request("POST", "/api/projects/demo/rework", json.dumps(body).encode())
            self.assertEqual(status, 200)
            return json.loads(raw)

        rel = "parts/group_hair.glb"
        (self.project_dir / rel).write_bytes(b"original")
        result = post("create", paths=[rel], goal="hair", preserve="face")
        (Path(result["directory"]) / "files" / rel).write_bytes(b"edited")
        inspected = post("inspect", workspace=result["task"]["workspace"])
        pair, = inspected["static_comparison"]["pairs"]
        for side, expected in [("before", b"original"), ("after", b"edited")]:
            uri = "/api/projects/demo/files/" + pair[side]["model"]["path"]
            status, _, raw = self.request("GET", uri)
            self.assertEqual((status, raw), (200, expected))

    def test_motion_library_assets(self):
        for path in ("/motion_library.js", "/motions/accad.bin", "/motions/100style.bin"):
            status, _, payload = self.request("GET", path)
            self.assertEqual(status, 200)
            self.assertEqual(payload, (StudioHandler.web_root / path[1:]).read_bytes())
        self.assertEqual(self.request("GET", "/motions/other.bin")[0], 404)

    def test_static_file_allowlist(self):
        (self.root / "index.html").write_bytes(b"studio")
        (self.root / "unlisted.js").touch()
        with patch.object(StudioHandler, "web_root", self.root):
            for path in ("/", "/index.html?v=1"):
                status, headers, raw = self.request("GET", path)
                self.assertEqual((status, raw), (200, b"studio"))
                self.assertEqual(headers["Content-Type"], "text/html; charset=utf-8")
                self.assertEqual(headers["Cache-Control"], "no-store")
            for path in ("/unlisted.js", "/%69ndex.html"):
                status, _, raw = self.request("GET", path)
                self.assertEqual(status, 404)
                self.assertEqual(json.loads(raw), {"error": f"Unknown route: {path}"})

    def test_project_file_and_zip_download_headers(self):
        (self.project_dir / "work/preview model.vrm").write_bytes(b"model")
        base = "/api/projects/demo/files/"
        status, headers, raw = self.request("GET", base + "work/preview%20model.vrm")
        self.assertEqual((status, raw), (200, b"model"))
        self.assertEqual(headers["Content-Type"], "model/gltf-binary")
        self.assertEqual(headers["Content-Length"], "5")
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertNotIn("Content-Disposition", headers)

        status, _, raw = self.request("GET", base + "../outside.vrm")
        self.assertEqual(status, 403)
        self.assertEqual(json.loads(raw), {"error": "Path escapes project directory"})

        (self.project_dir / "images/body_front.png").write_bytes(b"view")
        status, headers, raw = self.request("GET", "/api/projects/demo/candidates/export-views?role=%62ody")
        self.assertEqual(status, 200)
        self.assertEqual(headers["Content-Type"], "application/zip")
        self.assertEqual(headers["Content-Length"], str(len(raw)))
        self.assertEqual(headers["Cache-Control"], "no-store")
        self.assertEqual(headers["Content-Disposition"], 'attachment; filename="demo_body_4views.zip"')

    def test_saved_blender_path_reaches_next_export(self):
        blender = self.root / "blender"
        blender.touch()
        key = "test-only-provider-value"
        with patch.dict(os.environ, {"TOKENHUB_API_KEY": key}):
            status, _, raw = self.request("POST", "/api/settings", json.dumps({"blender_bin": str(blender)}))
            self.assertEqual(status, 200)
            self.assertNotIn(key.encode(), raw)
            payload = json.loads(raw)
            self.assertTrue(payload["providers"]["tokenhub"]["configured"])
            self.assertEqual(payload["blender"], {
                "configured_bin": str(blender), "active_bin": str(blender), "exists": True,
            })
        with patch("server.web_server.run_release_export", return_value={"ok": True}) as export:
            status, _, _ = self.request("POST", "/api/projects/demo/export-release", b'{"expected_revision":1}')
            self.assertEqual(status, 200)
            self.assertEqual(export.call_args.kwargs["blender_bin"], str(blender))
