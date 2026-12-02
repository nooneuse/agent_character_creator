# SPDX-License-Identifier: Apache-2.0
"""Offline unit tests for ProjectStore optimistic locking, asset registration, and CLI dry-run guard."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT))

from server.project_store import ProjectStore, RevisionConflictError  # noqa: E402


class TestProjectStore(unittest.TestCase):
    def test_revision_optimistic_lock_and_job_ledger(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            store = ProjectStore(Path(tmp) / "projects")
            proj = store.create_project("demo", name="Demo Char", default_provider="tokenhub")
            self.assertEqual(proj["revision"], 1)

            sample_img = Path(tmp) / "sample.png"
            sample_img.write_bytes(b"fake-png-bytes")

            proj2 = store.register_asset(
                "demo",
                "concept_three_view",
                sample_img,
                source_meta={"origin": "unit-test"},
                expected_revision=1,
            )
            self.assertEqual(proj2["revision"], 2)
            self.assertEqual(proj2["assets"]["concept_three_view"]["path"], "images/concept_three_view.png")

            # Stale revision must be rejected
            with self.assertRaises(RevisionConflictError):
                store.register_asset(
                    "demo",
                    "head_front",
                    sample_img,
                    expected_revision=1,
                )

            # Record job & update status
            job = store.record_job_submitted(
                project_id="demo",
                stage="candidates",
                provider="tripo_cn",
                model="P2.0-20260311",
                provider_task_id="task_12345",
                input_revision=2,
                params={"quad": True, "face_limit": 25000},
                expected_revision=2,
            )
            self.assertEqual(job["provider_task_id"], "task_12345")
            self.assertEqual(store.get_project("demo")["revision"], 3)

            updated = store.update_job("demo", job["job_id"], status="success", output={"model_url": "https://x/y.glb"})
            self.assertEqual(updated["status"], "success")
            self.assertEqual(store.get_project("demo")["revision"], 4)

            cand_h = Path(tmp) / "head.fbx"
            cand_b = Path(tmp) / "body.fbx"
            cand_h.write_bytes(b"Kaydara FBX Binary  \x00")
            cand_b.write_bytes(b"Kaydara FBX Binary  \x00")
            store.register_asset("demo", "candidate_head_02", cand_h, expected_revision=4)
            store.register_asset("demo", "candidate_body_01", cand_b, expected_revision=5)
            sel = store.select_candidates(
                "demo",
                {"head": "candidate_head_02", "body": "candidate_body_01"},
                expected_revision=6,
            )
            self.assertEqual(sel["selected"], {"head": "candidate_head_02", "body": "candidate_body_01"})
            self.assertEqual(sel["stage"], "candidates_selected")
            self.assertEqual(sel["revision"], 7)

            with self.assertRaises(KeyError):
                store.select_candidates("demo", {"head": "nonexistent_slot"}, expected_revision=7)

    def test_cli_dry_run_requires_confirmed_flag(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            projects_root = Path(tmp) / "projects"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "server.cli",
                    "--projects-root",
                    str(projects_root),
                    "project-create",
                    "--id",
                    "gchan",
                ],
                cwd=str(REPO_ROOT),
                check=True,
                capture_output=True,
                text=True,
            )
            res = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "server.cli",
                    "--projects-root",
                    str(projects_root),
                    "job-submit",
                    "--id",
                    "gchan",
                    "--stage",
                    "candidates",
                    "--provider",
                    "tokenhub",
                    "--model",
                    "tripo-3d-p2",
                    "--params",
                    '{"quad": true}',
                ],
                cwd=str(REPO_ROOT),
                check=True,
                capture_output=True,
                text=True,
            )
            payload = json.loads(res.stdout)
            self.assertFalse(payload["confirmed"])
            self.assertEqual(payload["input_revision"], 1)


if __name__ == "__main__":
    unittest.main()
