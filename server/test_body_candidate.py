# SPDX-License-Identifier: Apache-2.0
"""Offline trial contracts. Synthetic VRM roles and surfaces only."""
import copy
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server import body_candidate as cli
from server.services import InvalidInput
from server.services.body_candidate import curves_reproduced, prepare_trial, review_trial, verify_scene_parts
from server.services.weight_candidate import verify_parts
from server.test_joint_candidate import skin


def elbow():
    m = skin()
    m.groups["skeleton"]["humanoid"] = dict(leftUpperArm="bone_2", leftLowerArm="leftHand")
    source = dict(mode="lift", frame=33, region="leftElbow", sha="a")
    edits = [dict(vertex=i, bindM=pos, before=dict(leftUpperArm=.25, leftLowerArm=.75),
                  after=dict(leftUpperArm=.23, leftLowerArm=.77)) for i, pos in [(0, [0, 0, 0]), (2, [1, 1, 0])]]
    part = dict(part=dict(name="cloth", node=5, primitive=0, meshIndex=0), edits=edits)
    check = dict(**source, job="lift", target=True, physics=False, before=dict(level=2, value=.70, points=[dict(part="5:0")]),
                 after=dict(level=0, value=.95))
    for stage in ("before", "after"):
        check[stage]["shape"] = dict(inside=.95, outside=.92, inset=1.1, tipMm=2,
                                     branches=[dict(dentMm=.3, window=[23, 100], peak=60) for _ in range(4)])
    variant = dict(id="0", size=2, maxStep=.02, checks=[check], reasons=[])
    data = dict(source=source, restored=True, status="candidate", kind="width", variants=[variant],
                request=dict(variant="0"), choice=dict(id="0", index=0, parts=[part], maxStep=.02, size=2))
    return m, data


def prepare(m, d):
    return prepare_trial(m, d, "a", "lift:leftElbow:33", "0")


def comparison():
    row = dict(id="lift", concerns=[dict(kind="width", region="leftElbow", frame=33, state="replay",
                                         levels=[2, 0], values=[.7, .95], stops=[])],
               stats=[dict(urgent=1), dict(urgent=0)], view=[])
    probe = dict(sha="a", banks={"a.bin": "x"}, jobs=[dict(id="lift", mode="lift", physics=False)])
    pair = dict(**{**probe, "sha": ["a", "b"]}, pairing=dict(missing=[], changed=2),
                reports=[row], excluded=[], missing=[])
    result = dict(candidate=dict(vrm="b"), rows=2)
    data = elbow()[1]
    set_shapes(row, data)
    return probe, pair, result, data


def set_shapes(row, data):
    check = data["variants"][0]["checks"][0]
    row["shapes"] = [[dict(region=data["source"]["region"], frame=33, stops=[],
                           shape=copy.deepcopy(check[stage]["shape"]))] for stage in ("before", "after")]


class BodyCandidateTests(unittest.TestCase):
    def test_replay_checks_each_directed_branch_and_its_rest_reference(self):
        curve = dict(spanMm=25, bowMm=2, hollowMm=.2, crestMm=.4, jumpDeg=14, entryDeg=52, exitDeg=32,
                     turnDeg=22, reversals=1, concentration=.56)
        panel = [dict(curve, reference=curve)]
        self.assertTrue(curves_reproduced(panel, panel, True))
        self.assertFalse(curves_reproduced(panel, [dict(curve, reference=dict(curve, bowMm=0))], True))
        for change in (dict(missing="lost"), dict(entryDeg=42), dict(bowMm=-2), dict(jumpDeg=25),
                       dict(hollowMm=float("nan")), dict(spanMm=30)):
            args = comparison()
            row = args[1]["reports"][0]
            check = args[3]["variants"][0]["checks"][0]
            check["priority"] = "P0"
            for stage in ("before", "after"):
                check[stage]["shape"]["curves"] = [curve.copy() for _ in range(4)]
            set_shapes(row, args[3])
            self.assertTrue(review_trial(*args)["curveReplay"][0]["reproduced"])
            row["shapes"][1][0]["shape"]["curves"][2].update(change)
            result = review_trial(*args)
            self.assertEqual(result["status"], "hold")
            self.assertFalse(result["curveReplay"][0]["reproduced"])
            self.assertTrue(result["curveReplay"][0]["before"])
            self.assertFalse(result["curveReplay"][0]["after"])

    def test_shape_loss_blocks_even_with_unchanged_width(self):
        for change in (dict(missing=True), dict(region="rightElbow"), dict(frame=34),
                       dict(stops=["内折过深"]), dict(shape={})):
            args = comparison()
            args[1]["reports"][0]["shapes"][1][0].update(change)
            self.assertEqual(review_trial(*args)["status"], "hold")
        args = comparison()
        args[1]["reports"][0]["shapes"][1][0]["shape"]["branches"][1]["dentMm"] += 2
        self.assertEqual(review_trial(*args)["status"], "hold")

    def test_recheck_each_neighbour_and_protected_shot(self):
        args = comparison()
        probe, pair, _, data = args
        row = pair["reports"][0]
        checks = data["variants"][0]["checks"]
        for frame in (32, 34):
            checks.append(dict(checks[0], job="lift", target=False, frame=frame, shapeRequired=True))
            for rows in row["shapes"]:
                rows.append(dict(copy.deepcopy(rows[0]), frame=frame))
        self.assertEqual(review_trial(*args)["status"], "reviewRequired")
        row["shapes"][1][1]["shape"]["branches"][0]["dentMm"] += 1
        row["shapes"][0].pop()
        review = review_trial(*args)
        self.assertEqual(review["status"], "hold")
        self.assertEqual(review["followUp"][0]["frames"], [32, 34])
        probe["jobs"].append(dict(id="clip-1", mode="lift", physics=True, clip=dict(frame=33)))
        pair["reports"].append(dict(id="clip-1", concerns=[], stats=[{}, dict(urgent=0)],
                                    view=[dict(region="leftElbow", status="changed", deltaMm=2)]))
        checks.append(dict(checks[0], job="clip-1", physics=True, target=False, pinned=True))
        def missing_clip():
            return any(r["job"] == "clip-1" and r["kind"] == "shape"
                       for r in review_trial(*args)["followUp"])
        self.assertTrue(missing_clip())
        set_shapes(pair["reports"][-1], data)
        self.assertFalse(missing_clip())
        checks[-1]["physics"] = False
        self.assertTrue(missing_clip())

    def test_review_only_guards_survive_export_without_rejecting_the_body_trial(self):
        args = comparison()
        chosen = args[3]["variants"][0]
        gap = dict(job="lift", frame=33, reviewOnly=True, after=dict(region="abdomen", kind="gap", secondary=True))
        changed = dict(job="lift", frame=34, reviewOnly=True, after=dict(region="abdomen", kind="order"))
        chosen.update(risks=[gap], guardChanges=[changed])
        prepare(elbow()[0], args[3])
        result = review_trial(*args)
        self.assertEqual(result["status"], "hold")
        self.assertEqual(result["guardReview"], [dict(gap, baseline="original"),
                                                 dict(changed, baseline="structural")])

    def test_every_guard_is_indexed_without_upgrading_a_trial_hint_or_merging_baselines(self):
        args = comparison()
        chosen = args[3]["variants"][0]
        first = dict(job="lift", frame=31, mode="lift", physics=False, reviewOnly=False,
                     before=dict(level=0), after=dict(region="abdomen", kind="order", level=1))
        other = dict(first, frame=32)
        parent = dict(first, before=dict(level=1))
        chosen.update(risks=[first, other], guardChanges=[parent])
        result = review_trial(*args)
        self.assertEqual(result["status"], "reviewRequired")
        self.assertEqual(result["risks"], [])
        self.assertEqual(result["guardReview"], [
            dict(first, baseline="original"), dict(other, baseline="original"), dict(parent, baseline="structural")])
        self.assertEqual(result["followUp"], [dict(reason="试算保护项", region="abdomen", kind="order",
                                                  job="lift", frames=[31, 32], guardIndices=[0, 1, 2])])
        # Same frame on another shot or another metric is not the same location.
        args[1]["reports"][0]["concerns"].extend([
            dict(region="abdomen", frame=31, kind="order", state="risk"),
            dict(region="abdomen", frame=32, kind="squeeze", state="risk")])
        chosen["risks"].append(dict(first, job="clip-1", physics=True))
        result = review_trial(*args)
        rows = result["followUp"]
        self.assertEqual(len(result["risks"]), 2)
        self.assertEqual([(r["job"], r["kind"], r["frames"], r.get("guardIndices")) for r in rows], [
            ("lift", "order", [31], [0, 3]), ("lift", "squeeze", [32], None),
            ("lift", "order", [32], [1]), ("clip-1", "order", [31], [2])])

    def test_trial_warning_survives_small_export_drift_and_is_not_duplicated(self):
        args = comparison()
        v = args[3]["variants"][0]
        v["shapeRisks"] = [dict(job="lift", frame=33, state="unknown", flags=["原凹陷测窗缺失"])]
        result = review_trial(*args)
        self.assertEqual(result["status"], "hold")
        self.assertEqual(result["followUp"][0]["reason"], "未能确认")
        args[1]["reports"][0]["concerns"].append(dict(
            kind="shape", region="leftElbow", frame=33, state="unknown"))
        result = review_trial(*args)
        self.assertEqual(len(result["risks"]), 1)
        self.assertEqual(result["followUp"][0]["reason"], "未能确认")

    def test_reloaded_dent_needs_same_position_and_window(self):
        for change in (dict(peak=78), dict(window=[23, 55])):
            args = comparison()
            for entry in (args[3]["variants"][0]["checks"][0]["before"], args[1]["reports"][0]["shapes"][0][0]):
                entry.update(restMm=50)
                entry["shape"]["branches"][0]["dentMm"] = 2
            args[1]["reports"][0]["shapes"][0][0]["shape"]["branches"][0].update(change)
            self.assertEqual(review_trial(*args)["status"], "hold")

    def test_each_requested_camera_needs_its_own_measurement(self):
        args = comparison()
        for index in (1, 2):
            name = f"clip-{index}"
            args[0]["jobs"].append(dict(id=name, clip=dict(frame=240, region="leftElbow")))
            args[1]["reports"].append(dict(id=name, concerns=[], stats=[{}, dict(urgent=0)],
                                            view=[dict(region="leftElbow", status="changed", deltaMm=2)]))
        self.assertEqual(review_trial(*args)["status"], "reviewRequired")
        shot = args[0]["jobs"][-1]["clip"]
        shot["xy"] = [.52, .52]
        self.assertEqual(review_trial(*args)["status"], "hold")
        del shot["xy"]
        for views in ([], [dict(region="leftForearm", status="changed", deltaMm=2)]):
            args[1]["reports"][-1]["view"] = views
            review = review_trial(*args)
            self.assertEqual(review["status"], "hold")
            self.assertTrue(any(t["job"] == "clip-2" and t["frames"] == [240] for t in review["followUp"]))

    def test_chest_camera_requires_a_surface_witness(self):
        probe, pair, report, data = comparison()
        data["source"]["region"] = "chest"
        data["variants"][0]["checks"][0]["region"] = "chest"
        data["kind"] = "order"
        for key in ("before", "after"):
            data["variants"][0]["checks"][0][key]["shape"] = dict(drift=.27)
        set_shapes(pair["reports"][0], data)
        pair["reports"][0]["concerns"][0].update(region="chest", kind="order")
        probe["jobs"].append(dict(id="clip-1", clip=dict(frame=33, region="torso", focus="chest")))
        view = dict(region="chest")
        pair["reports"].append(dict(id="clip-1", concerns=[], stats=[{}, dict(urgent=0)], view=[view]))
        self.assertEqual(review_trial(probe, pair, report, data)["status"], "hold")
        probe["jobs"][-1]["clip"]["xy"] = [.5, .5]
        view["pick"] = dict(status="changed")
        self.assertEqual(review_trial(probe, pair, report, data)["status"], "reviewRequired")

    def test_protected_side_regression_holds_even_when_total_width_is_stable(self):
        args = comparison()
        args[1]["reports"][0]["concerns"].append(dict(
            region="leftElbow", kind="width", frame=190, state="risk",
            levels=[0, 0], values=[1, 1], stops=["内外侧承托失衡"]))
        review = review_trial(*args)
        self.assertEqual(review["status"], "hold")
        self.assertEqual(review["followUp"][0]["frames"], [190])

    def test_translate_actual_bones_and_original_indices(self):
        m, data = elbow()
        request, changes = prepare(m, data)
        self.assertEqual(request["allowed"], ["bone_2", "leftHand"])
        self.assertEqual(list(changes["cloth"]), [0, 1])
        self.assertEqual(changes["cloth"][1], {"bone_2": .23, "leftHand": .77})
        verify_parts(skin(), skin(), skin(.02), changes)
        for broken in (skin(.01), skin(.02, outside=.1), skin(.02, move=.02)):
            with self.assertRaises(InvalidInput):
                verify_parts(skin(), skin(), broken, changes)
        groups = [dict(key="skin", changes=[dict(name=k, state="changed", fields=["weights"])
                                            for k in ("cuff", "sleeve")])]
        verify_scene_parts(groups, ["sleeve", "cuff"])
        with self.assertRaises(InvalidInput):
            verify_scene_parts(groups, ["sleeve"])

    def test_requested_counterexample_keeps_warnings_and_only_checks_actual_replay(self):
        args = comparison()
        data = args[3]
        v = data["variants"][0]
        v["reasons"] = ["同一位置仍有折痕"]
        t = v["checks"][0]
        t["before"]["level"], t["after"]["level"] = 0, 1
        row = args[1]["reports"][0]["concerns"][0]
        row.update(levels=[0, 1], state="risk")
        prepare(elbow()[0], data)
        result = review_trial(*args)
        self.assertEqual(result["status"], "hold")
        self.assertEqual(result["trialWarnings"], v["reasons"])
        self.assertFalse(any("未复现" in r for r in result["reasons"]))

    def test_reordering_and_reversing_visual_signals_never_changes_the_requested_command(self):
        m, data = elbow()
        expected = prepare(m, data)
        other = copy.deepcopy(data["variants"][0])
        other.update(id="6:2", reasons=[])
        data["variants"].insert(0, other)
        data["choice"]["index"] = 1
        for i in (1, 0):
            data["variants"][i]["reasons"] = ["内折幅度仍需复看"]
            data["variants"][i]["checks"][0]["after"].update(level=2, value=.2)
            self.assertEqual(prepare(m, data), expected)
            data["variants"].reverse()
            data["choice"]["index"] = 1-i
        with self.assertRaises(InvalidInput):
            prepare_trial(m, data, "a", "lift:leftElbow:33", None)
        other["id"] = "0"
        with self.assertRaises(InvalidInput):
            prepare(m, data)

    def test_unrequested_field_cannot_cross_the_render_boundary(self):
        def render(vrm, folder, *args):
            folder.mkdir()
            data = elbow()[1]
            data["source"]["sha"] = cli._sha256_file(vrm)
            (folder/"trial.json").write_text(json.dumps(data))
            trial = dict(status="candidate", source=data["source"], file="trial.json", selected="0",
                         request=data["request"], sha256=cli._sha256_file(folder/"trial.json"))
            return dict(projectRevision=None, sha=data["source"]["sha"], trial=trial)

        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "BlenderRunner") as runner, \
                mock.patch.object(cli, "render", render), mock.patch.object(cli, "evidence"):
            root = Path(d)
            a, b = root/"a.blend", root/"b.vrm"
            a.touch()
            b.touch()
            for i, request in enumerate([{}, {"seed": 0}, {"variant": "1"}]):
                with self.assertRaises(InvalidInput):
                    cli.run(a, b, root/str(i), "lift:leftElbow:33", **request)
            runner.assert_not_called()

    def test_refuse_out_of_scope_rows_and_missing_proofs(self):
        m, d = elbow()
        for path, value in [
            (["kind"], "order"), (["source", "sha"], "b"), (["source", "frame"], 34), (["restored"], False),
            (["choice", "size"], 1), (["choice", "maxStep"], .7), (["variants", 0, "blocked"], "no anchors"),
            (["request", "variant"], "1"), (["choice", "id"], "1"), (["variants", 0, "id"], "1"),
            (["variants", 0, "checks", 0, "after", "value"], float("nan")),
            (["choice", "parts", 0, "part", "node"], 3),
            (["choice", "parts", 0, "edits", 0, "before"], {"leftUpperArm": .2, "leftLowerArm": .8}),
            (["choice", "parts", 0, "edits", 0, "after"], {"leftUpperArm": .23, "rightLowerArm": .77}),
            (["choice", "parts", 0, "edits", 0, "after"], {"leftUpperArm": .23, "leftLowerArm": float("nan")}),
            (["choice", "parts", 0, "edits", 1, "bindM"], [1, 2, 3]),
            (["choice", "parts", 0, "edits", 1], d["choice"]["parts"][0]["edits"][0]),
        ]:
            with self.subTest(path=path):
                trial = copy.deepcopy(d)
                item = trial
                for key in path[:-1]:
                    item = item[key]
                item[path[-1]] = value
                with self.assertRaises(InvalidInput):
                    prepare(m, trial)

    def test_trunk_may_keep_but_never_edit_or_discard_trace_leg_weights(self):
        for residue, new, accept in [(.00025, .00025, True), (.00025, .00024, False),
                                     (.00025, 0, False), (.005, .005, False)]:
            with self.subTest(residue=residue, new=new):
                m, data = elbow()
                m.groups["skeleton"]["humanoid"] = dict(hips="a", spine="b", chest="c", upperChest="d", rightUpperLeg="e")
                data["source"]["region"] = "chest"
                data["variants"][0]["checks"][0]["region"] = "chest"
                data["kind"] = "order"
                m.weights["cloth"] = [[("a", .42-residue), ("b", .58), ("e", residue)]]*2
                for row in data["choice"]["parts"][0]["edits"]:
                    row["before"] = dict(hips=.42-residue, spine=.58, rightUpperLeg=residue)
                    row["after"] = dict(hips=.42-new, spine=.56, chest=.02)
                    if new:
                        row["after"]["rightUpperLeg"] = new
                if accept:
                    command, _ = prepare_trial(m, data, "a", "lift:chest:33", "0")
                    self.assertEqual(command["allowed"], ["a", "b", "c", "d"])
                else:
                    with self.assertRaises(InvalidInput):
                        prepare_trial(m, data, "a", "lift:chest:33", "0")

    def test_incomplete_proof_or_weak_result_cannot_be_promoted(self):
        args = comparison()
        self.assertEqual(review_trial(*args)["status"], "reviewRequired")
        for change in ("unknown", "risk", "persists", "negligible", "boundary", "occluded", "urgent", "missing"):
            with self.subTest(change=change):
                args = comparison()
                row = args[1]["reports"][0]
                if change == "missing":
                    args[1]["missing"].append("neck")
                elif change == "urgent":
                    row["stats"][1]["urgent"] += 1
                elif change in ("unknown", "risk", "persists"):
                    row["concerns"].append(dict(kind="width", region="leftElbow", frame=50, state=change))
                else:
                    row["view"].append(dict(region="leftElbow", status=change, deltaMm=.05))
                self.assertEqual(review_trial(*args)["status"], "hold")
        args = comparison()
        args[1]["reports"][0]["contact"] = [dict(region="leftElbow", more=True)]
        self.assertEqual(review_trial(*args)["status"], "hold")
        for status in ("mixed", "foreground", "unknown", "negligible", "changed"):
            args = comparison()
            args[1]["reports"][0]["view"].append(dict(region="leftElbow", status="changed", deltaMm=2,
                                                       pick=dict(status=status)))
            self.assertEqual(review_trial(*args)["status"], "reviewRequired" if status == "changed" else "hold")
        for field, value in [("banks", {}), ("jobs", []), ("sha", ["a", "c"]), ("excluded", ["missing"])]:
            args = comparison()
            args[1][field] = value
            with self.assertRaises(InvalidInput):
                review_trial(*args)

    def test_an_isolated_anchor_in_the_transition_blocks_an_otherwise_improved_target(self):
        args = comparison()
        args[1]["reports"][0]["contact"] = [
            dict(frame=33, region="leftElbow", stretch=dict(count=1, worst=dict(edge=[5, 8])))]
        review = review_trial(*args)
        self.assertEqual(review["status"], "hold")
        self.assertEqual(review["contact"], [])
        self.assertEqual(review["stretch"][0]["worst"]["edge"], [5, 8])
        self.assertIn("局部尖折", review["reasons"][0])

    def test_follow_up_separates_unverified_from_changed_and_rechecks_protected_shots(self):
        args = comparison()
        row = args[1]["reports"][0]
        row["concerns"].extend([
            dict(region="leftShoulder", kind="posture", frame=10, state="unknown"),
            dict(region="rightHip", kind="stretch", frame=12, state="risk"),
            dict(region="leftElbow", kind="width", frame=31, state="replay", stops=["too small"]),
            dict(region="leftElbow", kind="width", frame=32, state="replay", stops=["too small"]),
        ])
        review = review_trial(*args)
        self.assertEqual(review["status"], "hold")
        queue = review["followUp"]
        self.assertEqual([r["reason"] for r in queue], ["原结构提示待查", "可能退步", "未能确认"])
        self.assertEqual(queue[0]["frames"], [31, 32])
        self.assertEqual(queue[0]["job"], "lift")
        self.assertEqual([c["frame"] for c in review["persistent"]], [31, 32])

    def test_an_existing_critical_pose_alert_is_not_cleared_by_an_unrelated_improvement(self):
        args = comparison()
        args[1]["reports"][0]["concerns"].append(dict(kind="posture", region="rightHip", frame=19,
                                                       state="persists", before="urgent", after="urgent"))
        result = review_trial(*args)
        self.assertEqual(result["status"], "hold")
        self.assertEqual(result["risks"], [])
        self.assertTrue(any("优先复查" in r for r in result["reasons"]))

    def test_exported_readings_must_match_the_trial_not_just_leave_the_queue(self):
        for key, value in [("values", []), ("values", [.75, .95]), ("values", [.7, .91]),
                           ("levels", [1, 0]), ("stops", ["support"])]:
            args = comparison()
            args[1]["reports"][0]["concerns"][0][key] = value
            self.assertEqual(review_trial(*args)["status"], "hold")

    def test_never_overwrite_or_use_existing_trial_artifacts(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "render") as render:
            path = Path(d)
            a, b = path/"a.blend", path/"a.vrm"
            a.touch()
            b.touch()
            with self.assertRaises(FileExistsError):
                cli.run(a, b, path, "lift:chest:1")
            with self.assertRaises(InvalidInput):
                cli.run(a, b, path/"new", "lift:chest:1", project="unspecified")
            render.assert_not_called()
            self.assertEqual(list(a.read_bytes()), [])
            self.assertFalse((path/"new").exists())
