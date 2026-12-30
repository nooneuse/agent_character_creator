# SPDX-License-Identifier: Apache-2.0
"""Synthetic checks for a single signed change and two overlapping sites."""
import copy
import json
import os
import unittest
from pathlib import Path
from unittest import mock

from server import joint_candidate as cli
from server.services import InvalidInput
from server.services.pose_candidate import checked_vertices, next_checks, requested_trial, targets, verify_guards
from server.services.weight_candidate import prepare
from server.test_joint_candidate import sample, skin

NAMES = ["crouch:left:hip:7", "crouch:left:hip:12"]


def replay(cases, names, paired, limit, wide=False):
    return requested_trial(cases, names, paired, limit, dict(mix=[.5, -.25], wide=wide))


def case():
    c = sample()
    t = c.pop("weightTrial")
    t["source"].update(frame=7, side="left", zone="hip")
    t["plan"]["direction"] = dict(sign=1, transfers=[
        {"from": "hips", "to": "leftUpperLeg", "vertices": 1},
        {"from": "leftUpperLeg", "to": "hips", "vertices": 1}])
    t["mix"] = [.5, -.25]
    t["patch"]["mix"] = t["mix"][:]
    for j, step in enumerate([.01, -.005]):
        t["patch"]["edits"][j]["fraction"] = step
        t["plan"]["proposal"]["edits"][j]["fraction"] = step
    s = c["structure"]
    s["points"][0]["experiment"]["transfers"][0]["maxSymmetricFraction"] = .25
    for r in s["vertices"].values():
        r["weights"] = [dict(role="hips", value=.25), dict(role="leftUpperLeg", value=.75)]
    c["scaleMm"] = 300
    t["controls"] = [dict(sign=sign, frames=[dict(frame=f, views=[
        dict(shot=dict(angle=a, frame=f), metrics=dict(fold=4-sign, drop=None)) for a in (90, 135)])
        for f in [7, 12]]) for sign in [0, -1, 1, 0]]
    readings = [dict(index=0, sign=sign, wide=False, changes=[], warnings=[], mix=[sign*x for x in t["mix"]]) for sign in [-1, 1]]
    c["poseMatrix"] = dict(request=dict(mix=t["mix"][:], wide=False), trials=[t], readings=readings,
                           status="candidate", source=s["source"], protect=[12])
    return c


def two_sites():
    a = case()
    b = copy.deepcopy(a)
    b["frame"] = 12
    b["structure"]["source"]["frame"] = 12
    m, n = a["poseMatrix"], b.pop("poseMatrix")
    t, u = m["trials"][0], n["trials"][0]
    for c in (a, b):
        vertices = c["structure"]["vertices"]
        for k, x in enumerate([0, .008, .016, .024, .012]):
            vertices[str(k)] = dict(copy.deepcopy(vertices["0"]), vertex=k, bindM=[x, 0, 0])
        e = c["structure"]["points"][0]["experiment"]
        e.update(seeds=[0, 1] if c is a else [2, 3], context=[4], boundary=[5])
    u["mix"].reverse()
    u["patch"]["mix"].reverse()
    for reading in n["readings"]:
        reading["mix"].reverse()
    shared = .02*(1-4/22)**2*(.5-.25)/2
    for trial in (t, u):
        trial["patch"]["roles"] = ["hips", "leftUpperLeg"]
        trial["site"].update(bones=trial["patch"]["roles"][:], partnerPoint=0)
        trial["plan"]["direction"] = dict(sign=1, transfers=[
            {"from": "leftUpperLeg", "to": "hips", "vertices": 3},
            {"from": "hips", "to": "leftUpperLeg", "vertices": 2}])
        trial["patch"].update(paired=True, edits=[dict(id=k, vertex=k, fraction=f)
                              for k, f in enumerate([.01, .01, -.005, -.005, shared])])
        trial["plan"]["proposal"]["edits"] = [dict(vertex=r["vertex"], fraction=r["fraction"],
            bindM=a["structure"]["vertices"][str(r["id"])]["bindM"], before=dict(hips=.25, leftUpperLeg=.75))
            for r in trial["patch"]["edits"]]
    m.update(partner=b["structure"]["source"], paired=[dict(index=0, trial=u, readings=n["readings"])])
    return a, b


class CoordinateTests(unittest.TestCase):
    def test_one_signed_edit_matches_every_original_weight(self):
        c = replay([dict(frame=12), case()], NAMES, False, .02)
        command, actual = prepare(c, skin(), 1)
        self.assertTrue(command["coordinate"])
        self.assertEqual([r["fraction"] for r in command["edits"]], [.01, -.005])
        self.assertEqual([r[command["from"]] for r in actual.values()], [.24, .255])
        forward = c["weightTrial"]["plan"]["direction"]["transfers"][0]
        forward["vertices"] = 2
        with self.assertRaisesRegex(InvalidInput, "方向摘要"):
            prepare(c, skin(), 1)
        forward["vertices"] = 1
        # Altering the proposed edit AND the patch cannot bypass the fields.
        t = c["weightTrial"]
        t["patch"]["edits"][0]["fraction"] = t["plan"]["proposal"]["edits"][0]["fraction"] = .012
        with self.assertRaises(InvalidInput):
            prepare(c, skin(), 1)
        del c["poseMatrix"]
        with self.assertRaises(InvalidInput):
            prepare(c, skin(), 1)

    def test_wide_falloff_cannot_add_a_vertex_filtered_by_the_first_pass(self):
        c = case()
        s = c["structure"]
        s["points"][0]["experiment"]["context"] = [2]
        s["points"][0]["experiment"]["boundary"] = [3]
        s["vertices"]["2"] = dict(s["vertices"]["0"], vertex=2, bindM=[-.02199, 0, 0])
        t = c["poseMatrix"]["trials"][0]
        t["wide"] = t["patch"]["wide"] = True
        c["poseMatrix"]["request"]["wide"] = True
        for reading in c["poseMatrix"]["readings"]:
            reading["wide"] = True
        replay([c, dict(frame=12)], NAMES, False, .02, wide=True)
        checked_vertices(c)
        s["vertices"]["2"]["bindM"][0] = -.018
        with self.assertRaises(InvalidInput):
            checked_vertices(c)

    def test_local_role_order_may_differ_but_the_joint_direction_must_match_request(self):
        a, b = two_sites()
        e = a["structure"]["points"][0]["experiment"]
        e["transfers"][0]["roles"] = ["hips", "leftUpperLeg"]
        c = replay([a, b], NAMES, True, .02)
        self.assertEqual(set(checked_vertices(c)), set("01234"))
        model = skin()
        part = c["weightTrial"]["plan"]["proposal"]["part"]["name"]
        model.weights[part] = [model.weights[part][0]] * 5
        indices = {int(k): (int(k), v["bindM"]) for k, v in c["structure"]["vertices"].items()}
        with mock.patch("server.services.weight_candidate._row_ids", return_value=indices):
            command, changed = prepare(c, model, 1)
        self.assertEqual(command["from"], model.groups["skeleton"]["humanoid"]["leftUpperLeg"])
        self.assertEqual(changed[0][command["from"]], .74)
        self.assertEqual(changed[2][command["from"]], .755)
        c["weightTrial"]["patch"]["roles"].reverse()
        with self.assertRaises(InvalidInput):
            checked_vertices(c)
        c["weightTrial"]["patch"]["roles"].reverse()
        e["transfers"][0]["roles"] = ["hips", "spine"]
        with self.assertRaises(InvalidInput):
            checked_vertices(c)

    def test_union_with_shared_vertex_is_not_additive(self):
        c = replay(two_sites(), NAMES, True, .02)
        self.assertEqual(set(checked_vertices(c)), set("01234"))
        t = c["weightTrial"]
        t["patch"]["edits"][-1]["fraction"] *= 2
        with self.assertRaises(InvalidInput):
            checked_vertices(c)
        for name in ("sign", "edit", "proposal", "baseline", "pair", "single"):
            a, b = two_sites()
            peer = a["poseMatrix"]["paired"][0]
            u = peer["trial"]
            if name == "sign":
                peer["readings"][1]["sign"] = -1
            if name == "edit":
                u["patch"]["edits"][0]["fraction"] *= -1
            if name == "proposal":
                u["plan"]["proposal"]["edits"].clear()
            if name == "baseline":
                u["controls"][-1]["frames"].pop()
            if name == "pair":
                u["patch"]["roles"].reverse()
            if name == "single":
                del u["patch"]["paired"]
            with self.assertRaises(InvalidInput, msg=name):
                replay([a, b], NAMES, True, .02)

    def test_request_is_bound_to_guards_and_the_trial_limit(self):
        for name in ("mix", "protected", "sign", "wide", "missing"):
            c = case()
            m = c["poseMatrix"]
            if name == "mix":
                m["request"]["mix"].reverse()
            if name == "protected":
                m["protect"] = []
            if name == "sign":
                m["readings"][0]["mix"].reverse()
            if name == "wide":
                m["trials"][0]["wide"] = True
            if name == "missing":
                m["trials"][0]["controls"][1]["frames"].pop()
            with self.assertRaises(InvalidInput, msg=name):
                replay([c, dict(frame=12)], NAMES, False, .02)
        with self.assertRaises(InvalidInput):
            replay([case(), dict(frame=12)], NAMES, False, .01)
        with self.assertRaises(InvalidInput):
            requested_trial([case(), dict(frame=12)], NAMES, False, .02, None)
        c = case()
        c["poseMatrix"].update(status="blocked", request=None, blocked=["split"])
        result = replay([c, dict(frame=12)], NAMES, False, .02)
        self.assertEqual(result["weightTrial"]["plan"]["reasons"], ["split"])

    def test_risks_do_not_override_an_explicit_safe_experiment(self):
        a, b = two_sites()
        m = a["poseMatrix"]
        m["readings"][1].update(warnings=["weak", "support"], decreaseMm=-.4)
        m["paired"][0]["readings"][1]["warnings"].append("neighbours")
        result = replay([a, b], NAMES, True, .02)
        self.assertIs(result["weightTrial"], m["trials"][0])
        self.assertEqual(result["poseMatrix"]["readings"][1]["warnings"], ["weak", "support"])

    def test_check_guard_readings_even_if_no_cue_was_active(self):
        trial = case()["poseMatrix"]["trials"][0]
        rows = {f: dict(frame=f, samePose=True, limitReason=None, manual=True,
                        views=[dict(shot=dict(angle=a, frame=f), readingsMm=[dict(fold=x, drop=None) for x in [4, 3]])
                               for a in [90, 135]]) for f in [7, 12]}
        self.assertFalse(verify_guards(trial, rows)["unconfirmed"])
        rows[12]["views"][1]["readingsMm"][1]["drop"] = .01
        self.assertEqual(verify_guards(trial, rows)["unconfirmed"][0]["metric"], "drop")
        rows[12]["views"][1]["shot"]["angle"] = 120
        self.assertEqual(verify_guards(trial, rows)["unconfirmed"][0]["reason"], "framing")
        with self.assertRaises(InvalidInput):
            verify_guards(trial, {7: rows[7]})

    def test_matching_numbers_do_not_clear_unconfirmed_active_support(self):
        trial = case()["poseMatrix"]["trials"][0]
        rows = {f: dict(frame=f, samePose=True, limitReason=None, manual=True,
                        views=[dict(shot=dict(angle=a, frame=f), readingsMm=[dict(fold=x, drop=None) for x in [4, 3]],
                                    metrics=[dict(metric="fold", active=[True, True], reasons=[])])
                               for a in [90, 135]]) for f in [7, 12]}
        rows[12]["views"][1]["metrics"][0]["reasons"] = ["location", "visibility"]
        rows[7]["views"][0]["metrics"][0].update(active=[False, False], reasons=["visibility"])
        self.assertEqual(verify_guards(trial, rows, [7, 12])["unconfirmed"], [
            dict(frame=12, angle=135, metric="fold", reason="support", reasons=["location", "visibility"])])

    def test_replay_suggests_hard_guards_only_on_the_same_joint(self):
        rows = [dict(mode=m, side=side, zone="hip", frame=f) for m, side, f in [
            ("crouch", "left", 7), ("crouch", "left", 20), ("pickup", "left", 20),
            ("crouch", "right", 20), ("crouch", "left", 20), ("crouch", "left", 12)]]
        self.assertEqual(next_checks(NAMES, ["pickup:left:hip:20", "crouch:left:hip:20"], rows),
                         dict(protect=["crouch:left:hip:20"], watch=["crouch:right:hip:20"]))

    def test_invalid_companions_stop_before_render(self):
        self.assertEqual(targets(NAMES[0], NAMES[1], []), NAMES)
        bad = [NAMES[0], "--pose-pair", "crouch:left:hip:00", "crouch:left:hip:300",
               "crouch:left:knee:2", "crouch:right:hip:2", "raise:left:hip:0", "crouch:left:hip:-1"]
        with mock.patch.object(cli, "render") as renderer:
            for item in bad:
                with self.assertRaises(InvalidInput):
                    cli.run(None, None, None, NAMES[0], coordinate=True, protect=[item])
            with self.assertRaises(InvalidInput):
                cli.run(None, None, None, NAMES[0], partner=NAMES[1])
            renderer.assert_not_called()

    @unittest.skipUnless(os.environ.get("ACC_POSE_CANDIDATE"), "需要本机多姿态回导目录")
    def test_history_same_input_independent_copy_and_held_pair(self):
        base = Path(os.environ["ACC_POSE_CANDIDATE"])
        for dual in (False, True):
            folder = base / ("proof-dual" if dual else "proof-combined")
            record = json.loads((folder / "report.json").read_bytes())
            probe = folder / "probe"
            manifest = json.loads((probe / "manifest.json").read_bytes())
            self.assertEqual(record["probe"], cli._sha256_file(probe / "manifest.json"))
            data, = cli.reports(probe, manifest)
            # These archived files predate explicit requests. Inspect only,
            # never forward a legacy selection to the export path.
            c, = [q for q in data["cases"] if q["frame"] == 181]
            m = c["poseMatrix"]
            self.assertEqual(m["source"]["sha"], record["source"]["vrm"])
            if not dual:
                source = record["source"]
                self.assertIsNotNone(m["selected"])
                c["weightTrial"] = m["trials"][m["selected"]]
                self.assertEqual(record["status"], "hold")
                self.assertEqual(record["vertices"], 9)
                self.assertEqual(record["review"]["target"]["mm"], [8.992, 8.339])
                # This historical export predates the support check. Re-run
                # today's verifier on the actual comparison, not its summary.
                comparison = folder / "comparison"
                summary = json.loads((comparison / "manifest.json").read_bytes())
                guards = cli.review(c, cli.reports(comparison, summary))["guards"]
                self.assertIn(dict(frame=236, angle=110, metric="hollow", reason="support",
                                   reasons=["location"]), guards["unconfirmed"])
                self.assertTrue({181, 236, 248} <= set(record["review"]["guards"]["frames"]))
                self.assertEqual(9, len(c["weightTrial"]["patch"]["edits"]))
                checked_vertices(c)
                self.assertEqual(record["candidate"]["vrm"],
                                 cli._sha256_file(folder / "candidate/exports/avatar_preview.vrm"))
            else:
                self.assertEqual(record["source"], source)
                self.assertIsNone(m["selected"])
                self.assertFalse((folder / "candidate").exists())
                self.assertIn("baseline", m["diagnosis"]["steps"])
                self.assertTrue(any(q["peer"] and any(k["before"] for k in q["support"])
                                    for q in m["diagnosis"]["rows"]))
                col = m["columns"].index([.25, .5])
                for frame, metric, want in [(181, "drop", 8.339), (236, "fold", 7.556)]:
                    row, = [q for q in m["rows"] if q["frame"] == frame and q["metric"] == metric and q["angle"] == 135]
                    self.assertEqual(row["values"][col], want)
