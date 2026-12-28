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

    def export(self, worker):
        with patch("server.release_service._export", side_effect=worker):
            return run_release_export(self.store, "demo", self.options, expected_revision=3, blender_bin=__file__)

    def stage(self, blender, src, meta, vrm, blend, thumb, check, manifest, bundle):
        self.assertEqual(src, self.base / self.a / "files" / avatar.BLEND)
        def edit(doc, blob):
            doc["nodes"][5].update(translation=[10,0,0])
            doc["extensions"]["VRMC_vrm"]["meta"] = dict(name="Test", authors=["test"])
            if self.fault == "physics":
                doc["extensions"]["VRMC_springBone"]["springs"][0]["center"] = 1
            if self.fault == "binding":
                doc["extensions"]["VRMC_vrm"]["expressions"]["preset"]["blink"]["morphTargetBinds"][0]["weight"] = 0.3
        vrm.write_bytes(model(edit))
        blend.write_bytes(src.read_bytes())
        thumb.write_bytes(b"thumbnail")
        def record(path):
            return dict(sha256=_sha256_file(path), bytes=path.stat().st_size)
        data = dict(geometry=json.loads(meta.read_text())["release_source"],
                    texture_compression=dict(options=dict(mode="quality" if self.fault == "policy" else "original"),
                                             images=[], after_bytes=vrm.stat().st_size))
        check.write_text(json.dumps(dict(data, thumbnail_embedded=True, triangles=1)))
        artifacts = {p.name:record(p) for p in (vrm, blend, thumb)}
        report = dict(data, artifacts=artifacts, verification=dict(triangles=1))
        manifest.write_text(json.dumps(report))
        with ZipFile(bundle, "w") as z:
            for p in (vrm, blend, thumb, manifest, check):
                z.writestr(p.name, b"wrong" if self.fault == "zip" and p == blend else p.read_bytes())
        artifacts[bundle.name] = record(bundle)
        manifest.write_text(json.dumps(report))
        if self.fault == "digest":
            vrm.write_bytes(b"wrong")
        if self.fault == "interrupt":
            raise RuntimeError("interrupted")

    def test_source_replaced_during_export(self):
        def swap(*args):
            self.stage(*args)
            (self.base / self.a / "files" / avatar.BLEND).write_bytes(b"changed")
        self.fault = None
        with self.assertRaisesRegex(InvalidInput, "候选文件已变化"):
            self.export(swap)
        self.assertEqual(self.old.read_bytes(), b"old")
        self.assertEqual(self.store.get_project("demo"), self.project)

    def test_failures_leave_previous_release_intact_then_retry(self):
        for self.fault in ("interrupt", "digest", "physics", "binding", "policy", "zip"):
            with self.subTest(self.fault), self.assertRaises((RuntimeError, InvalidInput)):
                self.export(self.stage)
            self.assertEqual(self.old.read_bytes(), b"old")
            self.assertEqual(self.store.get_project("demo"), self.project)
        self.fault = None
        replace = Path.replace
        def fail_late(path, dest):
            if dest == self.root / "exports/bundle.zip":
                raise OSError("disk full")
            return replace(path, dest)
        with patch.object(Path, "replace", fail_late), self.assertRaises(OSError):
            self.export(self.stage)
        self.assertEqual(self.old.read_bytes(), b"old")
        self.assertFalse((self.root / "exports/avatar.blend").exists())
        result = self.export(self.stage)
        self.assertEqual(result["release_check"]["geometry"]["workspace"], self.a)
        self.assertNotEqual(self.old.read_bytes(), (self.base / self.a / "files" / avatar.VRM).read_bytes())
        self.assertEqual((self.root / avatar.BLEND).read_bytes(), b"BLENDER-master")
        self.assertEqual(json.loads((self.root / "work/release_meta.json").read_text()), result["release_meta"])
        self.assertNotIn("geometry", result["release_meta"])
