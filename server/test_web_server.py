# SPDX-License-Identifier: Apache-2.0
"""Unit tests for Stage 7 Web Studio endpoints and release metadata validation."""

from __future__ import annotations

import base64
import json
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server.project_store import ProjectStore  # noqa: E402
from server.release_service import validate_release_meta  # noqa: E402
from server.web_server import ReusableThreadingServer, StudioHandler  # noqa: E402


class TestWebServerRelease(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.store = ProjectStore(Path(self.tmp.name) / "projects")
        self.store.create_project("demo", name="Demo Avatar", default_provider="tokenhub")
        self.srv = ReusableThreadingServer(("127.0.0.1", 0), StudioHandler, self.store, blender_bin="/usr/bin/true")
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

    def test_validate_release_meta_requires_name_and_authors(self) -> None:
        with self.assertRaises(ValueError):
            validate_release_meta({"name": "", "authors": ["Alice"]})
        with self.assertRaises(ValueError):
            validate_release_meta({"name": "Gemini Chan", "authors": []})
        meta = validate_release_meta(
            {"name": "Gemini Chan", "authors": "Alice, Bob", "references": "zipzippipe"}
        )
        self.assertEqual(meta["authors"], ["Alice", "Bob"])
        self.assertEqual(meta["references"], ["zipzippipe"])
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
        for key in ("tokenhub", "tripo_cn", "tripo_global", "gemini", "manual_web"):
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


if __name__ == "__main__":
    unittest.main()
