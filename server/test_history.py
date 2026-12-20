# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_access import project_access
from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, history


class StageHistory(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.blend = self.root / "work/character_vrm_ready.blend"
        self.preview = self.root / "exports/avatar_preview.vrm"
        self.blend.write_bytes(b"ready")
        self.preview.write_bytes(b"vrm")

    def call(self, action, rev=1, stage="rig", **extra):
        return history.execute(self.store, "demo", dict(action=action, stage=stage, expected_revision=rev, **extra))

    def save(self, **args):
        return self.call("save", **args)["saved"]["id"]

    def restore(self, key, **args):
        diff = self.call("compare", snapshot=key, **args)
        return self.call("restore", snapshot=key, token=diff["token"], **args)

    def test_scene_change_with_identical_preview_keeps_link_but_warns(self):
        key = self.save()
        self.blend.write_bytes(b"scene edited without exporting a new preview")
        result = self.call("compare", snapshot=key)
        self.assertEqual([f["path"] for f in result["changes"]], ["work/character_vrm_ready.blend"])
        view = result["static_comparison"]
        self.assertIn(key, view["url"])
        self.assertIn("预览文件相同", view["warning"])
        pair, = view["pairs"]
        self.assertFalse(pair["changed"])

    def test_mixed_history_prioritizes_changed_files_and_keeps_identical_pairs(self):
        source = self.root / "work/rig_input_hairless.glb"
        source.write_bytes(b"input")
        key = self.save()
        source.write_bytes(b"updated")
        view = self.call("compare", snapshot=key)["static_comparison"]
        self.assertNotIn("warning", view)
        self.assertEqual([(p["label"], p["changed"]) for p in view["pairs"]],
                         [("work/rig_input_hairless.glb", True), ("exports/avatar_preview.vrm", False)])

    def test_static_snapshot_never_substitutes_current_files_for_missing_history(self):
        work = self.root / "work"
        (work / "preview_head.glb").write_bytes(b"head")
        (work / "proportion_state.json").write_bytes(b"{}")
        partial = self.save(stage="proportion")
        (work / "preview_body.glb").write_bytes(b"body")
        complete = self.save(stage="proportion")
        (work / "material_styles.json").write_bytes(b"{}")
        (work / "preview_head.glb").write_bytes(b"updated")
        def view(key):
            return self.call("compare", stage="proportion", snapshot=key)["static_comparison"]
        self.assertIsNone(view(partial))
        result = view(complete)
        self.assertIn(complete, result["url"])
        pair, = result["pairs"]
        self.assertTrue(pair["changed"])
        self.assertNotIn("styles", pair["before"])
        self.assertIn("styles", pair["after"])
        for source in pair["before"].values():
            self.assertEqual(source["path"], ".history/objects/" + source["sha256"])
        self.assertEqual((work / "preview_head.glb").read_bytes(), b"updated")

    def test_old_project_read_only_list_and_dedup(self):
        self.assertEqual(self.call("list")["records"], [])
        self.assertFalse((self.root / ".history").exists())
        self.preview.write_bytes(b"ready")
        backup = self.root / "work/character_vrm_ready.blend1"
        backup.write_bytes(b"personal")
        (self.root / "work/test123").mkdir()
        (self.root / "work/test123/a.blend").write_bytes(b"copy")
        first = self.call("save")["saved"]
        second = self.call("save", stage="expressions")["saved"]
        self.assertEqual((first["bytes"], first["added_bytes"], second["added_bytes"]), (10, 5, 0))
        self.assertEqual(len(list((self.root / ".history/objects").iterdir())), 1)
        self.blend.write_bytes(b"edit")
        self.assertEqual(self.call("save")["saved"]["added_bytes"], 4)
        self.restore(first["id"])
        self.assertEqual(self.blend.read_bytes(), b"ready")
        self.blend.write_bytes(b"in place")
        self.restore(first["id"], rev=2)
        self.assertEqual(self.blend.read_bytes(), b"ready")
        self.assertEqual(backup.read_bytes(), b"personal")

    def test_restore_undo_preserves_jobs_and_other_stages(self):
        slot = "work_character_vrm_ready"
        old = self.store.register_asset("demo", slot, self.blend, expected_revision=1)
        key = self.save(rev=2)
        self.blend.write_bytes(b"new")
        self.store.register_asset("demo", slot, self.blend, expected_revision=2)
        job = self.store.record_job_submitted("demo", "rig", "test", "test", "submitted", 3, {}, expected_revision=3)
        self.preview.unlink()
        expressions = self.root / "work/character_vrm_pre_expressions.blend"
        expressions.write_bytes(b"baseline")
        release = self.root / "exports/avatar.vrm"
        release.write_bytes(b"published")
        diff = self.call("compare", rev=4, snapshot=key)
        self.assertEqual({c["action"] for c in diff["changes"]}, {"add", "replace", "remove"})
        out = self.restore(key, rev=4)
        self.assertEqual(out["revision"], 5)
        self.assertEqual(self.preview.read_bytes(), b"vrm")
        self.assertFalse(expressions.exists())
        self.assertEqual(self.store.get_project("demo")["assets"], old["assets"])
        self.assertEqual(self.blend.read_bytes(), b"ready")
        self.assertEqual(release.read_bytes(), b"published")
        self.restore(out["backup"]["id"], rev=5)
        current = self.store.get_project("demo")
        self.assertEqual(current["revision"], 6)
        self.assertEqual(current["jobs"], {job["job_id"]: job})
        self.assertEqual((self.root / current["assets"][slot]["path"]).read_bytes(), b"new")
        self.assertEqual(expressions.read_bytes(), b"baseline")
        self.assertFalse(self.preview.exists())

    def test_scoped_config_and_paths(self):
        for stage, rel in [("refs", "images/head_front.png"), ("candidates", "candidates/candidate_body_01.fbx"),
                           ("groups", "parts/groups.json"), ("proportion", "work/character_assembly_base.blend"),
                           ("expressions", "work/expressions_13_grid.png"), ("vrm", "exports/bundle.zip")]:
            path = self.root / rel
            path.write_bytes(b"original")
            self.assertIn(rel, self.call("list", stage=stage)["files"])
        self.store.set_groups("demo", {}, {}, expected_revision=1)
        key = self.save(stage="groups", rev=2)
        original = (self.root / "parts/groups.json").read_bytes()
        self.store.set_groups("demo", {"a": {"parts": ["hair"]}}, {}, expected_revision=2)
        self.restore(key, stage="groups", rev=3)
        self.assertEqual((self.root / "parts/groups.json").read_bytes(), original)
        self.assertEqual(self.store.get_project("demo")["groups"], json.loads(original))
        self.assertEqual((self.root / "exports/bundle.zip").read_bytes(), b"original")

    def test_stale_token_external_edit_wrong_scope_and_missing_confirmation(self):
        key = self.save()
        self.blend.write_bytes(b"new")
        diff = self.call("compare", snapshot=key)
        self.blend.write_bytes(b"other")
        with self.assertRaises(InvalidInput):
            self.call("restore", snapshot=key, token=diff["token"])
        with self.assertRaises(InvalidInput):
            self.call("restore", snapshot=key)
        with self.assertRaises(InvalidInput):
            self.call("compare", stage="expressions", snapshot=key)
        with self.assertRaises(InvalidInput):
            self.call("save", rev=None)
        with self.assertRaises(StaleRevision):
            self.call("save", rev=0)
        self.assertEqual(self.blend.read_bytes(), b"other")
        self.assertEqual(len(self.call("list")["records"]), 1)

    def test_corrupt_object_fails_before_any_swap(self):
        key = self.save()
        self.blend.write_bytes(b"new")
        diff = self.call("compare", snapshot=key)
        obj = self.root / ".history/objects" / hashlib.sha256(b"ready").hexdigest()
        obj.write_bytes(b"corrupt")
        with self.assertRaises(InvalidInput):
            self.call("restore", snapshot=key, token=diff["token"])
        self.assertEqual(self.blend.read_bytes(), b"new")
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_publish_error_rolls_back_replaced_deleted_and_new_files(self):
        key = self.save()
        self.blend.write_bytes(b"new")
        self.preview.unlink()
        extra = self.root / "work/springs.json"
        extra.write_bytes(b"extra")
        with patch.object(self.store, "_atomic_write", side_effect=OSError("write failed")):
            with self.assertRaises(InvalidInput):
                self.restore(key)
        self.assertEqual(self.blend.read_bytes(), b"new")
        self.assertEqual(extra.read_bytes(), b"extra")
        self.assertFalse(self.preview.exists())
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
        self.assertEqual(self.call("list")["records"][0]["before"], key)

    def test_shared_writer_excludes_history_and_symlinks_are_not_followed(self):
        with project_access(self.store, "demo"):
            with self.assertRaises(InvalidInput):
                self.save()
        self.preview.unlink()
        self.preview.symlink_to(self.blend)
        with self.assertRaises(InvalidInput):
            self.save()

    def test_cli_and_stdio_see_the_same_snapshot(self):
        root = Path(__file__).resolve().parents[1]
        args = ["--projects-root", str(self.root.parent)]
        saved = subprocess.run([sys.executable, "-m", "server.cli", *args, "history", "save", "--id", "demo",
                                "--stage", "rig", "--expected-revision", "1"], cwd=root, check=True,
                               capture_output=True, text=True)
        requests = [
            dict(id=1, method="initialize", params={"protocolVersion": "2025-06-18"}),
            dict(method="notifications/initialized"), dict(id=2, method="tools/list"),
            dict(id=3, method="tools/call", params=dict(name="history", arguments=dict(
                id="demo", stage="rig", expected_revision=1, action="list"))),
        ]
        data = "".join(json.dumps(dict(r, jsonrpc="2.0")) + "\n" for r in requests)
        output = subprocess.run([sys.executable, "mcp/history_stdio.py", *args], cwd=root,
                                input=data, text=True, capture_output=True, check=True)
        init, tools, listed = [json.loads(line)["result"] for line in output.stdout.splitlines()]
        self.assertEqual(init["protocolVersion"], "2025-06-18")
        self.assertEqual(tools["tools"][0]["name"], "history")
        self.assertEqual(json.loads(listed["content"][0]["text"])["records"][0], json.loads(saved.stdout)["saved"])

    def test_older_stage_preview_visible_after_restore_without_replacing_release(self):
        from server.services.skirt_weights import preview_path
        key = self.save()
        self.preview.write_bytes(b"changed")
        release = self.root / "exports/avatar.vrm"
        release.write_bytes(b"published")
        self.assertEqual(preview_path(self.root, {}), "exports/avatar.vrm")
        self.restore(key)
        self.assertEqual(preview_path(self.root, {}), "exports/avatar_preview.vrm")
        self.assertEqual(release.read_bytes(), b"published")
        self.assertEqual(self.call("list", rev=2)["matching"], [key])

    def test_candidate_selections_and_new_assets_can_be_undone(self):
        for rev in [1, 2]:
            self.store.register_asset("demo", f"candidate_body_0{rev}", self.blend, expected_revision=rev)
        self.store.select_candidates("demo", {"body": "candidate_body_01"}, expected_revision=3)
        key = self.save(rev=4, stage="candidates")
        self.store.select_candidates("demo", {"body": "candidate_body_02"}, expected_revision=4)
        self.store.register_asset("demo", "candidate_body_03", self.blend, expected_revision=5)
        out = self.restore(key, rev=6, stage="candidates")
        project = self.store.get_project("demo")
        self.assertEqual(project["selected"]["body"], "candidate_body_01")
        self.assertNotIn("candidate_body_03", project["assets"])
        self.restore(out["backup"]["id"], rev=7, stage="candidates")
        project = self.store.get_project("demo")
        self.assertEqual(project["selected"]["body"], "candidate_body_02")
        self.assertIn("candidate_body_03", project["assets"])

    def test_files_changed_during_backup_never_published(self):
        original = history.shutil.copyfile

        def mutate_after_copy(source, target):
            original(source, target)
            if source == self.blend:
                self.blend.write_bytes(b"external edit")

        with patch.object(history.shutil, "copyfile", side_effect=mutate_after_copy):
            with self.assertRaises(InvalidInput):
                self.save()
        self.assertEqual(self.call("list")["records"], [])
        self.assertEqual(self.blend.read_bytes(), b"external edit")

    def test_texture_sidecars_without_registration_and_personal_subfolders(self):
        ref = self.root / "textures/refs/ref_hair_front.png"
        ref.parent.mkdir()
        ref.write_bytes(b"reference")
        guide = self.root / "textures/guides/guide_hair_back.png"
        guide.parent.mkdir()
        guide.write_bytes(b"guide")
        personal = self.root / "textures/refs/personal.png"
        personal.write_bytes(b"keep")
        key = self.save(stage="proportion")
        self.assertEqual(self.call("list", stage="proportion")["files"],
                         ["textures/guides/guide_hair_back.png", "textures/refs/ref_hair_front.png"])
        ref.write_bytes(b"change")
        guide.unlink()
        guide.parent.rmdir()
        personal.write_bytes(b"mine")
        self.restore(key, stage="proportion")
        self.assertEqual(ref.read_bytes(), b"reference")
        self.assertEqual(guide.read_bytes(), b"guide")
        self.assertEqual(personal.read_bytes(), b"mine")
