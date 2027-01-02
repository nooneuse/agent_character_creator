# SPDX-License-Identifier: Apache-2.0
"""Local workflows against a temporary project, without a running Studio server."""

import base64
import json
import shlex
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.blender_runner import BLENDER_SCRIPTS, DONOR_VRM_BLEND, BlenderRunner
from server.project_store import ProjectStore, RevisionConflictError
from server.services import BlenderStepError, InvalidInput, StaleRevision
from server.services import candidates, materials_and_assembly as materials, parts, references, rigging
from server.services.jobs import ProviderJobs
from server.settings_store import SettingsStore


ROOT = Path(__file__).resolve().parents[1]


class TestBlenderRunner(unittest.TestCase):
    def test_script_paths_working_directory_and_process_result(self):
        for name in ("align_views.py", "group_parts.py", "render_preview.py", "assemble.py",
                     "reapply_materials.py", "apply_proportion.py"):
            self.assertEqual(BLENDER_SCRIPTS / name, ROOT / "blender" / name)
            self.assertTrue((BLENDER_SCRIPTS / name).is_file())
        self.assertEqual(DONOR_VRM_BLEND, ROOT / "assets/donor/donor-vrm.blend")
        self.assertTrue(DONOR_VRM_BLEND.is_file())
        with tempfile.TemporaryDirectory() as tmp:
            cwd = Path(tmp).resolve()
            executable = cwd / "test blender"
            executable.write_text("#!/bin/sh\npwd\nprintf '%s\\n' \"$@\"\necho diagnostic >&2\nexit 7\n")
            executable.chmod(0o700)
            runner = BlenderRunner(lambda: str(executable))
            script = ROOT / "blender/group_parts.py"
            result = runner.run(script, ["--model", "part A.glb"], factory_startup=True, cwd=cwd, timeout=5)
            self.assertEqual(result.returncode, 7)
            self.assertEqual(result.stderr, "diagnostic\n")
            self.assertEqual(result.stdout.splitlines(), [
                str(cwd), "--background", "--factory-startup", "--python-exit-code", "1",
                "--python", str(script), "--", "--model", "part A.glb",
            ])


class TestLocalServices(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name) / "projects")
        self.store.create_project("demo")
        self.pdir = self.store.project_dir("demo")
        self.work = self.pdir / "work"
        self.executable = "studio blender"
        self.runner = BlenderRunner(lambda: self.executable)

    def command(self, script, *args, factory=False):
        prefix = [self.executable, "--background"]
        if factory:
            prefix.append("--factory-startup")
        return [*prefix, "--python-exit-code", "1", "--python", str(ROOT / "blender" / script),
                "--", *map(str, args)]

    def mock_blender(self, side_effect=None):
        patcher = patch("server.blender_runner.subprocess.run", side_effect=side_effect,
                        return_value=subprocess.CompletedProcess([], 0, "ok", ""))
        self.addCleanup(patcher.stop)
        return patcher.start()

    def test_review_advances_revision_and_profile_is_a_draft(self):
        review = references.save_ref_review(self.store, "demo", {
            "expected_revision": 1, "slots": {"head_front": "approved"}, "defects": ["crop"],
        })
        project = self.store.get_project("demo")
        self.assertEqual((project["revision"], review["revision"]), (2, 2))
        entry = project["assets"]["work_ref_review"]
        self.assertEqual(entry["source_meta"], {"stage": "reference_review", "defect_count": 1})
        self.assertEqual(json.loads((self.pdir / entry["path"]).read_text()), review["ref_review"])
        with self.assertRaises(StaleRevision):
            references.save_ref_review(self.store, "demo", {"expected_revision": 1})
        self.assertEqual(json.loads((self.work / "ref_review.json").read_text()), review["ref_review"])

        profile = references.save_character_profile(self.store, "demo", {"summary": "  Alice  "})["character_profile"]
        self.assertEqual(profile["summary"], "Alice")
        self.assertEqual(json.loads((self.work / "character_profile.json").read_text()), profile)
        self.assertEqual(references.save_character_profile(self.store, "demo", {}), {"character_profile": {}})
        self.assertFalse((self.work / "character_profile.json").exists())
        self.assertEqual(self.store.get_project("demo"), project)

    def test_mirror_uses_disk_reference_and_cleans_temporary_output(self):
        source = self.pdir / "images/head_left.png"
        source.write_bytes(b"original")

        def mirror(cmd, **kwargs):
            out = Path(cmd[-1])
            self.assertEqual(cmd, self.command("align_views.py", "mirror", "--input", source, "--output", out))
            self.assertEqual(out.parent, self.work)
            out.write_bytes(b"mirrored")
            return subprocess.CompletedProcess(cmd, 0, "", "")

        run = self.mock_blender(mirror)
        body = {"source_slot": "head_left", "target_slot": "head_right", "expected_revision": 1}
        result = references.mirror_image(self.store, "demo", body, self.runner)
        self.assertEqual(result.fields, {"revision": 2, "slot": "head_right"})
        entry = result.project["assets"]["head_right"]
        self.assertEqual(entry["source_meta"], {"derived_from": "head_left", "operation": "horizontal_mirror"})
        self.assertEqual((self.pdir / entry["path"]).read_bytes(), b"mirrored")
        run.side_effect = None
        run.return_value = subprocess.CompletedProcess([], 2, "", "x" * 900)
        with self.assertRaises(BlenderStepError) as error:
            references.mirror_image(self.store, "demo", {**body, "expected_revision": 2}, self.runner)
        self.assertEqual(str(error.exception), "Mirror failed (exit 2)")
        self.assertEqual(error.exception.detail, "x" * 800)
        self.assertEqual(list(self.work.iterdir()), [])
        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(self.store.get_project("demo"), result.project)

    def test_candidate_numbering_selection_and_deletion(self):
        cand_dir = self.pdir / "candidates"
        (cand_dir / "candidate_head_09.glb").write_bytes(b"old")
        files = [
            {"filename": name, "content_base64": base64.b64encode(name.encode()).decode()}
            for name in ("A.glb", "B.fbx", "A_tripo_preview.png")
        ]
        result = candidates.batch_upload_candidates(self.store, "demo", {"files": files})
        self.assertEqual(result.fields, {"revision": 3, "imported": [
            {"slot": "candidate_head_10", "filename": "A.glb", "has_preview": True},
            {"slot": "candidate_head_11", "filename": "B.fbx", "has_preview": False},
        ]})
        preview = cand_dir / "candidate_head_10_preview.png"
        self.assertEqual(preview.read_bytes(), b"A_tripo_preview.png")
        picked = candidates.select_candidates(self.store, "demo", {
            "selections": {"head": "candidate_head_10"}, "expected_revision": 3,
        })
        self.assertEqual(picked.fields, {"revision": 4, "selected": {"head": "candidate_head_10"}})
        removed = candidates.delete_candidate(self.store, "demo", {"slot": "candidate_head_10", "expected_revision": 4})
        self.assertEqual(removed.fields, {"revision": 5, "selected": {}})
        self.assertFalse(preview.exists())
        self.assertEqual(sorted(p.name for p in cand_dir.iterdir()), ["candidate_head_09.glb", "candidate_head_11.fbx"])

    def test_rig_groups_survive_studio_edits_and_clear_explicitly(self):
        roles = {"left_hand": {"parts": ["body__hand"]}, "right_sleeve": {"parts": ["body__cuff"]}}
        groups = {"texture_groups": {"upper_body": {"parts": ["body__hand", "body__cuff", "body__top"]}},
                  "physics_groups": {}}
        parts.save_groups(self.store, "demo", {**groups, "expected_revision": 1, "rig_groups": roles})
        edited = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 2})
        self.assertEqual(edited["groups"]["rig_groups"], roles)
        groups["texture_groups"]["upper_body"]["parts"].remove("body__cuff")
        pruned = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 3})
        self.assertEqual(pruned["groups"]["rig_groups"], {"left_hand": roles["left_hand"]})
        cleared = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 4, "rig_groups": {}})
        self.assertNotIn("rig_groups", cleared["groups"])
        self.assertEqual(json.loads((self.pdir / "parts/groups.json").read_text()), cleared["groups"])

    def test_waist_chain_follows_body_texture_changes_only(self):
        roles = {"waist_chain": {"parts": ["chain", "drop"]}, "torso": {"parts": ["vest"]}}
        textures = {"upper_body": {"parts": ["chain", "vest"]}, "lower_body": {"parts": ["drop"]}}
        groups = {"texture_groups": textures, "physics_groups": {"fixed": {"parts": ["chain", "drop"]}}}
        saved = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 1, "rig_groups": roles})
        self.assertEqual(saved["groups"]["rig_groups"], roles)
        self.assertIn("waist_chain_meshes", rigging.agent_bundle(self.store, "demo", {})["agent_instruction"])
        textures["upper_body"]["parts"] = ["drop"]
        textures["lower_body"]["parts"] = ["chain", "vest"]
        moved = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 2})
        self.assertEqual(moved["groups"]["rig_groups"], {"waist_chain": roles["waist_chain"]})
        textures["lower_body"]["parts"].remove("chain")
        textures["accessories"] = {"parts": ["chain"]}
        pruned = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 3})
        self.assertEqual(pruned["groups"]["rig_groups"], {"waist_chain": {"parts": ["drop"]}})

    def test_studio_physics_edits_prune_only_conflicting_inherited_chains(self):
        roles = {"waist_chain": {"parts": ["chain", "ring", "drop"]}, "torso": {"parts": ["vest"]}}
        groups = {"texture_groups": {"upper_body": {"parts": ["vest", "wing", "ring"]},
                                     "lower_body": {"parts": ["chain", "drop"]}},
                  "physics_groups": {"fixed": {"parts": ["vest", "wing", "ring", "chain", "drop"]}}}
        parts.save_groups(self.store, "demo", {**groups, "expected_revision": 1, "rig_groups": roles})
        groups["physics_groups"] = {"fixed": {"parts": ["vest", "ring", "chain"]},
                                    "swing_skirt": {"parts": ["drop"]},
                                    "swing_wings": {"parts": ["wing"], "fixed_mounts": {"wing": "ring"}}}
        with self.assertRaisesRegex(InvalidInput, "waist_chain"):
            parts.save_groups(self.store, "demo", {**groups, "expected_revision": 2, "rig_groups": roles})
        saved = parts.save_groups(self.store, "demo", {**groups, "expected_revision": 2})
        self.assertEqual(saved["groups"]["rig_groups"],
                         {"waist_chain": {"parts": ["chain"]}, "torso": roles["torso"]})
        self.assertEqual(json.loads((self.pdir / "parts/groups.json").read_text()), saved["groups"])

    def test_lower_body_rejects_other_roles_and_conflicting_waist_chain_labels(self):
        lower = {"parts": ["chain"]}
        groups = {"texture_groups": {"lower_body": lower}, "physics_groups": {}, "expected_revision": 1}
        for role in ("left_hand", "right_hand", "left_sleeve", "right_sleeve", "torso"):
            with self.subTest(role=role), self.assertRaisesRegex(InvalidInput, role):
                parts.save_groups(self.store, "demo", {**groups, "rig_groups": {role: lower}})
        groups["rig_groups"] = {"waist_chain": lower}
        for bad in ({"physics_groups": {"swing_skirt": lower}},
                    {"physics_groups": {"fixed": lower, "swing_wings": {
                        "parts": ["wing"], "fixed_mounts": {"wing": "chain"}}}},
                    {"texture_groups": {"head": lower}},
                    {"texture_groups": {"upper_body": lower, "lower_body": lower}},
                    {"rig_groups": {"waist_chain": {"parts": ["chain", "chain"]}}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(InvalidInput, "waist_chain"):
                parts.save_groups(self.store, "demo", {**groups, **bad})
        self.assertFalse((self.pdir / "parts/groups.json").exists())
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_wing_mounts_require_current_wing_and_fixed_part(self):
        wings = {"parts": ["body__wing"]}
        groups = {"expected_revision": 1, "texture_groups": {},
                  "physics_groups": {"swing_wings": wings, "fixed": {"parts": ["body__ring"]}}}
        for bad in ([], {"body__missing": "body__ring"}, {"body__wing": "body__missing"},
                    {"body__wing": "body__wing"}):
            wings["fixed_mounts"] = bad
            with self.subTest(bad=bad), self.assertRaisesRegex(InvalidInput, "fixed_mounts"):
                parts.save_groups(self.store, "demo", groups)
        self.assertFalse((self.pdir / "parts/groups.json").exists())
        wings["fixed_mounts"] = {"body__wing": "body__ring"}
        saved = parts.save_groups(self.store, "demo", groups)
        self.assertEqual(saved["groups"]["physics_groups"]["swing_wings"], wings)

    def test_reject_invalid_rig_groups_before_writing(self):
        hand = {"parts": ["body__hand"]}
        for bad in ([], {"unknown": hand}, {"left_hand": {"parts": "body__hand"}},
                    {"left_hand": hand, "right_hand": hand}, {"left_hand": {"parts": ["body__shoe"]}}):
            with self.subTest(bad=bad), self.assertRaisesRegex(InvalidInput, "rig_groups"):
                parts.save_groups(self.store, "demo", {
                    "expected_revision": 1, "texture_groups": {"upper_body": hand},
                    "physics_groups": {}, "rig_groups": bad,
                })
        self.assertFalse((self.pdir / "parts/groups.json").exists())
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_groups_export_command_and_registration_order(self):
        parts_dir = self.pdir / "parts"
        head = parts_dir / "parts_head_segmented.glb"
        body = parts_dir / "parts_body_segmented.glb"
        head.touch()
        body.touch()
        output = parts_dir / "group_head.glb"
        classified = self.work / "parts_classified.blend"
        groups = {"texture_groups": {"head": {"parts": ["head__face"], "group_glb": "parts/group_head.glb"}},
                  "physics_groups": {}}
        saved = parts.save_groups(self.store, "demo", groups)
        self.assertEqual(saved["revision"], 2)
        groups_file = parts_dir / "groups.json"
        self.assertEqual(json.loads(groups_file.read_text())["texture_groups"], groups["texture_groups"])

        def export(cmd, **kwargs):
            self.assertEqual(cmd, self.command("group_parts.py", "--from-groups-json", groups_file,
                             "--out-dir", parts_dir, "--work-blend", classified, "--groups-json", groups_file,
                             "--skip-qa", "--strict-coords", "--head-glb", head, "--body-glb", body, factory=True))
            output.touch()
            classified.touch()
            return subprocess.CompletedProcess(cmd, 0, "", "")

        self.mock_blender(export)
        result = parts.export_part_groups(self.store, "demo", {"expected_revision": 2}, self.runner)
        self.assertEqual(result.fields["revision"], 5)
        self.assertEqual([row["path"] for row in result.fields["exported"]], ["parts/group_head.glb"])
        self.assertEqual(list(result.project["assets"]), ["part_group_head", "work_parts_classified_blend"])

    def test_changed_revision_during_group_export_stops_registration(self):
        (self.pdir / "parts/parts_head_segmented.glb").touch()
        groups = {"texture_groups": {"hair": {"parts": ["head__hair"]}}, "physics_groups": {}}
        parts.save_groups(self.store, "demo", groups)

        def concurrent_edit(cmd, **kwargs):
            self.store.set_groups("demo", {}, {}, expected_revision=2)
            return subprocess.CompletedProcess(cmd, 0, "", "")

        self.mock_blender(concurrent_edit)
        with self.assertRaises(RevisionConflictError):
            parts.export_part_groups(self.store, "demo", {"expected_revision": 2}, self.runner)
        project = self.store.get_project("demo")
        self.assertEqual(project["revision"], 3)
        self.assertEqual(project["assets"], {})
        self.assertEqual(project["groups"]["texture_groups"], {})

    def preview_args(self):
        return ["export-preview", "--character-blend", self.work / "character.blend",
                "--base-blend", self.work / "character_assembly_base.blend",
                "--out-body-glb", self.work / "preview_body.glb", "--out-head-glb", self.work / "preview_head.glb",
                "--out-state-json", self.work / "proportion_state.json"]

    def apply_args(self):
        return ["apply", "--base-blend", self.work / "character_assembly_base.blend",
                "--state-json", self.work / "proportion_state.json", "--out-blend", self.work / "character.blend",
                "--out-params-json", self.work / "assembly_params.json", "--scale-mul", "0.92000",
                "--head-scale-width", "1.00000", "--head-scale-depth", "1.00000", "--head-scale-height", "1.00000",
                "--body-scale-mul", "1.00000", "--body-scale-width", "1.00000", "--body-scale-depth", "1.00000",
                "--body-scale-height", "1.00000", "--offset-front-m", "0.00000", "--offset-up-m", "0.00000",
                "--offset-right-m", "0.00000", "--pitch-deg", "-2.500"]

    def test_inspection_preserves_unsaved_settings_and_prior_sheets(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        settings = {"area": "neck", "neck": {"section": True, "readings": [
                        {"hits": 1, "samples": [{"mm": None}, {"mm": -0.8}]}]},
                    "hidden": [{"index": 0, "name": "hair"}],
                    "variants": [{"label": "当前", "params": {"scale_mul": 1.1}}]}
        body = {"expected_revision": 1, "settings": settings, "png": "data:image/png;base64," + png}
        first = materials.inspection_bundle(self.store, "demo", body)
        second = materials.inspection_bundle(self.store, "demo", {**body, "settings": {"area": "face"}})
        self.assertNotEqual(first["directory"], second["directory"])
        folder = self.pdir / first["directory"]
        self.assertEqual((folder / "views.png").read_bytes(), base64.b64decode(png))
        self.assertEqual(json.loads((folder / "settings.json").read_text())["settings"], settings)
        self.assertIn(first["directory"] + "/views.png", first["agent_instruction"])
        self.assertIn("settings.neck", first["agent_instruction"])
        self.assertIn("未命中", first["agent_instruction"])
        self.assertIn("分别判断贴合与侧面曲线", first["agent_instruction"])
        self.assertIn("恢复完整造型", first["agent_instruction"])
        self.assertNotIn("后颈", second["agent_instruction"])
        self.assertNotIn("settings.neck", second["agent_instruction"])
        whole = materials.inspection_bundle(self.store, "demo", {**body, "settings": {"area": "body"}})
        for term in ("完整造型", "肘腕手", "胸背腰腹", "髋膝", "已有", "未绑骨", "docs/body-motion.md"):
            self.assertIn(term, whole["agent_instruction"])
        self.assertNotIn("settings.neck", whole["agent_instruction"])
        for sheet in (first, second, whole):
            self.assertIn(materials.ASSEMBLY_SKILL, sheet["agent_instruction"])
            self.assertIn("settings.json", sheet["agent_instruction"])
            self.assertIn("只报告观察结果", sheet["agent_instruction"])
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
        self.assertFalse((self.work / "proportion_state.json").exists())

    def test_inspection_rejects_stale_or_incomplete_capture(self):
        body = {"expected_revision": 1, "settings": {"area": "face"}, "png": "dGVzdA=="}
        for change in ({"expected_revision": None}, {"settings": {}}, {}, {"png": ""}):
            with self.assertRaises(InvalidInput):
                materials.inspection_bundle(self.store, "demo", {**body, **change})
        with self.assertRaises(StaleRevision):
            materials.inspection_bundle(self.store, "demo", {**body, "expected_revision": 0})
        self.assertFalse((self.work / "assembly_checks").exists())

    def test_assembly_preview_and_proportion_command_sequence(self):
        classified = self.work / "parts_classified.blend"
        classified.touch()
        group = self.pdir / "parts/group_hair.glb"
        group.touch()
        texture = self.pdir / "textures/texture_head_01.glb"
        texture.touch()
        params = {"scale_mul": 0.92, "pitch_deg": -2.5}
        assembly = self.command("assemble.py", "--classified-blend", classified, "--material-styles-json",
                                self.work / "material_styles.json", "--out-blend", self.work / "character.blend",
                                "--out-params-json", self.work / "assembly_params.json",
                                "--group-glb", f"head={texture}", "--group-glb", f"hair={group}")

        def build(cmd, **kwargs):
            if cmd == assembly:
                (self.work / "character.blend").write_bytes(b"assembled")
                (self.work / "assembly_params.json").write_text("{}")
                self.executable = "updated blender"
            elif "export-preview" in cmd:
                (self.work / "character_assembly_base.blend").touch()
                (self.work / "proportion_state.json").write_text(json.dumps({"params": params}))
            return subprocess.CompletedProcess(cmd, 0, "", "")

        run = self.mock_blender(build)
        result = materials.assemble_character(self.store, "demo", {"expected_revision": 1}, self.runner)
        self.assertEqual(result.fields["textured_groups"], ["head"])
        self.assertEqual(result.fields["clay_fallback_groups"], ["hair"])
        self.assertEqual(result.project["revision"], 2)
        adjusted = materials.apply_proportion(self.store, "demo", {**params, "expected_revision": 2}, self.runner)
        self.assertEqual(adjusted["revision"], 3)
        apply = self.command("apply_proportion.py", *self.apply_args())
        self.assertEqual([call.args[0] for call in run.call_args_list], [
            assembly, self.command("apply_proportion.py", *self.preview_args(), "--overwrite-base"), apply, apply,
        ])
        for call in run.call_args_list:
            self.assertEqual(call.kwargs, {"cwd": None, "timeout": None, "capture_output": True, "text": True, "check": False})

    def test_assembly_and_proportion_failures(self):
        run = self.mock_blender()
        with self.assertRaisesRegex(InvalidInput, "parts_classified.blend"):
            materials.assemble_character(self.store, "demo", {}, self.runner)
        with self.assertRaisesRegex(InvalidInput, "baseline not initialized"):
            materials.apply_proportion(self.store, "demo", {}, self.runner)
        run.assert_not_called()
        (self.work / "parts_classified.blend").touch()
        (self.pdir / "parts/group_hair.glb").touch()
        (self.work / "character_assembly_base.blend").touch()
        (self.work / "proportion_state.json").write_text("{}")
        run.return_value = subprocess.CompletedProcess([], 8, "", "a" * 1201)
        for op, message in [(materials.assemble_character, "Blender 组装失败 (exit 8)"),
                            (materials.apply_proportion, "Blender apply failed (exit 8)")]:
            with self.subTest(operation=op.__name__), self.assertRaises(BlenderStepError) as error:
                op(self.store, "demo", {}, self.runner)
            self.assertEqual(str(error.exception), message)
            self.assertEqual(error.exception.detail, "a" * 1200)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
        self.assertFalse((self.work / "character.blend").exists())

    @staticmethod
    def _fake_refresh(cmd, **kwargs):
        def write(flag, content):
            Path(cmd[cmd.index(flag) + 1]).write_bytes(content)

        if "--out-blend" in cmd:
            write("--out-blend", b"styled " + Path(cmd[cmd.index("--blend") + 1]).read_bytes())
        if "--out-vrm" in cmd:
            write("--out-vrm", b"new preview")
            write("--out-vrm-check-json", b'{"vrm_path": "temporary"}')
        if "export-preview" in cmd:
            write("--out-head-glb", b"head")
            write("--out-body-glb", b"body")
            if not Path(cmd[cmd.index("--out-state-json") + 1]).exists():
                write("--out-state-json", b'{"pivot_world":[0,0,1],"pivot_three":[0,1,0]}')
        return subprocess.CompletedProcess(cmd, 0, "", "")

    def test_material_refresh_late_failure_keeps_source_previews_and_registry(self):
        for filename in ("character.blend", "character_assembly_base.blend", "character_vrm_ready.blend",
                         "material_styles.json", "preview_body.glb", "preview_head.glb", "vrm_preview_check.json"):
            (self.work / filename).write_bytes(b"original")
        (self.pdir / "exports/avatar_preview.vrm").write_bytes(b"old preview")
        body = {"expected_revision": 1, "target": "both", "material_styles": {"preset": "custom"}}

        def contents():
            return {f: f.read_bytes() for f in self.pdir.rglob("*") if f.is_file()}

        before = contents()
        for failure in ("export-preview", "--out-vrm", "missing", "manifest"):
            with self.subTest(failure=failure):
                def worker(cmd, **kwargs):
                    result = self._fake_refresh(cmd)
                    if failure in cmd:
                        result.returncode = 1
                    if failure == "missing" and "--out-vrm" in cmd:
                        Path(cmd[cmd.index("--out-vrm") + 1]).unlink()
                    return result

                replace = Path.replace

                def publish(source, dest):
                    if failure == "manifest" and dest == self.store.manifest_path("demo"):
                        raise OSError("manifest write failed")
                    return replace(source, dest)

                with patch("server.blender_runner.subprocess.run", side_effect=worker), \
                        patch.object(Path, "replace", publish), self.assertRaises(BlenderStepError):
                    materials.reapply_materials(self.store, "demo", body, self.runner)
                self.assertEqual(contents(), before)

    def test_material_refresh_rejects_bad_pivot_before_any_write(self):
        state = self.work / "proportion_state.json"
        for filename in ("character.blend", "character_assembly_base.blend", "character_vrm_ready.blend",
                         "material_styles.json", "preview_body.glb", "preview_head.glb"):
            (self.work / filename).write_bytes(b"original")
        run = self.mock_blender(self._fake_refresh)
        body = {"expected_revision": 1, "target": "both", "material_styles": {"preset": "custom"}}

        def contents():
            return {f: f.read_bytes() for f in self.pdir.rglob("*") if f.is_file()}

        valid = {"pivot_world": [0, 0, 1.34], "pivot_three": [0, 1.34, 0]}
        for bad in (dict(valid, pivot_three=[0, 1.4, 0]), dict(valid, pivot_world=[0, 0]),
                    dict(valid, pivot_three=[False, 1.34, 0]), dict(valid, pivot_world=[0, 0, float("inf")]),
                    {}, None, "broken"):
            with self.subTest(bad=bad):
                state.write_text(bad if isinstance(bad, str) else json.dumps(bad))
                before = contents()
                with self.assertRaisesRegex(InvalidInput, "比例"):
                    materials.reapply_materials(self.store, "demo", body, self.runner)
                run.assert_not_called()
                self.assertEqual(contents(), before)

        state.write_text(json.dumps(valid))
        result = materials.reapply_materials(self.store, "demo", dict(body, target="character"), self.runner)
        self.assertEqual(result.fields["proportion_state"], valid)
        self.assertEqual(result.project["revision"], 2)

    def test_material_draft_and_reapply_on_existing_blends(self):
        saved = materials.save_material_styles(self.store, "demo", {"preset": "custom"})
        style_file = self.work / "material_styles.json"
        self.assertEqual(saved["material_styles"], json.loads(style_file.read_text()))
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
        character = self.work / "character.blend"
        base = self.work / "character_assembly_base.blend"
        ready = self.work / "character_vrm_ready.blend"
        for blend in (character, base, ready):
            blend.write_bytes(blend.name.encode())
        groups = self.pdir / "parts/groups.json"
        groups.write_text("{}")
        vrm = self.pdir / "exports/avatar_preview.vrm"

        run = self.mock_blender(self._fake_refresh)
        result = materials.reapply_materials(self.store, "demo", {"expected_revision": 1}, self.runner)
        self.assertEqual(result.fields["updated_targets"], ["character", "vrm"])
        self.assertEqual(result.project["revision"], 4)
        self.assertEqual(list(result.project["assets"]), ["work_character_blend", "work_character_vrm_ready", "export_avatar_preview"])
        commands = [call.args[0] for call in run.call_args_list]
        self.assertEqual(len(commands), 4)
        scratch = Path(commands[0][commands[0].index("--out-blend") + 1]).parent
        self.assertNotEqual(scratch, self.work)
        self.assertFalse(scratch.exists())
        flags = ["--material-styles-json", style_file, "--groups-json", groups, "--textures-dir", self.pdir / "textures"]
        preview = [scratch / v.name if isinstance(v, Path) else v for v in self.preview_args()]
        self.assertEqual(commands, [
            self.command("reapply_materials.py", "--blend", character, "--out-blend", scratch / character.name, *flags),
            self.command("reapply_materials.py", "--blend", base, "--out-blend", scratch / base.name, *flags),
            self.command("apply_proportion.py", *preview, "--preserve-proportion"),
            self.command("reapply_materials.py", "--blend", ready, "--out-blend", scratch / ready.name, *flags,
                         "--out-vrm", scratch.parent / vrm.name, "--out-vrm-check-json", scratch / "vrm_preview_check.json"),
        ])
        self.assertEqual(vrm.read_bytes(), b"new preview")
        self.assertEqual(json.loads((self.work / "vrm_preview_check.json").read_text())["vrm_path"], str(vrm))
        self.assertEqual((self.work / "preview_head.glb").read_bytes(), b"head")
        for slot, path in zip(result.project["assets"], (character, ready, vrm)):
            self.assertEqual((self.pdir / result.project["assets"][slot]["path"]).read_bytes(), path.read_bytes())

    def test_group_brief_uses_available_parts_without_requesting_a_new_split(self):
        before = self.store.get_project("demo")
        for roles in (("body",), ("head",), ("head", "body")):
            with self.subTest(roles=roles):
                for role in roles:
                    glb = self.pdir / f"parts/parts_{role}_segmented.glb"
                    glb.touch()
                prompt = parts.parts_group_bundle(self.store, "demo", {}, self.executable)["agent_instruction"]
                self.assertEqual("立体睫毛" in prompt, "head" in roles)
                self.assertEqual("宽袖" in prompt, "body" in roles)
                self.assertEqual(prompt.count("references/editable-parts.md"), 1)
                self.assertIn("同组内", prompt)
                self.assertIn("沿用现有拆件", prompt)
                self.assertNotIn("asset-register", prompt)
                for role in roles:
                    (self.pdir / f"parts/parts_{role}_segmented.glb").unlink()
        self.assertEqual(self.store.get_project("demo"), before)

    def test_agent_bundle_paths_view_order_and_texture_guides(self):
        slots = ["concept_three_view", "head_front", "head_left", "head_back", "head_right",
                 "body_front", "body_left", "body_back", "body_right"]
        for slot in reversed(slots):
            (self.pdir / f"images/{slot}.png").touch()
        instructions = references.profile_extract_bundle(self.store, "demo", {})["agent_instruction"]
        self.assertEqual([line for line in instructions.splitlines() if line.startswith("- `")],
                         [f"- `{s}`: `projects/demo/images/{s}.png`" for s in slots])
        for role in ("head", "body"):
            (self.pdir / f"parts/parts_{role}_segmented.glb").touch()
        bundle = parts.parts_group_bundle(self.store, "demo", {}, self.executable)["agent_instruction"]
        self.assertIn("新增纹理组", bundle)
        self.assertIn("材质组或物理组", bundle)
        commands = [shlex.split(line) for line in bundle.splitlines() if " -- inspect-parts " in line]
        self.assertEqual(len(commands), 2)
        for args, role in zip(commands, ("head", "body")):
            self.assertEqual(args[0], self.executable)
            self.assertEqual(args[args.index("--model") + 1], f"projects/demo/parts/parts_{role}_segmented.glb")
            for flag, suffix in (("--color-output", "colorid_4view.png"), ("--textured-output", "textured_4view.png"),
                                 ("--inventory-json", "inventory.json")):
                self.assertEqual(args[args.index(flag) + 1], f"projects/demo/work/qa_parts/parts_{role}_{suffix}")
        group = self.pdir / "parts/group_hair.glb"
        group.touch()
        run = self.mock_blender()
        materials.generate_texture_guides(self.store, "demo", {}, self.runner)
        guides = self.pdir / "textures/guides"
        self.assertEqual(run.call_args.args[0], self.command("render_preview.py", "guides", "--model", group,
                         "--out-front", guides / "guide_hair_front.png", "--out-back", guides / "guide_hair_back.png",
                         "--front-axis", "+X", "--size", "1024", factory=True))
        settings = SettingsStore(self.pdir.parent / "config.json")
        bundle = materials.texture_agent_bundle(self.store, "demo", {"uv_provider": "tripo_web_cn"}, settings)
        self.assertEqual(bundle["pending_uv_groups"], ["hair"])
        self.assertIn("`projects/demo/parts/group_hair.glb` → `uv_hair_01`", bundle["agent_instruction"])
        self.assertIn(materials.ASSEMBLY_SKILL, bundle["agent_instruction"])
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_handoff_omits_empty_notes_and_quotes_multiline_text(self):
        project = {"selected": {"body": "candidate_body_01"}, "assets": {}}
        self.assertEqual(candidates.format_handoff(project, stage=3), "")
        meta = {"repair": "   ", "texture_handoff": ["invalid"], "rig_handoff": None}
        project["assets"]["candidate_body_01"] = {"source_meta": meta}
        self.assertEqual(candidates.format_handoff(project, stage=3), "")
        meta["texture_handoff"] = "印花\n## 备注\n" + "纹" * 600
        note = candidates.format_handoff(project, stage=4)
        self.assertIn("印花 ## 备注", note)
        self.assertNotIn("\n## 备注", note)
        self.assertIn("source_meta.texture_handoff", note)
        self.assertLess(len(note), 700)

    def test_selected_candidate_notes_follow_role_and_task_scope(self):
        model = self.work / "model.fbx"
        model.write_bytes(b"candidate")
        notes = {
            "candidate_head_01": {"texture_handoff": "保留眼下印记"},
            "candidate_body_01": {"rig_handoff": "旧版挂点"},
            "candidate_body_02": {
                "source_slot": "candidate_body_01", "repair": "移除实体图案",
                "texture_handoff": "重绘腰部印花", "rig_handoff": "尾根随髋部",
                "url": "private-link", "verification": "internal-log",
            },
        }
        for revision, (slot, meta) in enumerate(notes.items(), 1):
            self.store.register_asset("demo", slot, model, meta, expected_revision=revision)
        before = self.store.select_candidates("demo", {"head": "candidate_head_01", "body": "candidate_body_02"},
                                              expected_revision=4)
        (self.pdir / "parts/parts_body_segmented.glb").touch()
        (self.pdir / "parts/group_lower_body.glb").touch()
        settings = SettingsStore(self.pdir.parent / "config.json")
        segment = parts.segment_parts(ProviderJobs(self.store), "demo", {
            "role": "body", "provider": "tripo_web_global", "expected_revision": 5,
        })["agent_instruction"]
        group = parts.parts_group_bundle(self.store, "demo", {}, self.executable)["agent_instruction"]
        texture = materials.texture_agent_bundle(self.store, "demo", {}, settings)["agent_instruction"]
        rig = rigging.agent_bundle(self.store, "demo", {})["agent_instruction"]
        inspect = rigging.agent_bundle(self.store, "demo", {"inspection_only": True})["agent_instruction"]
        for prompt in (segment, group, texture, rig):
            self.assertIn("candidate_body_02", prompt)
            for private in ("旧版挂点", "private-link", "internal-log"):
                self.assertNotIn(private, prompt)
        for prompt in (segment, group):
            self.assertIn("宽袖", prompt)
            self.assertNotIn("立体睫毛", prompt)
            for note in ("移除实体图案", "重绘腰部印花", "尾根随髋部"):
                self.assertIn(note, prompt)
            self.assertNotIn("保留眼下印记", prompt)
        self.assertIn("重绘腰部印花", texture)
        self.assertIn("/api/projects/demo/textures/inspect", texture)
        self.assertIn("inspect-texture --id demo --group", texture)
        self.assertIn("保留眼下印记", texture)
        self.assertNotIn("尾根随髋部", texture)
        self.assertIn("尾根随髋部", rig)
        self.assertNotIn("重绘腰部印花", rig)
        for prompt in (texture, rig):
            self.assertIn("费用条件、接口与参数在同一消息下方", prompt)
        self.assertNotIn("费用条件", inspect)
        self.assertNotIn("尾根随髋部", inspect)
        self.assertEqual(self.store.get_project("demo"), before)
        self.store.select_candidates("demo", {"body": "candidate_body_01"}, expected_revision=5)
        replacement = rigging.agent_bundle(self.store, "demo", {})["agent_instruction"]
        self.assertIn("旧版挂点", replacement)
        self.assertNotIn("尾根随髋部", replacement)
        (self.pdir / "candidates/candidate_body_01.fbx").write_bytes(b"changed")
        stale = parts.segment_parts(ProviderJobs(self.store), "demo", {
            "role": "body", "provider": "tripo_web_cn", "expected_revision": 6,
        })["agent_instruction"]
        self.assertNotIn("旧版挂点", stale)
        self.assertIn("暂不引用", stale)
        self.assertNotIn("〈报价〉", stale)

    def test_texture_bundle_distinguishes_partial_views_and_reuses_imported_uv(self):
        (self.pdir / "parts/group_hair.glb").touch()
        for path in ("guides/guide_hair_front.png", "refs/ref_hair_back.jpg"):
            image = self.pdir / "textures" / path
            image.parent.mkdir(exist_ok=True)
            image.touch()
        uv = self.pdir / "textures/uv_hair_01.glb"
        uv.write_bytes(b"imported")
        project = self.store.register_asset("demo", "uv_hair_01", uv, expected_revision=1)
        settings = SettingsStore(self.pdir.parent / "config.json")
        for route in ("tripo_cn", "tripo_web_global"):
            bundle = materials.texture_agent_bundle(
                self.store, "demo", {"uv_provider": route, "notes": "保留白色挑染"}, settings,
            )
            self.assertEqual(bundle["pending_uv_groups"], [])
            prompt = bundle["agent_instruction"]
            for item in ("引导图 正 · 参考图 背", "textures/uv_hair_01.glb", "保留白色挑染",
                         "confirmed=false", "confirmed=true", "provider_task_id", "impact_token",
                         "clay_fallback_groups", "assembly_params.warnings", "require_uv=true"):
                self.assertIn(item, prompt)
            for item in ("stage=uv", "上传 UV 结果", "group_head.glb", "--overwrite-base"):
                self.assertNotIn(item, prompt)
        self.assertEqual(self.store.get_project("demo")["revision"], project["revision"])

    def test_uv_plan_separates_missing_uv_from_texture_only_and_reusable_groups(self):
        settings = SettingsStore(self.pdir.parent / "config.json")
        for group in ("head", "hair", "upper_body"):
            (self.pdir / f"parts/group_{group}.glb").touch()
        (self.pdir / "textures/texture_hair_01.glb").touch()
        (self.pdir / "textures/uv_upper_body_01.glb").touch()
        self.store.set_groups("demo", {
            "head": {"polygons": 80001}, "hair": {"polygons": 80000},
        }, {}, expected_revision=1)
        before = self.store.get_project("demo")
        for route in ("tripo_web_cn", "tripo_web_global", "tripo_cn", "tripo_global"):
            with self.subTest(route=route):
                bundle = materials.texture_agent_bundle(self.store, "demo", {"uv_provider": route}, settings)
                self.assertEqual(bundle["pending_uv_groups"], ["head"])
                self.assertEqual(bundle["uv_review_groups"], ["hair"])
                prompt = bundle["agent_instruction"]
                self.assertIn("uv_head_01", prompt)
                self.assertNotIn("uv_hair_01", prompt)
                self.assertIn("uv_upper_body_01.glb", prompt)
                self.assertIn("80,001", prompt)
                rows = [line for line in prompt.splitlines() if "polys=" in line]
                self.assertIn("超过", next(line for line in rows if "`head`" in line))
                self.assertNotIn("超过", next(line for line in rows if "`hair`" in line))
                self.assertIn("当前通道", prompt)
        self.assertEqual(self.store.get_project("demo"), before)

    def test_texture_only_bundle_does_not_instruct_uv_submission(self):
        settings = SettingsStore(self.pdir.parent / "config.json")
        (self.pdir / "parts/group_hair.glb").touch()
        texture = self.pdir / "textures/texture_hair_01.glb"
        texture.write_bytes(b"imported")
        self.store.register_asset("demo", "texture_hair_01", texture, expected_revision=1)
        for route in ("tripo_web_cn", "tripo_global"):
            bundle = materials.texture_agent_bundle(self.store, "demo", {"uv_provider": route}, settings)
            self.assertEqual(bundle["pending_uv_groups"], [])
            self.assertEqual(bundle["uv_review_groups"], ["hair"])
            prompt = bundle["agent_instruction"]
            self.assertIn("无需重绘", prompt)
            self.assertEqual(bundle["uv_review_groups"], ["hair"])
            self.assertIn("先找回匹配的 UV", prompt)
            self.assertNotIn("待确认是否重绘", prompt)
            for text in ("各组已有 UV", "待 UV", "上传 UV 结果", "stage=uv", "uv_hair_01"):
                self.assertNotIn(text, prompt)

    def test_proportion_bundle_does_not_present_defaults_as_a_saved_state(self):
        prompt = materials.proportion_agent_bundle(self.store, "demo", {})["agent_instruction"]
        self.assertIn("暂停写入", prompt)
        self.assertNotIn("scale_mul", prompt)
        self.assertFalse((self.work / "proportion_state.json").exists())

    def test_proportion_and_neck_bundles_keep_saved_values_and_work_on_copies(self):
        saved = materials.extract_proportion_params({"offset_up_m": 0.015, "pitch_deg": -3, "head_scale_width": 0.95})
        files = {
            "character.blend": b"custom edits", "character_assembly_base.blend": b"baseline",
            "proportion_state.json": json.dumps({"params": saved, "pivot_world": [0, 0, 1.21]}).encode(),
        }
        for name, content in files.items():
            (self.work / name).write_bytes(content)
        prop = materials.proportion_agent_bundle(self.store, "demo", {})["agent_instruction"]
        encoded = next(line.split("`")[1] for line in prop.splitlines() if "已保存参数" in line)
        self.assertEqual(json.loads(encoded), saved)
        self.assertEqual(len(saved), 12)
        self.assertIn("两侧后颈曲线", prop)
        neck = materials.neck_fix_agent_bundle(self.store, "demo", {})["agent_instruction"]
        self.assertIn("[0, 0, 1.21]", neck)
        self.assertIn("自主试修", neck)
        self.assertIn("分别判断贴合与侧面曲线", neck)
        self.assertIn("即使测线全部命中", neck)
        self.assertIn("首轮先画出目标侧影", neck)
        self.assertIn("左右侧同机位前后对照", neck)
        self.assertIn("docs/assembly-inspection.md", neck)
        self.assertIn("只要求检查时", neck)
        self.assertIn("static_comparison.url", neck)
        self.assertNotIn("未确认修法", neck)
        for prompt in (prop, neck):
            self.assertIn(materials.ASSEMBLY_SKILL, prompt)
            self.assertIn("局部视觉检查", prompt)
            self.assertNotIn("--overwrite-base", prompt)
        self.assertEqual({name: (self.work / name).read_bytes() for name in files}, files)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
