# SPDX-License-Identifier: Apache-2.0
"""Synthetic Stage 7 trials, without Blender or production character assets."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from zipfile import ZipFile

from server.project_store import ProjectStore, _sha256_file
from server.release_service import preview_textures, run_release_export
from server.services import InvalidInput, avatar_reduction as avatar, impact, rework
from server.test_rework_diff import model


class ReleaseGeometry(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(temp.name)
        project = self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        for rel, slot, data in [(avatar.VRM, "export_avatar_preview", model()),
                                (avatar.BLEND, "work_character_vrm_ready", b"BLENDER-master")]:
            path = self.root / rel
            path.write_bytes(data)
            project = self.store.register_asset("demo", slot, path, expected_revision=project["revision"])
        self.project = project
        self.base = self.root / ".rework"
        self.a, self.b = "a"*32, "b"*32
        for key in (self.a, self.b):
            directory = self.base / key
            files = {}
            for rel, data in [(avatar.VRM, model(lambda doc, _: doc["nodes"][5].update(translation=[int(key[0], 16),0,0]))),
                              (avatar.BLEND, b"BLENDER-" + key.encode())]:
                path = directory / "files" / rel
                path.parent.mkdir(parents=True)
                path.write_bytes(data)
                files[rel] = _sha256_file(path)
            plan = dict(mode="exact", target=1, token=key, source=avatar.source(self.root, project))
            trial = dict(plan=plan, met=True, actual=1, missed=[], files=files, parts=dict(cloth=dict(actual=1)))
            task = dict(workspace=key, stage="rig", project="demo", status="open", avatar=trial,
                        origin=rework._origin(self.root, project, "rig")[1])
            rework._save(directory, task)
        self.options = dict(name="Test", authors=["test"], geometry=self.a)
        self.old = self.root / "exports/avatar.vrm"
        self.old.write_bytes(b"old")

    def preview(self, key, mode="quality", action="preview", **extra):
        return preview_textures(self.store, "demo", dict(action=action, expected_revision=3, geometry=key,
                                texture_compression=dict(mode=mode, **extra)), blender_bin=__file__)["static_comparison"]

    def test_trials_separate_same_count_same_profile_and_custom_settings(self):
        def run(cmd, **kw):
            self.assertIn(".rework", cmd[-4])
            Path(cmd[-3]).write_bytes(b"compressed")
            Path(cmd[-1]).write_text("{}")
            return Mock(returncode=0)
        with patch("server.release_service.subprocess.run", side_effect=run):
            first = self.preview(self.a)
            second = self.preview(self.b)
            custom = [self.preview(self.a, "custom", regions=dict(hair=dict(max_size=n))) for n in (512, 1024)]
        self.assertEqual(first, self.preview(self.a, action="inspect"))
        self.assertEqual(second, self.preview(self.b, action="inspect"))
        self.assertEqual(len({t["pairs"][0]["after"]["model"]["path"] for t in [first, second, *custom]}), 4)
        self.assertIn("geometry=" + self.a, first["url"])
        self.assertIn("regions=", custom[0]["url"])

    def plan(self, **options):
        return impact.execute(self.store, "demo", dict(action="preview", operation="export-release",
                              expected_revision=3, options={**self.options, **options}))["impact"]

    def test_token_pins_workspace_files_and_texture_policy(self):
        plan = self.plan()
        self.assertIn(f".rework/{self.a}/files/{avatar.BLEND}", plan["inputs"])
        self.assertNotEqual(plan["token"], self.plan(geometry=self.b)["token"])
        self.assertNotEqual(plan["token"], self.plan(texture_compression={"mode":"quality"})["token"])
        with self.assertRaises(InvalidInput):
            impact.run(self.store, "demo", dict(self.options, geometry=self.b, expected_revision=3,
                       impact_token=plan["token"]), "export-release", self.fail)

    def test_missing_modified_or_stale_inputs_never_fall_back(self):
        for value in [None, "", "../work", "c"*32, {}]:
            with self.assertRaises(InvalidInput):
                self.plan(geometry=value)
        directory = self.base / self.a / "files"
        (directory / avatar.BLEND).unlink()
        with self.assertRaises(InvalidInput):
            self.preview(self.a)
        (self.base / self.b / "files" / avatar.VRM).write_bytes(b"changed")
        with self.assertRaises(InvalidInput):
            self.plan(geometry=self.b)

    def test_attachment_drift_closed_unmet_and_revision(self):
        path = self.root / "work/springs.json"
        path.write_text("{}")
        with self.assertRaisesRegex(InvalidInput, "附件"):
            self.plan()
        path.unlink()
        task = rework._read(self.base, self.a, "demo")
        task["avatar"]["met"] = False
        rework._save(self.base / self.a, task)
        with self.assertRaisesRegex(InvalidInput, "未达标"):
            self.plan()
        task["status"] = "discarded"
        rework._save(self.base / self.a, task)
        with self.assertRaisesRegex(InvalidInput, "丢弃"):
            self.plan()
        with self.assertRaisesRegex(InvalidInput, "版本"):
            rework.release_candidate(self.root, dict(self.project, revision=4), self.b)
