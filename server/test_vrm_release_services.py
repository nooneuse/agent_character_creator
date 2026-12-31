# SPDX-License-Identifier: Apache-2.0
"""Direct service contracts for rigging, expression publication and release drafts."""

import base64
import json
import runpy
import shlex
import subprocess
import sys
import tempfile
import threading
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import Mock, patch

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, BlenderRunner
from server.project_store import ProjectStore, RevisionConflictError
from server.release_service import save_release_meta, validate_release_meta
from server.services import BlenderStepError, InvalidInput, StaleRevision, expressions, rigging


class TestVrmReleaseServices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo", name="Demo")
        self.project = self.store.project_dir("demo")
        self.work = self.project / "work"
        self.ready = self.work / "character_vrm_ready.blend"
        self.backup = self.work / "character_vrm_pre_expressions.blend"
        self.preview = self.project / "exports" / "avatar_preview.vrm"
        self.lock = threading.Lock()
        self.runner = BlenderRunner(lambda: "configured-blender")

    def snapshot(self):
        return {p.relative_to(self.project): p.read_bytes() for p in self.project.rglob("*") if p.is_file()}

    def test_export_input_and_register_manual_skeleton(self):
        char = self.work / "character.blend"
        char.write_bytes(b"local mesh and materials")
        args = [
            "configured-blender", "--background", "--python-exit-code", "1",
            "--python", str(BLENDER_SCRIPTS / "rig_and_weight.py"), "--", "export-rig-input",
            "--character-blend", str(char), "--out-glb", str(self.work / "rig_input_hairless.glb"),
            "--out-meta-json", str(self.work / "rig_input_meta.json"),
            "--qa-4view", str(self.work / "rig_input_hairless_4view.png"),
        ]

        def export(cmd, **kwargs):
            for flag in ("--out-glb", "--out-meta-json", "--qa-4view"):
                Path(cmd[cmd.index(flag) + 1]).write_bytes(b"generated")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        with patch("server.blender_runner.subprocess.run", side_effect=export) as run:
            result = rigging.export_input(self.store, "demo", self.runner)
        run.assert_called_once_with(args, cwd=None, timeout=None, capture_output=True, text=True, check=False)
        self.assertEqual(result.fields, {"path": "work/rig_input_hairless.glb", "meta_path": "work/rig_input_meta.json"})
        self.assertEqual(result.project["revision"], 1)
        body = {"expected_revision": 1, "filename": "manual/rig.FBX",
                "content_base64": "data:application/octet-stream;base64," + base64.b64encode(b"skeleton").decode()}
        uploaded = rigging.upload_fbx(self.store, "demo", body)
        self.assertEqual(uploaded.fields, {"revision": 2, "path": "work/rig_tripo_vrm.fbx"})
        asset = uploaded.project["assets"]["rig_tripo_vrm"]
        self.assertEqual(asset["source_meta"], {"stage": "manual_rig_fbx", "original_filename": "rig.FBX"})
        self.assertEqual((self.project / asset["path"]).read_bytes(), b"skeleton")
        before = self.snapshot()
        with self.assertRaises(RevisionConflictError):
            rigging.upload_fbx(self.store, "demo", {**body, "content_base64": "YQ=="})
        self.assertEqual(self.snapshot(), before)

    def rig_inputs(self):
        (self.work / "character.blend").write_bytes(b"local mesh, materials and Shape Keys")
        (self.work / "rig_input_meta.json").write_text("{}")
        (self.work / "rig_tripo_vrm.fbx").write_bytes(b"skeleton")

    def inspect_runner(self, failure=None):
        def run(script, args, *, factory_startup):
            self.assertTrue(factory_startup)
            self.assertEqual(script, BLENDER_SCRIPTS / "rig_and_weight.py")
            self.assertEqual(args[0], "inspect-rig")
            stage = Path(args[args.index("--out-dir") + 1])
            data = {"raw": {"leftHand": {"flags": ["off_hand"]}}, "mesh_issues": [],
                    "hand_vertices": {"left": 1, "right": 0}, "correction": {"state": "none"}}
            data["rig_group_coverage"] = {"requested": 2, "matched": 1, "missing": ["cuff"], "ambiguous": []}
            if "--corrections" in args:
                patch_data = json.loads(Path(args[args.index("--corrections") + 1]).read_text())
                if patch_data.get("enabled", True):
                    data["corrected"] = {"leftHand": {"flags": []}}
                    data["correction"]["state"] = "applied"
                else:
                    data["correction"]["state"] = "disabled"
            data["feet"] = {v: {side: {"flags": [], "limitations": ["missing_chain"]}
                                 for side in ("left", "right")} for v in ("raw", "corrected") if v in data}
            for name in ("skeleton_4view", "left_hand", "right_hand", "left_foot", "right_foot"):
                if name == "right_foot" and failure == "missing_foot":
                    continue
                (stage / f"rig_{name}.png").write_bytes(b"raw")
                if "corrected" in data and failure != "incomplete":
                    (stage / f"rig_{name}_corrected.png").write_bytes(b"corrected")
            (stage / "rig_diagnostics.json").write_text(json.dumps(data))
            if failure == "race":
                self.store.set_default_provider("demo", "tripo_cn", expected_revision=1)
            return subprocess.CompletedProcess(args, int(failure == "blender"), "invalid joint", "")
        return Mock(run=Mock(side_effect=run))

    def test_local_bundle_command_uses_actual_root_revision_and_no_transfer(self):
        store = ProjectStore(self.project / "other projects")
        store.create_project("sample")
        project = store.project_dir("sample")
        for name in ("character.blend", "rig_input_meta.json", "rig_tripo_vrm.fbx"):
            (project / "work" / name).touch()
        store.set_default_provider("sample", "tripo_cn", expected_revision=1)
        bundle = rigging.agent_bundle(store, "sample", {"inspection_only": True, "notes": "复核右手"})
        prompt = bundle["agent_instruction"]
        self.assertIn("复核右手", prompt)
        self.assertIn("rig_left_foot.png", prompt)
        self.assertIn("不能只凭数字", prompt)
        self.assertNotIn("rig/build-vrm", prompt)
        self.assertNotIn("rig/run-api", prompt)
        command, = [shlex.split(s) for s in prompt.split("`") if s.startswith("python3 ")]
        self.assertEqual(command[:3], ["python3", "-m", "server.cli"])
        runner = self.inspect_runner()
        with patch("server.blender_runner.BlenderRunner", return_value=runner), \
             patch.object(sys, "argv", command[2:]), patch("sys.stdout"):
            runpy.run_module("server.cli", run_name="__main__")
            self.assertTrue((project / "work/rig_diagnostics.json").is_file())
            self.assertFalse((project / "work/rig_corrections.json").exists())
            self.assertFalse((project / "exports/avatar_preview.vrm").exists())
            store.set_default_provider("sample", "tripo_global", expected_revision=2)
            with self.assertRaises(StaleRevision):
                runpy.run_module("server.cli", run_name="__main__")
        runner.run.assert_called_once()

    def test_body_review_in_build_and_trial_but_not_skeleton_only(self):
        before = self.snapshot()
        for options in ({}, {"trial": True}, {"inspection_only": True}):
            with self.subTest(options=options):
                prompt = rigging.agent_bundle(self.store, "demo", options)["agent_instruction"]
                if options.get("inspection_only"):
                    self.assertNotIn("全身快查", prompt)
                    self.assertNotIn("server.body_candidate", prompt)
                    self.assertNotIn("全身关键姿态", prompt)
                    self.assertNotIn("rig_views.mjs", prompt)
                    self.assertNotIn("--joint-diff", prompt)
                    self.assertNotIn("## 动作验收", prompt)
                    self.assertNotIn("自行派单", prompt)
                    self.assertNotIn("姿态优先级", prompt)
                    self.assertNotIn("深蹲起身", prompt)
                    self.assertNotIn("人体形态与自然运动优先", prompt)
                    continue
                review = prompt.split("## 动作验收")[1]
                self.assertNotIn("只交一份", review)
                self.assertEqual("可只交 VRM" in review, bool(options.get("trial")))
                self.assertEqual("交接同版工作场景与预览" in review, not options.get("trial"))
                steps = ["独立初检", "自行派单", "集中修复", "独立验收"]
                positions = [review.index(step) for step in steps]
                self.assertEqual(positions, sorted(positions))
                for cue in ("保护动作与复验条件", "成因待查不降级", "新增退步", "P00 未解决先报不合格"):
                    self.assertIn(cue, review)
                self.assertLess(review.index("--body"), review.index("--profiles"))
                self.assertEqual(review.count(rigging.BODY_REVIEW), 1)
                self.assertEqual([s for s in rigging.BODY_REVIEW.splitlines() if s.startswith("### ")],
                                 ["### 观察", "### 调查", "### 试验", "### 复验"])
                for flag in ("--seed", "--variant", "--point", "--bones", "--direction", "--mix"):
                    self.assertIn(flag, rigging.BODY_REVIEW)
                for cue in ("全身快查", "docs/body-motion.md", "--body-diff", "--clip", "点选实际表面",
                            "关节中心", "胸腹折回", "server.body_candidate", "hold", "目标以外",
                            "docs/rig-first-pass.md", "全身关键姿态", "node server/rig_views.mjs",
                            "轮廓扫描", "docs/rig-profiles.md", "--profiles", "记录缺测",
                            "关节复查", "docs/rig-joints.md", "--joints", "内折与外侧支撑分开看",
                            "结构定位", "docs/joint-structure.md", "--structure",
                            "docs/weight-trial.md", "--weight-trial", "server.joint_candidate", "不叠加方案",
                            "关节变化", "docs/joint-diff.md", "--joint-diff", "--project", "--expected-revision",
                            "逐稿独立检查", "双向补测", "提示消失仍要复看",
                            "不照线修形", "docs/pose-references.md", "不给自然度总分",
                            "主动逐稿", "双肩腋下", "出图不等于检查通过", "P00 全程", "P0 分别保住站立、半蹲、完全下蹲", "P1 查刚下蹲", "起身反向", "P2 其余过渡",
                            "逐姿态对照历史样例", "贴合与轮廓分开检查", "髋腿复查案例",
                            "人体形态与自然运动优先", "可修正人体本身的形变错误", "当前版本能否交付",
                            "相对基线有何变化", "基线已有的缺陷", "先看完整造型", "没有独立人体网格", "软组织挤压", "不设固定体积阈值",
                            "不得为减少外裙穿插而压瘪裤腿", "深蹲起身", "仅辅助排查", "保留呈现腿形的裤腿",
                            "按实际改动", "放下与抬臂", "双肩接缝", "摊手与握拳", "掌缘",
                            "先单看候选", "两端衔接", "动态轮廓", "形变筛查", "线索不限定检查与修复范围", "贴图定位", "扫描标记仅供复核", "证据不足标为未验证", "最终全部显示", "单独记录残余穿插"):
                    self.assertIn(cue, review)
        self.assertEqual(before, self.snapshot())

    def test_full_bundle_distinguishes_active_release_from_working_pair(self):
        self.rig_inputs()
        self.ready.write_bytes(b"accepted")
        self.backup.write_bytes(b"older rig")
        self.preview.write_bytes(b"working preview")
        self.preview.with_name("avatar.vrm").write_bytes(b"release")
        before = self.snapshot()
        prompt = rigging.agent_bundle(self.store, "demo", {})["agent_instruction"]
        for path in ("exports/avatar.vrm", "exports/avatar_preview.vrm", "work/character_vrm_ready.blend",
                     "work/character_vrm_pre_expressions.blend"):
            self.assertIn(path, prompt)
        self.assertIn("inspect-rig --id demo --expected-revision 1", prompt)
        self.assertEqual(self.snapshot(), before)

    def test_inspection_save_toggle_and_input_change(self):
        self.rig_inputs()
        patch_data = {"bones": {"leftHand": {"tail": [.3, 0, .9]}}}
        rev = 1
        for change in ({}, {"corrections": patch_data}, {"enabled": False}, {"enabled": True}):
            result = rigging.inspect_rig(self.store, "demo", {"expected_revision": rev, **change}, self.inspect_runner())
            rev += int(bool(change))
            self.assertEqual(result.project["revision"], rev)
            info = result.fields["inspection"]
            self.assertFalse(info["stale"])
            self.assertEqual(set(info["feet"]), set(info["counts"]))
            self.assertEqual((self.work / "rig_right_foot.png").read_bytes(), b"raw")
            self.assertEqual(info["rig_group_coverage"]["missing"], ["cuff"])
            self.assertEqual(info["counts"], {"raw": 1, "corrected": 0} if info.get("enabled") else {"raw": 1})
            if change:
                self.assertEqual(info["enabled"], change.get("enabled", True))
                saved = json.loads((self.work / "rig_corrections.json").read_text())
                self.assertEqual(saved["bones"], patch_data["bones"])
        self.assertFalse(self.preview.exists())
        fbx = self.work / "rig_tripo_vrm.fbx"
        fbx.write_bytes(b"new rig")
        self.assertTrue(rigging.inspection_summary(self.work, fbx)["stale"])

    def test_old_inspection_without_feet_still_shows_existing_views(self):
        self.rig_inputs()
        rigging.inspect_rig(self.store, "demo", {"expected_revision": 1}, self.inspect_runner())
        report = self.work / "rig_diagnostics.json"
        data = json.loads(report.read_text())
        del data["feet"]
        report.write_text(json.dumps(data))
        for side in ("left", "right"):
            (self.work / f"rig_{side}_foot.png").unlink()
        info = rigging.inspection_summary(self.work, self.work / "rig_tripo_vrm.fbx")
        self.assertIsNone(info["feet"])
        self.assertEqual(info["counts"], {"raw": 1})
        self.assertFalse(info["stale"])

    def test_inspection_failure_preserves_saved_patch_and_report(self):
        self.rig_inputs()
        body = {"expected_revision": 1, "corrections": {"bones": {"leftHand": {"tail": [.3, 0, .9]}}}}
        for name in ("rig_diagnostics.json", "rig_corrections.json", "rig_left_hand.png"):
            (self.work / name).write_bytes(b"previous")
        before = self.snapshot()
        for failure in ("blender", "incomplete", "missing_foot"):
            with self.assertRaises(BlenderStepError):
                rigging.inspect_rig(self.store, "demo", body, self.inspect_runner(failure))
            self.assertEqual(self.snapshot(), before)
        replace = Path.replace

        def fail_manifest(src, dest):
            if dest == self.store.manifest_path("demo"):
                raise OSError("failed to publish")
            return replace(src, dest)

        with patch.object(Path, "replace", fail_manifest), self.assertRaises(BlenderStepError):
            rigging.inspect_rig(self.store, "demo", body, self.inspect_runner())
        self.assertEqual(self.snapshot(), before)
        with self.assertRaises(RevisionConflictError):
            rigging.inspect_rig(self.store, "demo", body, self.inspect_runner("race"))
        self.assertEqual((self.work / "rig_corrections.json").read_bytes(), b"previous")

    def test_rig_build_argv_and_ordered_registrations(self):
        self.rig_inputs()
        rigged = self.work / "character_rigged.blend"
        transfer = ["transfer", "--character-blend", str(self.work / "character.blend"),
                    "--rig-fbx", str(self.work / "rig_tripo_vrm.fbx"),
                    "--rig-meta-json", str(self.work / "rig_input_meta.json"), "--donor-blend", str(DONOR_VRM_BLEND),
                    "--out-blend", str(rigged), "--out-report-json", str(self.work / "rig_weight_report.json"),
                    "--qa-pose-png", str(self.work / "rig_pose_qa_4panel.png")]
        springs = ["--blend", str(rigged), "--out-blend", str(self.ready), "--out-vrm", str(self.preview),
                   "--out-springs-json", str(self.work / "springs.json"),
                   "--out-vrm-check-json", str(self.work / "vrm_preview_check.json"),
                   "--out-qa-image", str(self.work / "springbone_chains_4view.png"), "--vrm-name", "Demo (Preview)"]

        def blender(cmd, **kwargs):
            Path(cmd[cmd.index("--out-blend") + 1]).write_bytes(b"blend")
            if "--out-vrm" in cmd:
                self.preview.write_bytes(b"vrm")
            return subprocess.CompletedProcess(cmd, 0)

        with patch("server.blender_runner.subprocess.run", side_effect=blender) as run:
            result = rigging.build_vrm(self.store, "demo", {"expected_revision": 1}, self.runner)
        expected = [
            self.runner.command(BLENDER_SCRIPTS / "rig_and_weight.py") + transfer,
            self.runner.command(BLENDER_SCRIPTS / "springs_and_vrm.py") + springs,
        ]
        self.assertEqual([item.args[0] for item in run.call_args_list], expected)
        self.assertEqual(result.project["revision"], 3)
        self.assertEqual(list(result.project["assets"]), ["work_character_vrm_ready", "export_avatar_preview"])
        for slot, stage, data in (("work_character_vrm_ready", "rig_and_springbone", b"blend"),
                                  ("export_avatar_preview", "preview_vrm", b"vrm")):
            asset = result.project["assets"][slot]
            self.assertEqual(asset["source_meta"], {"stage": stage})
            self.assertEqual((self.project / asset["path"]).read_bytes(), data)
        self.assertEqual((self.work / "character.blend").read_bytes(), b"local mesh, materials and Shape Keys")

    def test_missing_rig_prerequisites_in_order(self):
        runner = Mock()
        with self.assertRaisesRegex(InvalidInput, "character.blend"):
            rigging.export_input(self.store, "demo", runner)
        for name in ("character.blend", "rig_input_meta.json", "rig_tripo_vrm.fbx"):
            with self.subTest(name=name), self.assertRaisesRegex(InvalidInput, name):
                rigging.build_vrm(self.store, "demo", {}, runner)
            (self.work / name).touch()
        with patch.object(rigging, "DONOR_VRM_BLEND", self.work / "absent.blend"):
            with self.assertRaisesRegex(InvalidInput, "CC0"):
                rigging.build_vrm(self.store, "demo", {}, runner)
        runner.run.assert_not_called()
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_failed_rig_steps_do_not_register(self):
        self.rig_inputs()
        failure = subprocess.CompletedProcess([], 7, "", "x" * 1205)
        success = subprocess.CompletedProcess([], 0, "", "")
        for route, results, expected in (
            ("export", [failure], "无发绑骨体失败"), ("build", [failure], "权重传递失败"),
            ("build", [success, failure], "SpringBone"), ("build", [success, success], "预览产物"),
        ):
            with self.subTest(expected=expected):
                runner = Mock()
                runner.run.side_effect = results
                with self.assertRaisesRegex(BlenderStepError, expected) as error:
                    if route == "export":
                        rigging.export_input(self.store, "demo", runner)
                    else:
                        rigging.build_vrm(self.store, "demo", {}, runner)
                if failure in results:
                    self.assertEqual(error.exception.detail, "x" * 1200)
                self.assertEqual(runner.run.call_count, len(results))
                self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def expression_runner(self, failure=None):
        def run(script, args):
            self.assertEqual(script, BLENDER_SCRIPTS / "expressions_vrm.py")
            self.assertEqual(args[::2], ["--blend", "--out-vrm", "--out-vrm-check-json", "--out-qa-image"])
            blend, vrm, report, grid = map(Path, args[1::2])
            self.assertEqual(blend.parent, self.work)
            self.assertNotEqual(blend, self.ready)
            self.assertEqual(blend.read_bytes(), (self.backup if self.backup.exists() else self.ready).read_bytes())
            self.assertEqual(vrm.parent.parent, self.project)
            self.assertEqual((vrm.parent, vrm.parent), (report.parent, grid.parent))
            Path(str(blend) + "1").write_bytes(b"Blender backup")
            blend.write_bytes(b"" if failure == "empty blend" else b"new expressions")
            if failure != "missing vrm":
                vrm.write_bytes(b"new preview")
            if failure != "missing report":
                report.write_text("[]" if failure == "invalid report" else '{"bound_expression_count":13}')
            if failure != "missing grid":
                grid.write_bytes(b"new grid")
            return subprocess.CompletedProcess(args, int(failure == "blender"), "stdout detail", "")
        return Mock(run=Mock(side_effect=run))

    def test_first_build_and_approved_rebuild_use_same_backup(self):
        self.ready.write_bytes(b"rigged baseline")
        for revision in (1, 3):
            result = expressions.build(self.store, "demo", {"expected_revision": revision},
                                       self.expression_runner(), self.lock)
            self.assertEqual(result.project["revision"], revision + 2)
            self.assertEqual(self.backup.read_bytes(), b"rigged baseline")
            self.assertEqual(self.ready.read_bytes(), b"new expressions")
            self.assertEqual(self.preview.read_bytes(), b"new preview")
            self.assertEqual(json.loads((self.work / "vrm_preview_check.json").read_text()),
                             {"bound_expression_count": 13, "vrm_path": str(self.preview)})
            self.assertEqual({p.name for p in self.project.rglob(".expressions-*")}, set())
            self.ready.write_bytes(b"subsequent eyelid refinements")

    def existing_expression_project(self):
        self.ready.write_bytes(b"original eyelids")
        self.preview.write_bytes(b"old preview")
        (self.work / "vrm_preview_check.json").write_text('{"bound_expression_count":13}')
        (self.work / "expressions_13_grid.png").write_bytes(b"old grid")
        self.store.register_asset("demo", "work_character_vrm_ready", self.ready, expected_revision=1)
        self.store.register_asset("demo", "export_avatar_preview", self.preview, expected_revision=2)

    def test_face_review_message_reaches_studio_without_publishing(self):
        self.existing_expression_project()
        before = self.snapshot()
        proc = subprocess.CompletedProcess([], 2, "", "warning\nACC_FACE_REVIEW: 请核对嘴部位置\n")
        runner = Mock(run=Mock(return_value=proc))
        with self.assertRaisesRegex(BlenderStepError, "请核对嘴部位置"):
            expressions.build(self.store, "demo", {"expected_revision": 3}, runner, self.lock)
        self.assertEqual(before, self.snapshot())

    def test_failed_expression_build_preserves_every_file(self):
        self.existing_expression_project()
        for failure in ("blender", "missing vrm", "missing report", "invalid report", "missing grid", "empty blend"):
            with self.subTest(failure=failure):
                before = self.snapshot()
                with self.assertRaises(BlenderStepError) as error:
                    expressions.build(self.store, "demo", {"expected_revision": 3},
                                      self.expression_runner(failure), self.lock)
                self.assertEqual(error.exception.detail, "stdout detail" if failure == "blender" else None)
                self.assertEqual(self.store.get_project("demo")["revision"], 3)
                self.assertEqual(self.snapshot(), before)

    def test_revision_race_during_publication_preserves_winning_manifest(self):
        self.existing_expression_project()
        before = self.snapshot()
        replace = Path.replace
        winner = {}

        def race(source, dest):
            output = replace(source, dest)
            if dest == self.preview and not winner:
                self.assertTrue(self.lock.locked())
                self.assertEqual(self.ready.read_bytes(), b"new expressions")
                self.assertEqual(self.preview.read_bytes(), b"new preview")
                self.store.set_default_provider("demo", "tripo_cn", expected_revision=3)
                winner[Path("project.json")] = self.store.manifest_path("demo").read_bytes()
            return output

        with patch.object(Path, "replace", race), self.assertRaises(RevisionConflictError):
            expressions.build(self.store, "demo", {"expected_revision": 3}, self.expression_runner(), self.lock)
        self.assertEqual(self.store.get_project("demo")["revision"], 4)
        self.assertEqual(self.snapshot(), {**before, **winner})

    def test_two_expression_builds_publish_one_matching_revision(self):
        self.ready.write_bytes(b"rigged baseline")
        both_built = threading.Barrier(2)

        def build(tag):
            runner = self.expression_runner()
            render = runner.run.side_effect

            def tagged_render(script, args):
                result = render(script, args)
                Path(args[1]).write_bytes(b"blend-" + tag)
                Path(args[3]).write_bytes(b"preview-" + tag)
                both_built.wait(timeout=5)
                return result

            runner.run.side_effect = tagged_render
            return expressions.build(self.store, "demo", {"expected_revision": 1}, runner, self.lock)

        with ThreadPoolExecutor(max_workers=2) as pool:
            attempts = {tag: pool.submit(build, tag) for tag in (b"A", b"B")}
        winners = [tag for tag, attempt in attempts.items() if attempt.exception() is None]
        self.assertEqual(len(winners), 1)
        winner, = winners
        for tag, attempt in attempts.items():
            if tag != winner:
                self.assertIsInstance(attempt.exception(), RevisionConflictError)
        self.assertEqual(attempts[winner].result().project, self.store.get_project("demo"))
        self.assertEqual(attempts[winner].result().project["revision"], 3)
        self.assertEqual(self.backup.read_bytes(), b"rigged baseline")
        for path in (self.ready, self.work / "work_character_vrm_ready.blend"):
            self.assertEqual(path.read_bytes(), b"blend-" + winner)
        for path in (self.preview, self.preview.with_name("export_avatar_preview.vrm")):
            self.assertEqual(path.read_bytes(), b"preview-" + winner)

    def test_failed_last_manifest_swap_restores_every_file(self):
        self.existing_expression_project()
        before = self.snapshot()
        replace = Path.replace

        def fail_last(source, dest):
            if dest == self.store.manifest_path("demo"):
                self.assertTrue(self.lock.locked())
                self.assertEqual(json.loads(source.read_text())["revision"], 5)
                self.assertEqual((self.work / "work_character_vrm_ready.blend").read_bytes(), b"new expressions")
                self.assertEqual((self.project / "exports/export_avatar_preview.vrm").read_bytes(), b"new preview")
                raise OSError("cannot publish manifest")
            return replace(source, dest)

        with patch.object(Path, "replace", fail_last), self.assertRaisesRegex(BlenderStepError, "cannot publish"):
            expressions.build(self.store, "demo", {"expected_revision": 3}, self.expression_runner(), self.lock)
        self.assertEqual(self.snapshot(), before)

    def test_draft_defaults_and_formal_validation(self):
        before = self.store.manifest_path("demo").read_bytes()
        draft = {"name": "  ", "authors": [], "references": " one ,  , two ", "version": " ",
                 "avatar_permission": "invalid", "commercial_usage": "invalid", "credit_notation": "invalid",
                 "modification": "invalid"}
        saved = save_release_meta(self.store, "demo", draft)["release_meta"]
        self.assertEqual(json.loads((self.work / "release_meta.json").read_text()), saved)
        self.assertEqual((saved["name"], saved["authors"], saved["references"], saved["version"]),
                         ("", [], ["one", "two"], "1.0.0"))
        self.assertEqual((saved["avatar_permission"], saved["commercial_usage"], saved["credit_notation"],
                          saved["modification"]), ("onlyAuthor", "personalNonProfit", "required", "prohibited"))
        padded = {**draft, "name": "Demo", "authors": "Artist", "avatar_permission": " everyone "}
        self.assertEqual(save_release_meta(self.store, "demo", padded)["release_meta"]["avatar_permission"], "everyone")
        self.assertEqual(self.store.manifest_path("demo").read_bytes(), before)
        with self.assertRaisesRegex(ValueError, "avatar_permission"):
            validate_release_meta(padded)
