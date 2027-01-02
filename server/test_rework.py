# SPDX-License-Identifier: Apache-2.0
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_access import project_access
from server.project_store import ProjectStore, _sha256_file
from server.services import InvalidInput, StaleRevision, expressions, history, impact, notebook, rework, rigging


def vrm(name, bound=True):
    from server.test_rework_diff import model

    def edit(doc, blob):
        doc["name"] = name
        if not bound:
            doc["extensions"]["VRMC_vrm"].pop("expressions")
    return model(edit)


class ReworkTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.project = self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.scene = self.root / impact.READY
        self.preview = self.root / rework.PREVIEW
        self.scene.write_bytes(b"BLENDER original")
        self.preview.write_bytes(vrm("original"))
        (self.root / "work/springs.json").write_text("{}")
        (self.root / "exports/avatar.vrm").write_bytes(b"release")
        (self.root / impact.CHAR).write_bytes(b"BLENDER assembled")
        self.inputs = dict(stage="rig", paths=sorted(rework.PAIR), goal="裙摆", preserve="表情和视线")

    def call(self, action, rev=1, **args):
        return rework.execute(self.store, "demo", dict(expected_revision=rev, action=action, **args))

    def start(self, **overrides):
        result = self.call("create", **{**self.inputs, **overrides})
        self.key = result["task"]["workspace"]
        self.path = Path(result["directory"])
        self.files = self.path / "files"
        return result

    def inspect(self, rev=1):
        return self.call("inspect", rev, workspace=self.key)

    def change(self):
        (self.files / impact.READY).write_bytes(b"BLENDER modified")
        (self.files / rework.PREVIEW).write_bytes(vrm("modified"))
        return self.inspect()

    def accept(self, report, rev=1):
        return self.call("accept", rev, workspace=self.key, token=report["token"])

    def test_texture_detail_survives_custom_text_reopen_and_feedback(self):
        (self.root / "parts/group_hair.glb").touch()
        (self.root / "textures/texture_hair_01.glb").touch()
        for name in ("preview_head.glb", "preview_body.glb", "character_assembly_base.blend"):
            (self.root / "work" / name).touch()
        (self.root / "work/proportion_state.json").write_text("{}")
        assembly = self.root / "work/assembly_params.json"
        assembly.write_text('{"textured_groups":["hair"]}')
        paths = [p for p in self.call("list", stage="proportion")["choices"] if p.startswith("work/")]
        args = dict(stage="proportion", paths=paths, goal="高光淡一点", preserve="保留蓝色")
        for mode, section in [("hair", "hair-strands"), ("clothing", "clothing-and-ornaments")]:
            created = self.start(**args, texture_detail=mode)
            again = self.inspect()
            updated = self.call("continue", workspace=self.key, token=again["token"], feedback="再柔和一些")
            for data in (created, again, updated, self.inspect()):
                self.assertEqual(data["task"]["texture_detail"], mode)
                message = data["agent_instruction"]
                for text in (args["goal"], args["preserve"], "uv-texture-and-mtoon-assembly/SKILL.md",
                             "texture-detail.md#" + section, "仅用宿主内置生图", "不另行上传或付费"):
                    self.assertIn(text, message)
            self.assertIn("再柔和一些", updated["agent_instruction"])
        assembly.write_text('{"textured_groups":["head"]}')
        with self.assertRaisesRegex(InvalidInput, "过期"):
            self.start(**args, texture_detail="hair")
        normal = self.start(**args)
        self.assertNotIn("texture_detail", normal["task"])
        self.assertNotIn("texture-detail.md", normal["agent_instruction"])

    def test_texture_detail_rejects_unknown_mode_or_wrong_stage(self):
        for overrides in (dict(texture_detail="hair"), dict(texture_detail="wrong", stage="proportion",
                         paths=[impact.CHAR]), dict(texture_detail=[], stage="proportion", paths=[impact.CHAR])):
            with self.assertRaisesRegex(InvalidInput, "发丝或服饰"):
                self.start(**overrides)

    def test_static_pair_reuses_unchanged_body_and_rejects_drift(self):
        work = self.root / "work"
        for name, data in [("preview_head.glb", b"old"), ("preview_body.glb", b"body"),
                           ("proportion_state.json", b"{}"), ("material_styles.json", b"{}")]:
            (work / name).write_bytes(data)
        fresh = self.start(stage="proportion", paths=["work/preview_head.glb"])
        self.assertNotIn("static_comparison", fresh)
        head = self.files / "work/preview_head.glb"
        head.write_bytes(b"patched")
        result = self.inspect()
        view = result["static_comparison"]
        self.assertIn(view["url"], result["agent_instruction"])
        self.assertNotIn(result["token"], view["url"])
        pair, = view["pairs"]
        self.assertEqual(pair["before"]["head"]["path"], "work/preview_head.glb")
        self.assertIn(self.key, pair["after"]["head"]["path"])
        for key in ("body", "state", "styles"):
            self.assertEqual(pair["before"][key], pair["after"][key])
        self.assertEqual(view, self.inspect()["static_comparison"])
        head.write_bytes(b"patched again")
        self.assertNotEqual(view["url"], self.inspect()["static_comparison"]["url"])
        (work / "preview_body.glb").write_bytes(b"other")
        self.assertNotIn("static_comparison", self.inspect())

    def test_static_and_dynamic_vrm_reviews_coexist(self):
        self.start()
        report = self.change()
        self.assertIn("viewer", report)
        pair, = report["static_comparison"]["pairs"]
        self.assertEqual(pair["label"], rework.PREVIEW)
        self.assertNotIn("avatar.vrm", str(pair))

    def test_scope_and_isolation(self):
        self.assertFalse((self.root / ".rework").exists())
        choices = self.call("list", stage="expressions")["choices"]
        self.assertNotIn("exports/avatar.vrm", choices)
        for paths in ([], ["../project.json"], ["project.json"], ["exports/avatar.vrm"],
                      [impact.READY], [impact.CHAR], ["work/work_character_vrm_ready.blend"]):
            with self.subTest(paths=paths), self.assertRaises(InvalidInput):
                self.start(paths=paths)
        with self.assertRaises(InvalidInput):
            self.start(preserve=" ")
        with self.assertRaises(InvalidInput):
            self.call("inspect", workspace="../work")
        report = self.start()
        self.assertFalse(report["can_accept"])
        self.assertIn("表情和视线", report["agent_instruction"])
        self.assertIn(str(self.path), report["agent_instruction"])
        self.assertFalse(os.path.samefile(self.scene, self.files / impact.READY))
        self.assertFalse((self.files / "work/springs.json").exists())
        self.assertEqual(len(self.store.list_projects()), 1)
        with self.assertRaises(InvalidInput):
            self.accept(report)

    def test_incomplete_or_extra_files_cannot_land(self):
        self.start()
        (self.files / impact.READY).write_bytes(b"BLENDER changed")
        self.assertFalse(self.inspect()["can_accept"])
        (self.files / rework.PREVIEW).write_bytes(b"broken")
        self.assertFalse(self.inspect()["can_accept"])
        self.change()
        (self.files / "work/model.blend1").write_bytes(b"backup")
        (self.path / "scratch/notes.txt").write_text("private")
        self.assertTrue(self.inspect()["can_accept"])
        other = self.files / "work/springs.json"
        other.write_text("{}")
        with self.assertRaises(InvalidInput):
            self.accept(self.inspect())
        other.unlink()
        (self.files / impact.READY).unlink()
        self.assertFalse(self.inspect()["can_accept"])
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")

    def test_rig_art_limit_survives_rework_and_explicit_updates_keep_grade(self):
        draft = self.start(rig_art_extra_limit=5, review_mode="quick")
        report = self.inspect()
        for current in (draft, report):
            self.assertEqual(current["review"]["rigArt"]["extraLimit"], 5)
            self.assertIn("extraLimit=5", current["agent_instruction"])
        updated = self.call("continue", workspace=self.key, token=report["token"], feedback="不要补图",
                            rig_art_extra_limit=0)
        self.assertEqual(updated["review"]["key"], report["review"]["key"])
        self.assertEqual(updated["review"]["rigArt"]["extraLimit"], 0)
        self.assertEqual(updated["review"]["rigArt"]["source"], _sha256_file(self.preview))
        self.assertEqual(updated["review"]["mode"], "quick")
        self.assertIn("extraLimit=0", updated["agent_instruction"])

    def test_legacy_rig_workspaces_migrate_without_reopening_old_review(self):
        from server.services import review_policy
        for has_review in (False, True):
            self.start(review_mode="quick")
            task = rework._read(self.path.parent, self.key, "demo")
            task.pop("expected")
            old = task.pop("review")
            if has_review:
                old.pop("rigArt")
                old.pop("key")
                old.update(schema=2)
                task["review"] = review_policy.save_plan(self.path/"scratch", old)
                key = task["review"]["key"]
            rework._save(self.path, task)
            state = self.inspect()
            self.assertNotIn("review", state)
            self.assertIn("旧工作区", state["agent_instruction"])
            self.assertNotIn("agent_review.mjs self", state["agent_instruction"])
            current = self.call("continue", workspace=self.key, token=state["token"], feedback="复核腕部")
            self.assertEqual(current["review"]["schema"], 3)
            self.assertEqual(current["review"]["expected"], {})
            self.assertEqual(current["review"]["rigArt"]["source"], _sha256_file(self.preview))
            if has_review:
                self.assertEqual(current["review"]["mode"], "quick")
                old_dir = self.path/"scratch"/"agent-reviews"/key
                cli = ["node", "server/agent_review.mjs"]
                http = review_policy.status(self.root, "demo", dict(key=key, workspace=self.key), self.project)
                self.assertEqual(http["report"]["state"], "stale")
                self.assertEqual(json.loads(subprocess.check_output([*cli,"status",old_dir]))["state"], "stale")
                result = subprocess.run([*cli,"self",old_dir, self.path/"unused.json"], capture_output=True)
                self.assertIn("刷新任务包", result.stderr.decode())

    def test_rig_limit_change_keeps_p00_and_uses_current_workspace(self):
        from server.services import review_policy
        subprocess.check_call(["node", "--input-type=module", "-e", """
            import {Output} from './web/part_glb.mjs';
            import {writeFile} from 'node:fs/promises';
            const out = new Output();
            out.doc.extensions = {VRMC_vrm:{specVersion:'1.0'}};
            await writeFile(process.argv[1], out.bytes());
        """, str(self.preview)])
        draft = self.start(rig_art_extra_limit=5, review_mode="quick")
        data = dict(files=[dict(role=p, path=p) for p in self.inputs["paths"]],
                    coverage="腕口", criticalGaps=[], openP00=["左腕断开"],
                    rigComparison=[dict(role=rework.PREVIEW, unavailable="测试缺图")])
        folder = self.path/"scratch"
        def submit(review):
            (folder/"self.json").write_text(json.dumps(data))
            return subprocess.run(["node", "server/agent_review.mjs", "self",
                                   folder/"agent-reviews"/review["key"], folder/"self.json"],
                                  capture_output=True, text=True)
        self.assertEqual(submit(draft["review"]).returncode, 0)
        cli = [sys.executable, "-m", "server.cli", "--projects-root", str(self.root.parent),
               "rework", "continue", "--id", "demo", "--expected-revision", "1", "--workspace", self.key,
               "--token", draft["token"], "--feedback", "不再补图", "--rig-art-extra-limit", "0"]
        current = json.loads(subprocess.check_output(cli))
        self.assertEqual(current["review"]["rigArt"]["extraLimit"], 0)
        data["openP00"] = []
        self.assertIn("p00FollowUp", submit(current["review"]).stderr)
        body = dict(workspace=self.key, key=draft["review"]["key"])
        status = review_policy.status(self.root, "demo", body, self.project)
        self.assertEqual(status["report"]["self"]["openP00"], ["左腕断开"])
        self.assertEqual(status["review"]["rigArt"]["extraLimit"], 0)
        self.assertEqual(self.inspect()["review"], current["review"])

    def test_body_review_follows_rig_rework_only(self):
        draft = self.start()
        self.assertNotIn("expression_review.mjs start", draft["agent_instruction"])
        report = self.call("diff", workspace=self.key)
        self.assertEqual(report["diff"]["checks"][:4], ["squat", "crouch", "run", "pickup"])
        later = self.call("continue", workspace=self.key, token=report["token"], feedback="核对裙摆")
        for result in (draft, report, later):
            self.assertEqual(result["agent_instruction"].count(rigging.BODY_REVIEW), 1)
            for cue in ("人体形态与自然运动优先", "当前版本能否交付", "相对基线有何变化", "基线已有的缺陷"):
                self.assertIn(cue, result["agent_instruction"])
            self.assertIn("目标及受牵连部位", result["agent_instruction"])
            self.assertIn("only 仅选涉及的部位", result["agent_instruction"])
            self.assertNotIn("固定六图", result["agent_instruction"])
            self.assertIn("rig_art.mjs compare", result["agent_instruction"])
            self.assertIn("openP00", result["agent_instruction"])
            self.assertIn("hostForm", result["agent_instruction"])
            self.assertIn("另请新上下文制作员", result["agent_instruction"])
            self.assertNotIn("只读复检不派修", result["agent_instruction"])
            self.assertIn("先看完整造型", result["agent_instruction"])
            self.assertIn("逐姿态对照历史样例", result["agent_instruction"])
            self.assertIn("docs/joint-structure.md", result["agent_instruction"])
            for cue in ("docs/weight-trial.md", "--weight-trial", "server.joint_candidate", "不自动接回"):
                self.assertIn(cue, result["agent_instruction"])
            for cue in ("全身快查", "docs/body-motion.md", "server.body_candidate", "--clip", "--body-diff"):
                self.assertIn(cue, result["agent_instruction"])
            self.assertIn("docs/joint-diff.md", result["agent_instruction"])
            self.assertIn("换点或遮挡时不直接相减", result["agent_instruction"])
            self.assertIn("贴合与轮廓分开检查", result["agent_instruction"])
            self.assertIn("动态退步对照", result["agent_instruction"])
            self.assertIn("空清单不代表合格", result["agent_instruction"])
            self.assertIn("动态轮廓", result["agent_instruction"])
            self.assertIn("保留呈现腿形的裤腿", result["agent_instruction"])
            self.assertIn("证据不足标为未验证", result["agent_instruction"])
            self.assertIn("单独记录残余穿插", result["agent_instruction"])
        other = self.start(stage="expressions")
        self.assertNotIn("姿态优先级", other["agent_instruction"])
        self.assertNotIn("深蹲起身", other["agent_instruction"])
        self.assertNotIn("crouch", self.call("diff", workspace=self.key)["diff"]["checks"])

    def test_review_mode_is_frozen_and_legacy_expression_workspace_migrates(self):
        draft = self.start(stage="expressions", review_mode="quick")
        self.assertEqual("self", draft["review"]["method"])
        self.assertEqual(draft["review"], self.inspect()["review"])
        self.assertNotIn("独立验收", self.inspect()["agent_instruction"])
        directory = self.root / ".rework" / self.key
        task = rework._read(directory.parent, self.key, "demo")
        del task["review"]
        rework._save(directory, task)
        old = self.inspect()
        self.assertNotIn("review", old)
        self.assertNotIn("expression_review.mjs start", old["agent_instruction"])
        self.assertFalse(old["can_accept"])
        new = self.call("continue", workspace=self.key, token=old["token"], feedback="复查原稿")
        self.assertIn("expressionArt", new["review"])
        self.assertIn("agent_review.mjs self", new["agent_instruction"])

    def test_expression_gate_uses_active_nonzero_morph_targets(self):
        import struct
        from server.services.vrm_diff import Model, preview_expression_count
        from server.test_rework_diff import model

        for case in ("zero", "static", "offstage", "index", "color", "texture", "valid"):
            def mutate(doc, blob):
                expr = doc["extensions"]["VRMC_vrm"]["expressions"]["preset"]["blink"]
                bind = expr["morphTargetBinds"][0]
                if case == "zero":
                    bind["weight"] = 0
                elif case == "static":
                    acc = doc["meshes"][0]["primitives"][0]["targets"][0]["POSITION"]
                    offset = doc["bufferViews"][doc["accessors"][acc]["bufferView"]]["byteOffset"]
                    struct.pack_into("<f", blob, offset, 0.)
                elif case == "offstage":
                    doc["scene"] = 0
                    doc["scenes"] = [{"nodes":[]}]
                elif case == "index":
                    bind["index"] = 99
                elif case in ("color", "texture"):
                    expr.clear()
                    if case == "color":
                        expr["materialColorBinds"] = [dict(material=0, type="color", targetValue=[1,0,0,1])]
                    else:
                        expr["textureTransformBinds"] = [dict(material=0, scale=[1,1], offset=[.5,0])]
            with self.subTest(case=case):
                raw = model(mutate)
                self.preview.write_bytes(raw)
                expected = None if case == "index" else len(Model(raw).effective.intersection({"blink"}))
                self.assertEqual(preview_expression_count(self.root), expected)
                if case in ("valid", "color", "texture"):
                    self.assertEqual(expected, 1)
                    self.assertEqual(len(self.start(stage="expressions")["review"]["expressionArt"]["missing"]),6)
                else:
                    self.assertFalse(expected)
                    with self.assertRaisesRegex(InvalidInput, "索引" if case == "index" else "首次制作"):
                        self.start(stage="expressions")
        draft = self.change()
        self.assertTrue(draft["can_accept"])
        self.preview.write_bytes(vrm("unbound", bound=False))
        report = self.inspect()
        self.assertFalse(report["can_accept"])
        self.assertIn("首次制作", str(report["problems"]))

    def test_rig_only_preview_cannot_bypass_first_expression_art(self):
        (self.root / "work/vrm_preview_check.json").write_text('{"base_expression_count":13}')
        self.preview.write_bytes(vrm("unbound", bound=False))
        from server.http_api.project_views import build_stage56_payload
        data = build_stage56_payload(self.root, "demo", {}, self.root / "donor")
        self.assertEqual(data["vrm_check"]["base_expression_count"], 0)
        with self.assertRaisesRegex(InvalidInput, "首次制作"):
            self.start(stage="expressions")
        self.start(stage="rig")

    def test_expression_review_stays_scoped_to_the_workspace(self):
        draft = self.start(stage="expressions", goal="修复嘴角", preserve="眼妆")
        report = self.call("diff", workspace=self.key)
        later = self.call("continue", workspace=self.key, token=report["token"], feedback="复查半开口")
        for result in (draft, self.inspect(), report, later):
            prompt = result["agent_instruction"]
            self.assertIn(expressions.EXPRESSION_CHECKS, prompt)
            self.assertIn("独立验收", prompt)
            self.assertIn("原评审定向复验", prompt)
            self.assertIn("scratch", prompt)
            self.assertIn(str(self.files), prompt)
            self.assertIn("修复嘴角", prompt)
            self.assertIn("眼妆", prompt)
            self.assertNotIn("work_character_vrm_ready", prompt)
        self.assertIn("复查半开口", later["agent_instruction"])
        self.assertNotEqual(draft["review"]["key"], later["review"]["key"])
        from server.services import review_policy
        old = review_policy.execute(self.store, "demo", dict(action="status", expected_revision=1,
                                    workspace=self.key, key=draft["review"]["key"]))
        self.assertEqual(old["report"]["state"], "stale")
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_continue_preserves_copy_and_discard_never_publishes(self):
        self.start()
        draft = self.change()
        later = self.call("continue", workspace=self.key, token=draft["token"], feedback="也检查收脚")
        self.assertIn("也检查收脚", later["agent_instruction"])
        self.assertEqual(later["preview"], draft["preview"])
        with self.assertRaises(InvalidInput):
            self.accept(draft)
        self.call("discard", workspace=self.key, token=later["token"])
        with self.assertRaises(InvalidInput):
            self.accept(later)
        self.assertEqual(self.store.get_project("demo"), self.project)
        self.assertEqual(self.preview.read_bytes(), vrm("original"))
        self.assertFalse((self.root / ".history").exists())
        self.assertEqual(self.call("list", stage="rig")["tasks"][0]["status"], "discarded")

    def test_accept_only_changed_files_aliases_history_and_impact(self):
        self.start(paths=[*rework.PAIR, "work/springs.json"])
        mtime = (self.root / "work/springs.json").stat().st_mtime_ns
        result = self.accept(self.change())
        self.assertEqual(result["revision"], 2)
        self.assertEqual((self.root / "work/springs.json").stat().st_mtime_ns, mtime)
        self.assertEqual((self.root / "exports/avatar.vrm").read_bytes(), b"release")
        self.assertEqual(self.scene.read_bytes(), b"BLENDER modified")
        project = self.store.get_project("demo")
        for path in rework.PAIR:
            alias = rework.MIRRORS[path]
            asset = project["assets"][Path(alias).stem]
            self.assertEqual(asset["sha256"], _sha256_file(self.root / path))
            self.assertEqual((self.root / alias).read_bytes(), (self.root / path).read_bytes())
        status = impact.execute(self.store, "demo", dict(expected_revision=2, action="status"))
        self.assertEqual(status["steps"][-1]["state"], "review")
        self.assertEqual(status["last_build"]["workspace"], self.key)
        self.assertIn(self.key[:8], impact.agent_note(self.store, "demo"))
        args = dict(expected_revision=2, stage="rig", snapshot=result["backup"]["id"])
        diff = history.execute(self.store, "demo", dict(args, action="compare"))
        history.execute(self.store, "demo", dict(args, action="restore", token=diff["token"]))
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")
        self.assertEqual(self.preview.read_bytes(), vrm("original"))
        self.assertEqual(self.store.get_project("demo")["assets"], {})

    def test_stale_preview_unchanged_revision_and_upstream_edit(self):
        self.start()
        draft = self.change()
        (self.files / impact.READY).write_bytes(b"BLENDER another")
        with self.assertRaises(InvalidInput):
            self.accept(draft)
        (self.root / impact.CHAR).write_bytes(b"BLENDER changed upstream")
        self.assertFalse(self.inspect()["can_accept"])
        with self.assertRaises(InvalidInput):
            self.accept(self.inspect())
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")

    def test_conflicting_proposals_and_revision_checks(self):
        self.start()
        first, first_key = self.change(), self.key
        self.start()
        self.accept(self.change())
        self.key = first_key
        with self.assertRaises(StaleRevision):
            self.accept(first)
        self.assertFalse(self.inspect(2)["can_accept"])
        with self.assertRaises(InvalidInput):
            self.accept(first, 2)

    def draft(self, report):
        return self.call("handoff", workspace=self.key, token=report["token"],
                         note=dict(subject="袖山", check="抬臂检查肩部", targets=["expressions"]))

    def test_handoff_is_private_until_accept_and_keeps_model_diff(self):
        initial = self.start()
        with self.assertRaises(InvalidInput):
            self.draft(initial)
        self.change()
        report = self.call("diff", workspace=self.key)
        drafted = self.draft(report)
        self.assertEqual(drafted["review_digest"], report["review_digest"])
        self.assertEqual(self.inspect()["handoff"]["subject"], "袖山")
        self.assertEqual(notebook.brief(self.store, "demo", "expressions"), "")
        with self.assertRaises(InvalidInput):
            self.accept(report)
        self.accept(drafted)
        self.assertEqual(notebook.brief(self.store, "demo", "rig"), "")
        entry, = notebook.execute(self.store, "demo", dict(expected_revision=2, action="list"))["entries"]
        self.assertEqual(entry["note"], drafted["handoff"])
        self.assertEqual(entry["workspace"], self.key)
        self.assertEqual(entry["revision"], 2)
        self.assertIn(impact.READY, entry["files"])
        self.assertIn("抬臂检查肩部", notebook.brief(self.store, "demo", "expressions"))

    def test_file_change_or_feedback_prevents_stale_handoff(self):
        self.start()
        first = self.draft(self.change())
        updated = self.call("continue", workspace=self.key, token=first["token"], feedback="再调整")
        self.assertTrue(updated["stale_handoff"])
        self.draft(updated)
        (self.files / impact.READY).write_bytes(b"BLENDER final")
        final = self.inspect()
        self.assertTrue(final["stale_handoff"])
        self.assertNotIn("handoff", final)
        self.assertNotIn("handoff", final["task"])
        self.accept(final)
        brief = notebook.brief(self.store, "demo", "expressions")
        self.assertNotIn("袖山", brief)
        self.assertIn("仅原任务目标", brief)

    def test_discard_and_clear_do_not_publish(self):
        self.start()
        drafted = self.draft(self.change())
        cleared = self.call("handoff", workspace=self.key, token=drafted["token"], note={})
        self.assertNotIn("handoff", cleared)
        self.call("discard", workspace=self.key, token=self.draft(cleared)["token"])
        self.assertEqual(notebook.brief(self.store, "demo", "expressions"), "")

    def test_publish_failure_rolls_back_files_and_workspace(self):
        self.start()
        report = self.draft(self.change())
        with patch.object(self.store, "_atomic_write", side_effect=OSError("disk full")):
            with self.assertRaises(InvalidInput):
                self.accept(report)
        self.assertEqual(self.inspect()["task"]["status"], "open")
        self.assertEqual(notebook.brief(self.store, "demo", "expressions"), "")
        self.assertIsNone(impact.execute(self.store, "demo", dict(expected_revision=1, action="status"))["last_build"])
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")
        self.assertEqual(self.preview.read_bytes(), vrm("original"))
        self.assertFalse((self.root / rework.MIRRORS[impact.READY]).exists())
        self.assertEqual(self.store.get_project("demo"), self.project)

    def test_unrelated_revision_requires_reinspection_preserves_project_data(self):
        self.start(stage="proportion", paths=[impact.CHAR])
        (self.files / impact.CHAR).write_bytes(b"BLENDER neck edit")
        old = self.inspect()
        self.store.set_default_provider("demo", "manual_web", expected_revision=1)
        with self.assertRaises(InvalidInput):
            self.accept(old, 2)
        self.accept(self.inspect(2), 2)
        self.assertEqual(self.store.get_project("demo")["default_provider"], "manual_web")
        self.assertEqual(self.scene.read_bytes(), b"BLENDER original")

    def test_links_lock_and_invalid_manifest_fail_closed(self):
        with project_access(self.store, "demo"):
            with self.assertRaises(InvalidInput):
                self.start()
        self.start()
        scene = self.files / impact.READY
        scene.unlink()
        scene.symlink_to(self.scene)
        self.assertFalse(self.inspect()["can_accept"])
        scene.unlink()
        os.link(self.scene, scene)
        self.assertFalse(self.inspect()["can_accept"])
        (self.path / "task.json").write_text("{}")
        with self.assertRaises(InvalidInput):
            self.inspect()

    def test_cli_and_mcp_use_the_same_workspace(self):
        repo = Path(__file__).resolve().parents[1]
        args = ["--projects-root", str(self.root.parent)]
        raw = subprocess.check_output([sys.executable, "-m", "server.cli", *args, "rework", "create",
            "--id", "demo", "--expected-revision", "1", "--stage", "rig", "--goal", "skirt",
            "--preserve", "hair", "--path", impact.READY, "--path", rework.PREVIEW], cwd=repo)
        workspace = json.loads(raw)["task"]["workspace"]
        request = dict(id=1, method="tools/call", params=dict(name="rework", arguments=dict(
            id="demo", expected_revision=1, action="inspect", workspace=workspace)))
        out = subprocess.check_output([sys.executable, "mcp/history_stdio.py", *args], cwd=repo,
                                      input=json.dumps(request) + "\n", text=True)
        self.assertEqual(json.loads(json.loads(out)["result"]["content"][0]["text"]), json.loads(raw))

        request["params"]["arguments"]["action"] = "diff"
        out = subprocess.check_output([sys.executable, "mcp/history_stdio.py", *args], cwd=repo,
                                      input=json.dumps(request) + "\n", text=True)
        mcp = json.loads(json.loads(out)["result"]["content"][0]["text"])
        cli = subprocess.check_output([sys.executable, "-m", "server.cli", *args, "rework", "diff",
            "--id", "demo", "--expected-revision", "1", "--workspace", workspace], cwd=repo)
        self.assertEqual(mcp["diff"], json.loads(cli)["diff"])
        self.assertIn("original=", mcp["viewer"])

    def test_comparison_lifetime_and_scope(self):
        self.start(expected={"mesh": ["*"]})
        token = self.inspect()["token"]
        result = self.call("diff", workspace=self.key)
        self.assertEqual(result["token"], token)
        self.assertEqual(result["diff"]["expected"], {"mesh": ["*"]})
        self.assertEqual(self.inspect()["diff"], result["diff"])
        with self.assertRaises(InvalidInput):
            self.call("diff", workspace=self.key, expected={"physics": ["*"]})
        self.assertTrue(self.change()["diff_stale"])
        report = self.call("diff", workspace=self.key)
        self.assertFalse(report["diff_stale"])
        next_round = self.call("continue", workspace=self.key, token=report["token"], feedback="再试")
        self.assertTrue(next_round["diff_stale"])
        self.assertNotIn("diff", next_round)
        self.call("diff", workspace=self.key)
        self.scene.write_bytes(b"BLENDER later")
        self.assertTrue(self.inspect()["diff_stale"])
        with self.assertRaises(InvalidInput):
            self.call("diff", workspace=self.key)

    def test_constraint_scope_binding_summary_and_old_cache(self):
        from server.test_rework_diff import model
        self.preview.write_bytes(model())
        self.start(expected={"constraint": ["bone_3"]})

        def edit(d, blob):
            d["skins"][0]["joints"].append(7)
            d["nodes"][3]["extensions"] = {
                "VRMC_node_constraint": dict(specVersion="1.0", constraint=dict(rotation=dict(source=0)))}
        (self.files / impact.READY).write_bytes(b"BLENDER modified")
        (self.files / rework.PREVIEW).write_bytes(model(edit))
        result = self.call("diff", workspace=self.key)
        self.assertEqual(result["diff"]["counts"], {"expected": 1, "unexpected": 1})  # bind/root
        self.assertEqual(result["diff"]["binding_counts"], {"unexpected": 1})
        self.assertIn("仅绑定表变化", self.inspect()["agent_instruction"])

        path = self.path / "diff.json"
        previous = result["diff"]
        previous["version"] = 1
        path.write_text(json.dumps(dict(diff=previous, digest=history._hash(previous))))
        report = self.inspect()
        self.assertTrue(report["diff_stale"])
        self.assertNotIn("diff", report)

    def test_expected_discrepancy_survives_inspect_without_blocking_acceptance(self):
        from server.services.rework_diff import group
        expected = {"skin": ["coat"]}
        self.start(expected=expected)
        self.change()
        vrm = group("skin", {}, {"coat": 1}, expected)
        blend = group("skin", {"coat": 1}, {}, expected)
        with patch("server.services.rework_diff.compare_vrm", return_value=[vrm]), \
             patch("server.services.rework_diff.compare_blend", return_value=[blend]):
            result = self.call("diff", workspace=self.key, blend=True)
        report = self.inspect()
        self.assertEqual(report["review_digest"], result["review_digest"])
        self.assertEqual(report["diff"]["review"]["discrepancies"], 1)
        self.assertIn("有 1 项在不同文件中的记录有差异", report["agent_instruction"])
        self.assertTrue(report["can_accept"])

    def test_scope_additions_are_explicit_additive_and_bound_to_this_round(self):
        original = {"material": ["cloth"]}
        self.start(expected=original)
        self.change()
        prior = self.call("diff", workspace=self.key)
        change = dict(add={"skin": ["left", "right"]}, reason="接缝开裂", confirmed=True)
        args = dict(expected_revision=1, workspace=self.key, action="continue", feedback="补接缝",
                    token=prior["token"], scope_change=change)
        def studio(**extra):
            return rework.execute(self.store, "demo", {**args, **extra}, studio=True)
        with self.assertRaises(InvalidInput):
            rework.execute(self.store, "demo", dict(args, studio=True))
        for bad in [None, {}, dict(change, confirmed=1), dict(change, reason=" "), dict(change, reason="x"*801),
                    *[dict(change, add=a) for a in ({}, {"mesh":["*"]}, {"skin":["x","x"]},
                                                    {"material":["cloth"]}, {"bad":["x"]}, {"skin":[" * "]})]]:
            with self.subTest(change=bad), self.assertRaises(InvalidInput):
                studio(scope_change=bad)
        with self.assertRaises(InvalidInput):
            studio(expected={"skin": ["*"]})
        with self.assertRaises(InvalidInput):
            studio(action="accept")
        self.assertEqual(self.inspect()["token"], prior["token"])
        result = studio()
        self.assertTrue(result["diff_stale"])
        task = result["task"]
        self.assertEqual(task["paths"], prior["task"]["paths"])
        self.assertEqual(task["preserve"], prior["task"]["preserve"])
        self.assertEqual(task["expected"], dict(original, skin=["left","right"]))
        event, = task["scope_history"]
        self.assertEqual((event["round"], event["before"], event["after"]), (2, original, task["expected"]))
        self.assertIn("接缝开裂", result["agent_instruction"])
        with self.assertRaises(InvalidInput):
            self.accept(prior)
        with self.assertRaises(InvalidInput):
            studio()
        again = studio(token=result["token"], scope_change=dict(change, add={"skin":["feet"]}))
        final = self.call("diff", workspace=self.key)
        self.assertEqual(final["diff"]["scope_history"][1]["before"], task["expected"])
        self.assertEqual(final["diff"]["expected"]["skin"], ["left","right","feet"])
        self.assertEqual(self.accept(again)["task"]["scope_history"][0], event)

    def test_studio_accept_binds_the_reviewed_report_even_when_files_match(self):
        self.start()
        changed = self.change()
        def accept(digest):
            return self.call("accept", workspace=self.key, token=changed["token"], review_digest=digest)
        before = self.call("diff", workspace=self.key)
        with self.assertRaises(InvalidInput):
            accept(None)
        with patch("server.services.rework_diff.compare_blend", return_value=[]):
            after = self.call("diff", workspace=self.key, blend=True)
        with self.assertRaises(InvalidInput):
            accept(before["review_digest"])
        self.assertEqual(accept(after["review_digest"])["revision"], 2)

    def test_changes_during_blender_check_do_not_publish(self):
        self.start()
        def during_check(*args):
            (self.files / impact.READY).write_bytes(b"BLENDER new")
            return []
        with patch("server.services.rework_diff.compare_blend", side_effect=during_check), self.assertRaises(InvalidInput):
            self.call("diff", workspace=self.key, blend=True)
        self.assertFalse((self.path / "diff.json").exists())

    def test_blender_optional_and_bad_cache_not_trusted(self):
        self.start()
        with patch("server.services.rework_diff.compare_blend", side_effect=FileNotFoundError()) as check:
            self.call("diff", workspace=self.key)
            check.assert_not_called()
            result = self.call("diff", workspace=self.key, blend=True)
            self.assertIn("场景未能检查", result["diff"]["sources"][1]["issues"][0])
        (self.path / "diff.json").write_text("invalid")
        self.assertTrue(self.inspect()["diff_stale"])
        self.assertNotIn("diff", self.inspect())
