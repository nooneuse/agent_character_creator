# SPDX-License-Identifier: Apache-2.0
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.http_api.project_views import build_stage4_textures_payload
from server.project_store import ProjectStore
from server.services import BlenderStepError, InvalidInput, StaleRevision, approvals, history, rework, texture_batches
from server.services.materials_and_assembly import inspect_texture_groups, assemble_character
from server.services.texture_check import _sources


class TextureBatches(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.groups = {"head": {"parts": ["face", "ear", "horn"]}}
        self.store.set_groups("demo", self.groups, {}, expected_revision=1)
        self.model = self.root / "parts/group_head.glb"
        self.model.write_bytes(b"original")
        (self.root / "work/parts_classified.blend").touch()
        (self.root / "textures/texture_head_01.glb").write_bytes(b"retained")
        self.batches = [dict(name="头", parts=["ear", "face"]), dict(name="角", parts=["horn"])]
        self.runner = Mock()
        self.runner.run.side_effect = self.export

    def export(self, script, args, **kw):
        self.assertEqual(script.name, "texture_batches.py")
        stage = Path(args[0])
        batches = json.loads((stage / "input.json").read_bytes())["batches"]
        for row in batches:
            (stage / (row["group"] + ".glb")).write_text(str(row["parts"]))
        (stage / "result.json").write_text(json.dumps({b["group"]: len(b["parts"]) for b in batches}))
        return Mock(returncode=0)

    def save(self, rev=2, batches=None):
        return texture_batches.apply(self.store, "demo", dict(group="head", expected_revision=rev,
            batches=self.batches if batches is None else batches), self.runner).project

    def rows(self, project):
        return inspect_texture_groups(self.root, project["assets"], project["groups"])[0]

    def test_preview_uses_each_active_batch_id_not_parent_or_count(self):
        project = self.save()
        keys = [key for key, row in self.rows(project).items() if row.get("parent") == "head"]
        self.assertEqual(len(keys), 2)
        for key in keys:
            (self.root / f"textures/texture_{key}_01.glb").touch()
        for part in ("head", "body"):
            (self.root / f"work/preview_{part}.glb").touch()
        for recorded, stale in ((keys[::-1], False), (["head", keys[1]], True), ([keys[0], "batchOld"], True)):
            (self.root / "work/assembly_params.json").write_text(json.dumps(dict(textured_groups=recorded)))
            info = build_stage4_textures_payload(self.root, "demo", project["assets"], project["groups"])
            self.assertEqual(info["textured_count"], 2)
            self.assertEqual(info["preview_stale"], stale)

    def test_partition_rejects_duplicate_missing_mixed_empty_or_ambiguous(self):
        for parts in (["ear"], ["ear", "horn"], ["ear", "face", "other"], []):
            with self.assertRaises(InvalidInput):
                self.save(batches=[dict(name="头", parts=parts), self.batches[1]])
        self.batches[0]["name"] = " 角 "
        with self.assertRaises(InvalidInput):
            self.save()
        self.runner.run.assert_not_called()

    def test_isolation_labels_and_revert(self):
        project = self.save()
        self.assertEqual(self.groups, project["groups"]["texture_groups"])
        rows = self.rows(project)
        self.assertNotIn("head", rows)
        face, horn = [k for k, r in rows.items() if r.get("parent") == "head"]
        self.assertFalse(rows[face]["texture_glb"]["exists"])
        refs = self.root / "textures/refs"
        refs.mkdir(exist_ok=True)
        for side in ("front", "back"):
            (refs / f"ref_{face}_{side}.png").touch()
        (self.root / f"textures/uv_{face}_01.glb").touch()
        labels = {}
        inputs = approvals.inputs(self.root, project, "proportion", labels)
        self.assertEqual(set(inputs), {face, horn})
        self.assertEqual(labels[face], "head / 头")
        self.assertIsNone(inputs[face]["back"])
        self.assertIsNone(inputs[horn]["front"])
        self.assertIsNone(inputs[horn]["uv"])
        files, parent, parts = _sources(self.root, project, face, "uv")
        self.assertEqual((parent, parts), ("head", ["ear", "face"]))
        self.assertEqual(files["uv"]["path"], inputs[face]["uv"]["path"])
        self.batches[0].update(name="改名", parts=["face", "ear"])
        self.assertTrue(self.rows(self.save(3))[face]["uv_glb"]["exists"])
        self.batches[0]["parts"] = ["ear"]
        self.batches[1]["parts"].append("face")
        self.assertNotIn(face, self.rows(self.save(4)))
        restored = self.rows(self.save(5, []))
        self.assertEqual(restored["head"]["texture_glb"]["path"], "textures/texture_head_01.glb")
        self.assertNotIn(horn, restored)

    def test_stale_or_failed_export_does_not_publish(self):
        self.assertRaises(StaleRevision, self.save, 1)
        self.runner.run.side_effect = None
        self.runner.run.return_value = Mock(returncode=1, stdout="", stderr="failed")
        self.assertRaises(BlenderStepError, self.save)
        self.assertEqual(self.store.get_project("demo")["revision"], 2)
        self.assertFalse((self.root / texture_batches.PLAN).exists())

    def test_changed_geometry_never_falls_back_to_parent(self):
        project = self.save()
        self.model.write_bytes(b"updated")
        self.assertIn("problem", self.rows(project)["head"])
        self.assertEqual(approvals.inputs(self.root, project, "proportion"), {})
        with self.assertRaises(InvalidInput):
            assemble_character(self.store, "demo", dict(expected_revision=3), self.runner)
        self.assertEqual(self.runner.run.call_count, 1)

    def test_snapshot_restores_plan_and_generated_models_together(self):
        project = self.save()
        body = dict(stage="proportion", expected_revision=3)
        snapshot = history.execute(self.store, "demo", dict(body, action="save"))["saved"]["id"]
        child = next(r for r in self.rows(project).values() if r.get("parent"))
        self.save(3, [])
        body.update(snapshot=snapshot, expected_revision=4)
        model = self.root / child["group_glb"]["path"]
        model.write_bytes(b"changed")
        token = history.execute(self.store, "demo", dict(body, action="compare"))["token"]
        history.execute(self.store, "demo", dict(body, action="restore", token=token))
        rows = self.rows(self.store.get_project("demo"))
        self.assertEqual(rows[child["group"]]["sha256"], child["sha256"])
        self.assertNotIn("head", rows)

    def test_rework_exposes_only_editable_texture(self):
        rows = self.rows(self.save())
        key = next(k for k, row in rows.items() if row.get("parent"))
        rel = f"textures/texture_{key}_01.glb"
        (self.root / rel).touch()
        choices = rework.execute(self.store, "demo", dict(action="list", stage="proportion",
                                                         expected_revision=3))["choices"]
        self.assertIn(rel, choices)
        self.assertNotIn(texture_batches.PLAN, choices)
        self.assertNotIn(rows[key]["group_glb"]["path"], choices)
