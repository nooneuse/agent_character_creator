# SPDX-License-Identifier: Apache-2.0
"""Project detail contracts for empty, legacy and published Studio projects."""

import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.http_api.project_views import build_project_detail
from server.project_store import ProjectStore
from server.settings_store import SettingsStore


class TestProjectViews(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.store = ProjectStore(self.root / "projects")
        self.project = self.store.create_project("demo")
        self.pdir = self.store.project_dir("demo")
        self.settings = Mock(spec=SettingsStore)
        self.settings.inspect_providers.return_value = {"tripo_cn": {"configured": False}}
        self.settings.load.return_value = {"defaults": {"model_provider": "tokenhub"}}

    def detail(self):
        return build_project_detail(self.pdir, "demo", self.project, self.settings, self.root / "donor.blend")

    def test_empty_project_defaults(self):
        detail = self.detail()
        self.assertEqual(set(detail), {
            "project", "assembly_params", "proportion_state", "release_meta", "release_check",
            "ref_review", "ref_prompts", "character_profile", "view_prefs", "material_styles",
            "stage4_textures", "stage56_vrm", "groups", "reference_images", "candidates",
            "provider_status", "settings_defaults", "part_groups_exported", "files", "review_preferences",
        })
        self.assertEqual(detail["review_preferences"]["mode"], "standard")
        self.assertEqual(detail["project"], self.project)
        self.assertEqual(detail["ref_review"], {"slots": {}, "defects": [], "updated_at": None})
        self.assertEqual(detail["view_prefs"], {"model_yaw_deg": -90})
        self.assertEqual(detail["material_styles"]["preset"], "all_mtoon")
        self.assertEqual(detail["provider_status"], {"tripo_cn": {"configured": False}})
        self.assertEqual(detail["settings_defaults"], {"model_provider": "tokenhub"})
        self.assertEqual(detail["candidates"], [])
        self.assertEqual(detail["part_groups_exported"], [])
        self.assertTrue(all(value is None for value in detail["files"].values()))
        slots = ("concept_three_view", "head_front", "head_left", "head_back", "head_right",
                 "body_front", "body_left", "body_back", "body_right")
        self.assertEqual(detail["reference_images"], [
            {"slot": slot, "path": None, "url": None, "bytes": 0, "registered": False}
            for slot in slots
        ])
        self.assertFalse(detail["stage4_textures"]["preview_stale"])
        self.assertFalse(detail["stage56_vrm"]["preview_vrm_exists"])
        self.assertEqual([p.name for p in self.pdir.rglob("*") if p.is_file()], ["project.json"])

    def test_texture_preview_compares_group_ids_independent_of_order(self):
        for group in ("head", "hair"):
            (self.pdir / f"parts/group_{group}.glb").touch()
            (self.pdir / f"textures/texture_{group}_01.glb").touch()
        for part in ("head", "body"):
            (self.pdir / f"work/preview_{part}.glb").touch()
        meta = {}
        self.project["assets"]["work_character_blend"] = {"source_meta": meta}
        for recorded in (["head", "upper_body"], ["head", "hair", "cape"], ["head", "head"],
                         ["head", {}], ["head", "hair", "hair"]):
            meta["textured_groups"] = recorded
            self.assertTrue(self.detail()["stage4_textures"]["preview_stale"], recorded)
        meta["textured_groups"] = ["hair", "head"]
        self.assertFalse(self.detail()["stage4_textures"]["preview_stale"])
        (self.pdir / "textures/texture_hair_01.glb").unlink()
        self.assertTrue(self.detail()["stage4_textures"]["preview_stale"])

    def test_legacy_project_discovers_unregistered_files(self):
        (self.pdir / "images/three_view.png").write_bytes(b"ref")
        (self.pdir / "candidates/candidate_body_02.glb").write_bytes(b"mesh")
        (self.pdir / "candidates/candidate_body_02_preview.jpg").touch()
        (self.pdir / "parts/group_cape.glb").touch()
        groups = {"texture_groups": {"cape": {"polygons": 42}}}
        (self.pdir / "parts/groups.json").write_text(json.dumps(groups), encoding="utf-8")

        detail = self.detail()
        base = "/api/projects/demo/files/"
        self.assertEqual(detail["files"]["three_view"], base + "images/three_view.png")
        self.assertEqual(detail["reference_images"][0], {
            "slot": "concept_three_view", "path": "images/three_view.png",
            "url": base + "images/three_view.png", "bytes": 3, "registered": False,
        })
        self.assertEqual(detail["candidates"], [{
            "slot": "candidate_body_02", "role": "body", "filename": "candidate_body_02.glb",
            "ext": ".glb", "path": "candidates/candidate_body_02.glb",
            "url": base + "candidates/candidate_body_02.glb",
            "preview_url": base + "candidates/candidate_body_02_preview.jpg",
            "bytes": 4, "registered": False, "selected": False,
        }])
        self.assertEqual(detail["groups"], groups)
        cape = detail["stage4_textures"]["groups"]["cape"]
        self.assertEqual(cape["polygons"], 42)
        self.assertEqual(cape["group_glb"]["url"], base + "parts/group_cape.glb")
        self.assertEqual(detail["part_groups_exported"][0]["group"], "cape")
        self.assertEqual(self.store.get_project("demo")["assets"], {})

    def test_published_and_registered_vrm_preview_priority(self):
        release = self.pdir / "exports/avatar.vrm"
        preview = self.pdir / "exports/avatar_preview.vrm"
        release.touch()
        preview.write_bytes(b"preview")
        self.project = self.store.register_asset(
            "demo", "export_avatar_preview", preview, expected_revision=self.project["revision"]
        )
        registered = self.pdir / self.project["assets"]["export_avatar_preview"]["path"]
        report = {"bound_expression_count": 13}
        (self.pdir / "exports/release_check.json").write_text(json.dumps(report), encoding="utf-8")

        base_ns = 1_700_000_000_000_000_000
        later_ns = base_ns + 2_000_000_000
        for times, expected in (
            ((base_ns, base_ns, base_ns), release),
            ((base_ns, later_ns, later_ns), preview),
            ((base_ns, base_ns, later_ns), registered),
            ((base_ns, base_ns, base_ns + 100), registered),
        ):
            with self.subTest(times=times):
                for file, mtime_ns in zip((release, preview, registered), times):
                    os.utime(file, ns=(mtime_ns, mtime_ns))
                if times[-1] == base_ns + 100 and registered.stat().st_mtime_ns == base_ns:
                    self.skipTest("Temporary filesystem rounds sub-microsecond timestamps")
                detail = self.detail()
                self.assertEqual(detail["files"]["vrm_filename"], expected.name)
                self.assertEqual(detail["files"]["vrm_preview"], "/api/projects/demo/files/exports/" + expected.name)
                self.assertEqual(detail["files"]["release_vrm"], "/api/projects/demo/files/exports/avatar.vrm")
                self.assertTrue(detail["stage56_vrm"]["preview_vrm_exists"])
                self.assertEqual(detail["stage56_vrm"]["vrm_check"], report)

    def test_stage_guide_follows_visible_preview_and_discovers_trials(self):
        release = self.pdir / "exports/avatar.vrm"
        preview = self.pdir / "exports/avatar_preview.vrm"
        preview.touch()
        release.touch()
        os.utime(release, (100, 100))
        (self.pdir / "exports/release_check.json").write_text('{"base_expression_count":13}')
        (self.pdir / "work/vrm_preview_check.json").write_text('{"base_expression_count":0}')
        detail = self.detail()["stage56_vrm"]
        self.assertEqual(detail["vrm_check"]["base_expression_count"], 0)
        self.assertFalse(detail["has_rig_trials"])
        trial = self.pdir / "work/rig_trials" / ("a" * 32)
        trial.mkdir(parents=True)
        (trial / "manifest.json").write_text("{}")
        os.utime(preview, (50, 50))
        detail = self.detail()["stage56_vrm"]
        self.assertEqual(detail["vrm_check"]["base_expression_count"], 13)
        self.assertTrue(detail["has_rig_trials"])
