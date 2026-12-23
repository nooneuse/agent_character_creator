# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from server.project_access import project_access
from server.project_store import ProjectStore
from server.services import BlenderStepError, InvalidInput, StaleRevision, history, impact


class ImpactTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(temp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        for path in (impact.BASE, impact.CHAR, impact.META, impact.RIGGED, impact.READY,
                     "exports/avatar_preview.vrm", "exports/avatar.vrm", "exports/bundle.zip"):
            (self.root / path).write_bytes(path.encode())
        (self.root / impact.STATE).write_text("{}")

    def call(self, action, rev=1, **args):
        return impact.execute(self.store, "demo", dict(action=action, expected_revision=rev, **args))

    def rows(self, rev=1):
        return {r["step"]: r for r in self.call("status", rev)["steps"]}

    def plan(self, op="proportion", **options):
        return self.call("preview", operation=op, options=options)["impact"]

    def apply(self, plan, action, **args):
        return impact.run(self.store, "demo", dict(expected_revision=1, impact_token=plan["token"], **args),
                          plan["operation"], action)

    def test_legacy_status_preview_and_unconfirmed_requests_are_read_only(self):
        self.assertEqual(self.rows()["rig"]["state"], "unknown")
        plan = self.plan()
        self.assertEqual(plan["protect"], ["proportion"])
        self.assertIn("正式发布", plan["downstream"])
        self.assertNotIn("exports/avatar.vrm", plan["overwrite"])
        with self.assertRaises(InvalidInput) as exc:
            impact.run(self.store, "demo", {"expected_revision": 1}, "proportion", self.fail)
        self.assertEqual(exc.exception.fields["impact"]["token"], plan["token"])
        with self.assertRaises(StaleRevision):
            self.call("preview", rev=2, operation="assemble")
        with self.assertRaises(InvalidInput):
            self.call("preview", operation="rig/run-api")
        with project_access(self.store, "demo"):
            with self.assertRaisesRegex(InvalidInput, "正在读写"):
                self.apply(plan, self.fail)
        self.assertFalse((self.root / ".history").exists())

    def test_token_binds_request_input_and_existing_files_without_rev_bump(self):
        plan = self.plan(scale_mul=1.1)
        with self.assertRaises(InvalidInput):
            self.apply(plan, self.fail, scale_mul=0.9)
        (self.root / impact.BASE).write_bytes(b"new base")
        with self.assertRaises(InvalidInput):
            self.apply(plan, self.fail, scale_mul=1.1)
        plan = self.plan()
        (self.root / impact.CHAR).write_bytes(b"neck edit")
        with self.assertRaises(InvalidInput):
            self.apply(plan, self.fail)
        self.assertFalse((self.root / ".history").exists())

    def test_save_only_metadata_does_not_invalidate_artifacts(self):
        styles = self.root / impact.STYLES
        groups = self.root / impact.GROUPS
        styles.write_text('{"preset":"toon","updated_at":"before"}')
        groups.write_text('{"texture_groups":{"hair":{"parts":["a","b"],"note":"before"}}}')
        self.call("protect", stage="rig")
        styles.write_text('{"preset":"toon","updated_at":"after"}')
        groups.write_text('{"texture_groups":{"hair":{"parts":["b","a"],"note":"after"}}}')
        self.assertFalse(any(r["state"] == "review" for r in self.rows().values()))
        styles.write_text('{"preset":"new"}')
        self.assertEqual(self.rows()["assembly"]["state"], "review")

    def test_assembly_uses_selected_texture_and_clay_fallback(self):
        for name in ("parts/group_head.glb", "parts/group_hair.glb", "textures/texture_hair_01.glb",
                     "textures/texture_hair_02.glb"):
            (self.root / name).write_text(name)
        paths = self.plan("assemble")["inputs"]
        self.assertIn("parts/group_head.glb", paths)
        self.assertIn("textures/texture_hair_02.glb", paths)
        self.assertNotIn("parts/group_hair.glb", paths)
        self.assertNotIn("textures/texture_hair_01.glb", paths)
        self.assertNotIn(impact.BASE, paths)
        self.call("protect", stage="proportion")
        (self.root / "textures/texture_hair_01.glb").write_bytes(b"unused")
        self.assertEqual(self.rows()["assembly"]["state"], "unknown")
        (self.root / "textures/texture_hair_02.glb").write_bytes(b"edit")
        self.assertEqual(self.rows()["assembly"]["state"], "review")

    def test_real_output_change_propagates_and_restore_matches_older_pair(self):
        published = self.root / "exports/avatar.vrm"
        original = published.read_bytes()
        def build():
            self.assertTrue(list((self.root / ".history/snapshots").glob("*.json")))
            (self.root / impact.CHAR).write_bytes(b"new geometry")
            return {}
        result = self.apply(self.plan(), build)
        self.assertIn(impact.CHAR, result["changed_files"]["proportion"])
        rows = self.rows()
        self.assertEqual(rows["proportion"]["state"], "built")
        for step in ("input", "rig", "preview", "vrm"):
            self.assertEqual(rows[step]["state"], "review")
        self.assertIsNone(rows["vrm"]["token"])
        self.assertEqual(published.read_bytes(), original)
        args = dict(stage="proportion", expected_revision=1, snapshot=result["protection"][0])
        comparison = history.execute(self.store, "demo", dict(args, action="compare"))
        history.execute(self.store, "demo", dict(args, action="restore", token=comparison["token"]))
        self.assertEqual(self.rows(2)["vrm"]["state"], "unknown")
        self.assertEqual(published.read_bytes(), original)

    def test_manual_watch_ignore_notes_and_bind_review(self):
        self.call("protect", stage="expressions")
        (self.root / "work/ref_review.json").write_text('{"notes":"new"}')
        self.assertFalse(any(r["state"] == "review" for r in self.rows().values()))
        (self.root / impact.READY).write_bytes(b"eyelid")
        row = self.rows()["preview"]
        self.assertIn(impact.READY, row["reasons"][0])
        self.assertEqual(self.rows()["rig"]["state"], "unknown")
        (self.root / impact.READY).write_bytes(b"another edit")
        with self.assertRaises(InvalidInput):
            self.call("review", step="preview", token=row["token"])
        self.call("review", step="preview", token=self.rows()["preview"]["token"])
        self.assertEqual(self.rows()["preview"]["state"], "reviewed")
        self.assertEqual(self.rows()["vrm"]["state"], "review")
        self.assertIn("正式发布", impact.agent_note(self.store, "demo"))

    def test_expression_source_target_scopes_and_reused_protection(self):
        self.assertEqual(list(self.plan("expressions/build")["inputs"]), [impact.READY])
        (self.root / impact.PRE).write_bytes(b"original")
        plan = self.plan("expressions/build")
        self.assertEqual(list(plan["inputs"]), [impact.PRE])
        self.assertNotIn(impact.PRE, plan["overwrite"])
        self.assertEqual(plan["protect"], ["expressions"])
        saved = history.execute(self.store, "demo", dict(action="save", expected_revision=1, stage="expressions"))
        self.assertEqual(self.apply(plan, dict)["protection"], [saved["saved"]["id"]])
        for target, expected in [("both", ["proportion", "rig"]), ("character", ["proportion"]), ("vrm", ["rig"])]:
            self.assertEqual(self.plan("materials/reapply", target=target)["protect"], expected)
        self.assertEqual(self.plan("export-release")["protect"], ["vrm"])

    def test_input_changed_during_build_is_not_certified(self):
        def edit_during_build():
            (self.root / impact.BASE).write_bytes(b"external edit")
            (self.root / impact.CHAR).write_bytes(b"rebuilt")
            return {}
        self.apply(self.plan(), edit_during_build)
        row = self.rows()["proportion"]
        self.assertEqual(row["state"], "review")
        self.assertIn(impact.BASE, " ".join(row["reasons"]))

    def test_no_success_record_after_failure_and_no_write_if_backup_fails(self):
        build = Mock()
        with patch.object(history, "_archive", side_effect=OSError("disk full")):
            with self.assertRaisesRegex(InvalidInput, "disk full"):
                self.apply(self.plan(), build)
        build.assert_not_called()
        def interrupted():
            (self.root / impact.RIGGED).write_bytes(b"partial")
            raise BlenderStepError("stopped")
        with self.assertRaises(BlenderStepError):
            self.apply(self.plan("rig/build-vrm"), interrupted)
        self.assertIsNone(self.call("status")["last_build"])
        self.assertEqual(self.rows()["rig"]["state"], "review")
        self.assertTrue(list((self.root / ".history/snapshots").glob("*.json")))

    def test_cli_mcp_same_plan_no_raw_options_on_disk(self):
        repo = Path(__file__).resolve().parents[1]
        args = ["--projects-root", str(self.root.parent)]
        plan = self.plan("expressions/build")
        cli = subprocess.check_output([sys.executable, "-m", "server.cli", *args, "impact", "preview",
                                       "--id", "demo", "--expected-revision", "1",
                                       "--operation", "expressions/build"], cwd=repo)
        self.assertEqual(json.loads(cli)["impact"], plan)
        call = dict(id=1, method="tools/call", params=dict(name="impact", arguments=dict(
            id="demo", expected_revision=1, action="preview", operation="expressions/build")))
        out = subprocess.check_output([sys.executable, "mcp/history_stdio.py", *args], cwd=repo,
                                      input=json.dumps(call) + "\n", text=True)
        self.assertEqual(json.loads(json.loads(out)["result"]["content"][0]["text"])["impact"], plan)
        self.apply(self.plan(notes="sample private text"), dict, notes="sample private text")
        for path in (self.root / ".history/operations").glob("*.json"):
            self.assertNotIn("sample private text", path.read_text())

    def promotion(self, stage, files, goal, **fields):
        records = impact._records(self.root)
        event = impact._append(self.root, records, self.store.get_project("demo"), "rework", {},
                               changes={stage: files}, workspace=f"{len(records):032x}", goal=goal, **fields)
        return history._hash(event)

    def test_expression_uses_pre_backup_and_keeps_upstream_goal_separate(self):
        (self.root / impact.PRE).write_bytes(b"later neck fix")
        self.promotion("proportion", [impact.CHAR, impact.BASE], "修顺虹膜下缘")
        self.promotion("expressions", [impact.READY], "眼线收尾")
        self.promotion("rig", [impact.READY, impact.PRE], "补颈顶")
        plan = self.plan("expressions/build")
        neck, lash, iris = plan["checks"]
        self.assertEqual(neck["kind"], "overwrite")
        self.assertEqual(neck["inputs"], [impact.PRE])
        self.assertEqual(neck["files"], [impact.READY])
        self.assertEqual(lash["inputs"], [])
        self.assertEqual(iris["kind"], "reference")
        self.assertFalse(iris["files"])
        self.assertEqual(self.plan("export-release")["checks"], [])
        self.assertEqual(self.plan("rig/export-input")["checks"], [])
        self.assertEqual([c["original_goal"] for c in self.plan("materials/reapply", target="character")["checks"]],
                         ["修顺虹膜下缘"])
        self.assertEqual(len(self.plan("materials/reapply", target="vrm")["checks"]), 2)
        self.assertFalse((self.root / ".history/snapshots").exists())

    def test_assembly_and_proportion_preserve_downstream(self):
        self.promotion("proportion", [impact.CHAR, impact.BASE], "刘海黑边")
        self.promotion("rig", [impact.READY, impact.PRE], "头颈调整")
        later, direct = self.plan("assemble")["checks"]
        self.assertEqual(later["kind"], "downstream")
        self.assertEqual(later["files"], [impact.READY])
        self.assertEqual(direct["inputs"], [])
        self.assertIn(impact.BASE, direct["files"])
        self.assertEqual(self.plan()["checks"][1]["inputs"], [impact.BASE])
        self.assertEqual(self.plan("rig/build-vrm")["checks"][0]["kind"], "overwrite")

    def test_stage_note_and_archive_invalidate_confirmation_without_rev_bump(self):
        from server.services import notebook
        def write(**kw):
            return notebook.execute(self.store, "demo", dict(expected_revision=1, **kw))
        plan = self.plan("expressions/build")
        key = write(action="add", stage="proportion",
                    note=dict(subject="瞳孔", check="查下缘", targets=["expressions"]))["entry"]
        with self.assertRaises(InvalidInput):
            self.apply(plan, self.fail)
        self.assertFalse(self.plan()["checks"])
        noted = self.plan("expressions/build")
        self.assertEqual(noted["checks"][0]["check"], "查下缘")
        write(action="archive", entry=key)
        with self.assertRaises(InvalidInput):
            self.apply(noted, self.fail)
        self.assertFalse(self.plan("expressions/build")["checks"])
        self.assertFalse((self.root / ".history/snapshots").exists())

    def test_post_build_recheck_is_bound_to_outputs_and_real_backup(self):
        self.promotion("proportion", [impact.CHAR], "颈顶")
        scene = self.root / impact.CHAR
        saved = history.execute(self.store, "demo", dict(expected_revision=1, stage="proportion", action="save"))["saved"]
        def change():
            scene.write_bytes(b"adjusted")
            return {}
        result = self.apply(self.plan(), change)
        receipt = result["rechecks"]["proportion"]
        self.assertEqual(receipt["recovery"][0]["id"], saved["id"])
        self.assertEqual(receipt["recovery"][0]["version"], 1)
        self.assertEqual(receipt["changed"], [impact.CHAR])
        self.assertEqual(self.apply(self.plan(), dict)["rechecks"], {})
        row = self.rows()["proportion"]
        self.assertEqual(row["recheck"], receipt)
        self.assertEqual(row["state"], "review")
        self.assertIn("颈顶", impact.agent_note(self.store, "demo"))
        scene.write_bytes(b"external change")
        self.assertIsNone(self.rows()["proportion"]["recheck"])
        with self.assertRaises(InvalidInput):
            self.call("review", step="proportion", token=row["token"])
        scene.write_bytes(b"adjusted")
        self.assertEqual(self.rows()["proportion"]["recheck"], receipt)
        self.call("review", step="proportion", token=self.rows()["proportion"]["token"])
        self.assertIsNone(self.rows()["proportion"]["recheck"])
        self.assertEqual(self.rows()["proportion"]["state"], "reviewed")
        self.assertEqual(scene.read_bytes(), b"adjusted")

    def test_noop_and_unrelated_output_do_not_fabricate_overwrite(self):
        self.promotion("proportion", [impact.CHAR], "发型")
        self.assertFalse(self.apply(self.plan(), dict)["rechecks"])
        def change():
            (self.root / "work/assembly_params.json").write_text("{}")
            return {}
        self.assertFalse(self.apply(self.plan(), change)["rechecks"])
        self.assertIsNone(self.rows()["proportion"]["recheck"])

    def test_one_reminder_per_rework_and_reused_baseline_after_restore(self):
        self.promotion("proportion", [impact.BASE, impact.CHAR], "头发")
        def build():
            for path in (impact.BASE, impact.CHAR):
                (self.root / path).write_bytes(b"built")
            return {}
        result = self.apply(self.plan("assemble"), build)
        self.assertEqual(list(result["rechecks"]), ["proportion"])
        receipt = result["rechecks"]["proportion"]
        self.assertCountEqual(receipt["checks"][0]["files"], [impact.BASE, impact.CHAR])
        args = dict(stage="proportion", expected_revision=1, snapshot=receipt["recovery"][0]["id"])
        compare = history.execute(self.store, "demo", dict(args, action="compare"))
        history.execute(self.store, "demo", dict(args, action="restore", token=compare["token"]))
        self.assertIsNone(self.rows(2)["proportion"]["recheck"])

    def test_new_model_and_metadata_only_change_do_not_prompt_for_old_stage_notes(self):
        from server.services import notebook
        notebook.execute(self.store, "demo", dict(expected_revision=1, action="add", stage="proportion",
                                                   note=dict(subject="虹膜", check="检查下缘")))
        def change():
            (self.root / "work/assembly_params.json").write_text("{}")
            return {}
        self.assertFalse(self.apply(self.plan(), change)["rechecks"])
        for path in (impact.READY, "exports/avatar_preview.vrm"):
            (self.root / path).unlink()
        self.assertFalse(self.plan("expressions/build")["checks"])

    def test_archive_only_hides_affected_check_and_invalidates_old_review_token(self):
        from server.services import notebook
        key = self.promotion("proportion", [impact.CHAR], "刘海")
        self.promotion("proportion", [impact.CHAR], "虹膜")
        def change():
            (self.root / impact.CHAR).write_bytes(b"new")
            return {}
        self.apply(self.plan(), change)
        row = self.rows()["proportion"]
        notebook.execute(self.store, "demo", dict(expected_revision=1, action="archive", entry=key))
        active, = self.rows()["proportion"]["recheck"]["checks"]
        self.assertEqual(active["original_goal"], "虹膜")
        with self.assertRaises(InvalidInput):
            self.call("review", step="proportion", token=row["token"])

    def test_rebuilt_scene_brings_back_pending_check_after_an_unrelated_build(self):
        self.promotion("rig", [impact.PRE, impact.READY], "颈顶")
        self.promotion("proportion", [impact.CHAR], "虹膜")
        def build():
            (self.root / impact.READY).write_bytes(b"new")
            return {}
        result = self.apply(self.plan("expressions/build"), build)
        receipt = result["rechecks"]["preview"]
        self.assertEqual(receipt["recovery"][0]["stage"], "expressions")
        self.assertEqual([c["kind"] for c in receipt["checks"]], ["reference", "overwrite"])
        self.apply(self.plan("export-release"), dict)
        self.assertEqual(self.rows()["preview"]["recheck"], receipt)

    def test_linked_operation_directory_rejected(self):
        (self.root / ".history").mkdir()
        (self.root / ".history/operations").symlink_to(self.root / "exports", target_is_directory=True)
        with self.assertRaises(InvalidInput):
            self.call("protect", stage="rig")
