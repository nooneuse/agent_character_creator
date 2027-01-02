# SPDX-License-Identifier: Apache-2.0
"""Run local regression suites and check that named capabilities actually ran."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import re
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]

# Keep a small set of observable behaviours pinned across refactors. Discovery
# still runs new tests and unrelated suites even if a pinned test disappeared.
CAPABILITIES = {
    "1 参考图": [
        "test_notebook.NotebookTests.test_defaults_archive_restore_and_project_isolation",
        "test_web_server.TestWebServerRelease.test_ref_prompts_gemini_and_agent_workflow",
    ],
    "2 候选与授权": [
        "test_web_server.TestWebServerRelease.test_stage2_candidate_generate_web_agent_and_api_sync",
        "test_stage_approvals.AllowanceTests.test_two_calls_competing_for_last_task",
        "browser packages ignore hidden API fields and never carry billing confirmation",
    ],
    "3 拆件与分组": [
        "test_web_server.TestWebServerRelease.test_character_profile_view_prefs_and_part_nudges",
        "test_web_server.TestWebServerRelease.test_stage3_segment_upload_and_export_groups",
    ],
    "4 贴图与组装": [
        "test_stage_approvals.AllowanceTests.test_web_rejection_then_authorized_api_only_for_same_group",
        "test_stage_approvals.AllowanceTests.test_no_implicit_switch_or_unverified_budget",
        "test_texture_batches.TextureBatches.test_changed_geometry_never_falls_back_to_parent",
        "test_web_server.TestWebServerRelease.test_material_groups_and_non_destructive_reapply",
        "identical open-rim readings can hide a step in the nape below the rim",
    ],
    "5 运动与物理": [
        "test_poses.PoseLibraryTest.test_motion_and_baseline_drift",
        "test_vrm_release_services.TestVrmReleaseServices.test_body_review_in_build_and_trial_but_not_skeleton_only",
        "test_rework.ReworkTests.test_body_review_follows_rig_rework_only",
        "six motion targets include fingertips and one continuous chest to waist view",
        "chest guidance stays local and the optional small mask consumes the same slot",
        "rig references pin the delivered preview and stay outside blind impressions",
        "test_rework.ReworkTests.test_legacy_rig_workspaces_migrate_without_reopening_old_review",
        "test_rework.ReworkTests.test_rig_limit_change_keeps_p00_and_uses_current_workspace",
        "superseded rig reviews cannot start, submit or self-check in a current workspace",
        "a recorded image survives interruption before its receipt without another generation",
        "workspace reservations read the current cap and the repair baseline, including zero",
        "horizontal tests translate the root without moving a leg",
    ],
    "6 表情与视线": [
        "all 13 presets are sampled independently, including both winks",
        "closures keep the mood, with an open control matching each camera and gaze",
        "test_vrm_release_services.TestVrmReleaseServices.test_failed_expression_build_preserves_every_file",
        "measures matched columns through blink and smile and skips darker parallel creases",
        "surprise exposes both iris rims at half and full weight with downward gaze",
        "neutral stays first and each vowel includes the auto-talk peak",
        "expression defaults are checked before a player resets the right eye",
        "test_expression_art.ArtTest.test_first_build_and_rebuild_require_current_art",
        "expression art stays outside blind review and changed targets or evidence invalidate the review",
        "test_expression_art.ImageTest.test_measured_height_local_tail_and_uncertain_alignment",
        "test_baseline.BaselineTests.test_missing_pillow_explains_dev_setup",
        "neutral capture tolerates a missing manager but a requested preset must exist",
        "maker structure findings survive resubmission and require an evidenced disposition",
        "pending expression review retains open findings without attributing old defects to a new export",
        "explicit original frames stay bound for different and unverified expressions",
        "locked expression camera warns on rig changes without recentering",
        "landmark drift requires both original frames and a same-version manual check",
        "expression differences stay distinct from structural findings and missing evidence",
        "reviewer art findings keep preset and role through recheck",
        "expression fixes must change the affected preview",
        "expression rechecks track the last submitted open preview, not the first or interrupted one",
        "multi-model expression findings require an explicit reviewed role and never target references",
        "test_rework.ReworkTests.test_expression_gate_uses_active_nonzero_morph_targets",
        "test_morph_reduction.Poses.test_player_binary_overrides_and_shared_morph_peaks",
        "test_expression_reduction.WorkspaceTests.test_refresh_trial_review_without_reducing_or_unlocking",
        "test_expression_reduction.WorkspaceTests.test_changed_pair_cannot_refresh_trial_review",
        "production expression review pins both the scene and the preview",
        "readonly expression gaps can identify a model or the group",
        "test_rework.ReworkTests.test_rig_only_preview_cannot_bypass_first_expression_art",
        "test_rework.ReworkTests.test_expression_review_stays_scoped_to_the_workspace",
        "test_expression_art.ArtTest.test_legacy_review_and_workspace_switch_to_art",
        "auto blink sends identical input across emotions and preserves winks",
    ],
    "7 发布与恢复": [
        "test_release_geometry.ReleaseGeometry.test_failures_leave_previous_release_intact_then_retry",
        "test_part_assembly.AssemblyTests.test_only_reviewed_pair_can_be_accepted",
    ],
    "跨阶段版本与验收": [
        "test_rework.ReworkTests.test_stale_preview_unchanged_revision_and_upstream_edit",
        "test_rework_diff.ModelDiffTests.test_scene_visibility_and_default_morph_weight",
        "a pending form cannot survive a change of deliverable",
    ],
}


def check_capabilities(passed):
    missing = 0
    for label, cases in CAPABILITIES.items():
        absent = [name for name in cases if name not in passed]
        print(f"{label}  {len(cases) - len(absent)}/{len(cases)}")
        for name in absent:
            print("  未通过或未执行  " + name)
        missing += len(absent)
    return not missing


def python_tests(passed):
    class Result(unittest.TextTestResult):
        def addSuccess(self, test):
            passed.add(test.id())
            super().addSuccess(test)

    suite = unittest.defaultTestLoader.discover("server", pattern="test_*.py")
    result = unittest.TextTestRunner(resultclass=Result).run(suite)
    for case, reason in result.skipped:
        print("Python 跳过", case.id(), reason)
    return result.wasSuccessful()


def node_tests(passed):
    files = sorted(Path("server").glob("test_*.mjs"))
    if not files:
        print("找不到 Node 测试")
        return False
    run = subprocess.run(["node", "--test", "--test-reporter=tap", *files],
                         stdout=subprocess.PIPE, text=True, encoding="utf-8")
    if run.returncode:
        print(run.stdout)
    for line in run.stdout.splitlines():
        match = re.fullmatch(r"ok [0-9]+ - (.+)", line)
        if match and not re.search(r" # (SKIP|TODO)\b", line, re.I):
            passed.add(match[1])
        elif re.match(r"^# (tests|pass|fail|cancelled|skipped|todo) ", line) or " # SKIP" in line:
            print("Node", line)
    return run.returncode == 0


def blender_tests(binary):
    # GPL scripts run in separate processes. Each scene gets a clean startup.
    files = sorted(Path("blender/tests").glob("test_*.py"))
    required = {"test_eye_sclera.py", "test_vrm_gaze.py", "test_face_topology.py", "test_group_parts.py",
                "test_regional_weights.py", "test_springbone_links.py", "test_texture_parts.py"}
    missing = required.difference(script.name for script in files)
    if missing:
        print("缺少 Blender 基线文件", sorted(missing))
    ok = not missing
    for script in files:
        if script.stem == "test_hair_budget":
            command = [sys.executable, "-m", "unittest", "blender.tests.test_hair_budget"]
        else:
            command = [binary, "--background", "--factory-startup", "--python-exit-code", "1", "--python", script]
        run = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             encoding="utf-8", errors="replace")
        count = re.search(r"^Ran ([1-9]\d*) tests? in ", run.stdout, re.M)
        success = not run.returncode and count and re.search(r"^OK(?: \(.*\))?$", run.stdout, re.M)
        print(script.name, f"{count[1]} 项  {success[0]}" if success else run.stdout, flush=True)
        ok = ok and bool(success)
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--blender", metavar="PATH", help="另外逐文件运行 Blender 测试")
    args = parser.parse_args()
    try:
        from PIL import Image, ImageDraw
    except ImportError:
        print("能力基线需要 Pillow。请在开发环境运行 python3 -m pip install -r requirements-dev.txt，详见 docs/capability-baseline.md。", file=sys.stderr)
        return 1
    os.chdir(ROOT)
    passed = set()
    py = python_tests(passed)
    js = node_tests(passed)
    checks = check_capabilities(passed)
    if not args.blender:
        print("Blender 未运行。可用 --blender PATH 加测。")
    blend = blender_tests(args.blender) if args.blender else True
    return 0 if py and js and checks and blend else 1


if __name__ == "__main__":
    sys.exit(main())
