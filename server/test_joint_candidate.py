# SPDX-License-Identifier: Apache-2.0
"""Synthetic triplets. Optional local checks consume existing trial outputs only."""
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from server import joint_candidate as cli
from server.services import InvalidInput
from server.services.weight_candidate import model, prepare, verify_models, verify_scene, reproduction, review
from server.test_rework_diff import model as glb


def skin(delta=0, outside=0, move=0):
    def edit(doc, blob):
        doc["extensions"]["VRMC_vrm"]["specVersion"] = "1.0"
        # Two actual bone names differ from the VRM role keys. Primitive
        # uses 0,2,3 only. Vertex 1 must not offset the weight lookup.
        a = doc["meshes"][0]["primitives"][0]["attributes"]
        del a["JOINTS_1"], a["WEIGHTS_1"]
        def replace(kind, fmt, data, component):
            start = len(blob)
            for x in data:
                blob.extend(struct.pack(fmt, *x))
            acc = doc["accessors"][a[kind]]
            acc.update(componentType=component, normalized=False)
            doc["bufferViews"][acc["bufferView"]].update(byteOffset=start, byteLength=len(blob)-start,
                                                        byteStride=struct.calcsize(fmt))
        replace("JOINTS_0", "<4B", [(0, 2, 0, 0)]*4, 5121)
        replace("WEIGHTS_0", "<4f", [(.25-x, .75+x, 0, 0) for x in [delta, 0, delta, outside]], 5126)
        struct.pack_into("<f", blob, 0, move)
        doc["buffers"][0]["byteLength"] = len(blob)
    return model(glb(edit))


def sample():
    roles = ["leftUpperLeg", "hips"]
    edits = [dict(vertex=i, bindM=pos, before=dict(hips=.25, leftUpperLeg=.75), fraction=.02)
             for i, pos in [(0, [0, 0, 0]), (2, [1, 1, 0])]]
    part = dict(node=5, meshIndex=0, primitive=0, name="cloth")
    proposal = dict(edits=edits, part=part)
    source = dict(physics=False, mode="crouch", shots=[dict(frame=7, angle=135)])
    plan = dict(status="candidate", point=0, reasons=[], source=source, checks=[], proposal=proposal,
                direction={"from": roles[1], "to": roles[0], "sign": 1})
    patch = dict(roles=roles, step=.02, edits=[dict(id=j, vertex=i, fraction=.02) for j, i in enumerate([0, 2])])
    t = dict(plan=plan, patch=patch, source=source, point=0, restored=True, limit=.02,
             site=dict(point=0, bones=roles[:]))
    point = dict(part="5:0", primary=True, focus=True, limits=[], issue="support", metric="drop", view=0,
                 index=0, edge=[0, 2], t=.5,
                 experiment=dict(seeds=[0, 1], context=[], boundary=[2], transfers=[dict(roles=roles)]))
    vertices = {str(j): dict(id="5:0", vertex=r["vertex"], bindM=list(r["bindM"])) for j, r in enumerate(edits)}
    return dict(frame=7, side="left", zone="hip", weightTrial=t,
                structure=dict(source=source, points=[point], parts={"5:0": part}, expected=roles, vertices=vertices))


def roundtrip():
    c = sample()
    def row(inward):
        return dict(frame=7, views=[dict(metrics=dict(drop=inward), fixed=[
            dict(inwardMm=inward, fromBaselineMm=inward, visibility="visible", worldM=[0, 0, 0])])])
    def state(x):
        return dict(worldM=[0, 0, 0], restRadiusMm=80, visibility=dict(status="visible"), inwardMm=[x])
    c["weightTrial"]["controls"] = [dict(frames=[row(i)]) for i in [5, 7, 3, 5]]
    anchor = dict(part="5:0", edge=[0, 2], t=.5, states=[state(5), state(3)])
    metric = dict(metric="drop", mm=[5, 3], anchors=[[anchor], [dict(anchor)]], change="absent", reasons=[])
    pair = dict(samePose=True, limitReason=None, manual=True, priority="P0", tags=["absent"], frame=7, side="left",
                zone="hip", rigs=[dict(history=[dict(frame=7)], outcome="check")]*2, signals=[],
                views=[dict(shot=dict(frame=7, angle=135), metrics=[metric])])
    return c, pair


class CandidateTests(unittest.TestCase):
    def test_only_tested_weights_survive_reexport(self):
        before = skin()
        command, edits = prepare(sample(), before, 1)
        self.assertEqual((command["from"], command["to"]), ("bone_2", "leftHand"))
        self.assertEqual(list(edits), [0, 1])
        verify_models(before, skin(), skin(.02), "cloth", edits)
        for control, trial in [(skin(.01), skin(.02)), (before, before), (before, skin(-.02)),
                               (before, skin(.02, .01)), (before, skin(.02, move=.002))]:
            with self.assertRaises(InvalidInput):
                verify_models(before, control, trial, "cloth", edits)
        g = [dict(key="skin", changes=[dict(state="changed", fields=["weights"], name="cloth")])]
        verify_scene(g, "cloth")
        with self.assertRaises(InvalidInput):
            verify_scene(g + g, "cloth")

    def test_reject_out_of_bounds_and_stale_steps(self):
        for key, value in [("fraction", .03), ("vertex", 1), ("before", {"hips": .3}), ("bindM", [0, .01, 0])]:
            c = sample()
            c["weightTrial"]["plan"]["proposal"]["edits"][0][key] = value
            with self.assertRaises(InvalidInput):
                prepare(c, skin(), 1)
        c = sample()
        c["structure"]["points"][0]["experiment"]["boundary"].append(0)
        with self.assertRaises(InvalidInput):
            prepare(c, skin(), 1)

    def test_explicit_point_pair_and_direction_must_match_even_on_valid_data(self):
        for sign in (None, -1, True, 0):
            with self.assertRaises(InvalidInput):
                prepare(sample(), skin(), sign)
        for site in ({}, dict(point=1, bones=["leftUpperLeg", "hips"]), dict(point=0, bones=["hips", "leftUpperLeg"])):
            c = sample()
            c["weightTrial"]["site"] = site
            with self.assertRaises(InvalidInput):
                prepare(c, skin(), 1)

    def test_an_improved_target_does_not_erase_a_different_transition(self):
        c, pair = roundtrip()
        adverse = dict(pair, frame=1, priority="P2", signals=[dict(key="loss", change="added")], tags=["added"])
        p00 = dict(pair, priority="P00", frame=5, tags=["unknown"])
        changes = review(c, [dict(mode="crouch", cases=[pair]), dict(mode="squat", cases=[adverse, p00])])
        self.assertEqual(changes["risks"][0]["newSignals"], ["loss"])
        self.assertEqual(changes["unresolved"][0]["frame"], 5)
        self.assertEqual(changes["target"]["mm"], [5, 3])
        for key, value in [("t", .45), ("edge", [0, 3]), ("part", "4:0")]:
            c, pair = roundtrip()
            pair["views"][0]["metrics"][0]["anchors"][0][0][key] = value
            with self.assertRaises(InvalidInput):
                reproduction(c, pair)
        c, pair = roundtrip()
        pair["views"][0]["metrics"][0]["anchors"][0][0]["states"][1]["visibility"]["status"] = "blocked"
        with self.assertRaises(InvalidInput):
            reproduction(c, pair)

    def test_quiet_manual_target_and_partner_need_unique_bidirectional_evidence(self):
        c, pair = roundtrip()
        other, partner = roundtrip()
        c["partner"] = other
        other["frame"] = partner["frame"] = 9
        other["weightTrial"]["source"]["shots"][0]["frame"] = partner["views"][0]["shot"]["frame"] = 9
        for control in other["weightTrial"]["controls"]:
            control["frames"][0]["frame"] = 9
            v = control["frames"][0]["views"][0]
            v["metrics"]["narrow"] = v["metrics"].pop("drop")
        for rig in partner["rigs"]:
            rig["history"][0]["frame"] = 9
        other["structure"]["points"][0]["metric"] = "narrow"
        view = partner["views"][0]
        metric = view["metrics"][0]
        metric.update(metric="narrow", active=[False, False], change="quiet")
        view["readingsMm"] = [{"narrow": 5}, {"narrow": 3}]
        reports = [dict(mode="crouch", cases=[pair, partner])]
        self.assertEqual(review(c, reports)["partner"]["change"], "quiet")
        for records in ([], [metric, metric], [dict(metric, anchors=[metric["anchors"][0], None])]):
            view["metrics"] = records
            with self.assertRaisesRegex(InvalidInput, "crouch left hip F9 135° narrow"):
                review(c, reports)

    def test_matching_occlusion_keeps_geometry_but_cannot_clear_review(self):
        c, pair = roundtrip()
        anchor = pair["views"][0]["metrics"][0]["anchors"][0][0]
        trial = c["weightTrial"]["controls"][2]["frames"][0]["views"][0]
        anchor["states"][1]["visibility"]["status"] = trial["fixed"][0]["visibility"] = "blocked"
        self.assertEqual(reproduction(c, pair)["limitations"], ["visibility"])
        for bad in (None, float("nan"), 3.2):
            trial["metrics"]["drop"] = bad
            with self.assertRaises(InvalidInput):
                reproduction(c, pair)
        trial["metrics"]["drop"] = 3
        anchor["states"][1]["worldM"] = [0, 0, .01]
        with self.assertRaises(InvalidInput):
            reproduction(c, pair)

    def test_structural_changes_hold_even_when_projection_is_quiet_or_unknown(self):
        c, pair = roundtrip()
        for signal in (dict(key="selfIntersection", indices=[2]), dict(key="section", indices=[1]),
                       dict(key="contact", before="near", after="crossing")):
            added = dict(signal, change="added", active=[False, True])
            adverse = dict(pair, frame=112, signals=[added], tags=["unknown", "added"])
            result = review(c, [dict(mode="crouch", cases=[pair]), dict(mode="squat", cases=[adverse])])
            risk, = result["risks"]
            self.assertEqual((risk["mode"], risk["frame"]), ("squat", 112))
            self.assertEqual(risk["newSignals"], [signal["key"]])
            self.assertEqual(risk["structuralChanges"], [added])

    def test_existing_outputs_and_missing_project_revision_stop_before_render(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "render") as renderer:
            root = Path(d)
            a, b = root / "a.blend", root / "b.vrm"
            a.touch()
            b.touch()
            with self.assertRaises(FileExistsError):
                cli.run(a, b, root, "target")
            for kw in (dict(project="demo"), dict(revision=5), dict(limit=20), dict(limit=float("nan"))):
                with self.assertRaises(InvalidInput):
                    cli.run(a, b, root / "out", "target", **kw)
            renderer.assert_not_called()

    def test_no_choice_or_changed_response_cannot_cross_the_render_boundary(self):
        c = sample()
        trial = c["weightTrial"]
        trial["source"].update(sha="sha", frame=7, side="left", zone="hip")
        data = dict(cases=[c], mode="crouch", sha="sha")
        manifest = dict(sheets=[{}], sha="sha")
        args = [Path("b.vrm"), Path("out"), "crouch:left:hip:7", "sha", 2]
        with mock.patch.object(cli, "render", return_value=manifest), \
                mock.patch.object(cli, "reports", return_value=[data]):
            for options in ({}, {"site": trial["site"]}, {"site": trial["site"], "direction": "negative"}):
                with self.assertRaises(InvalidInput):
                    cli.experiment(*args, **options)
            self.assertIs(cli.experiment(*args, site=trial["site"], direction="positive")[1], c)
            trial["plan"]["status"] = "review"
            with self.assertRaises(InvalidInput):
                cli.experiment(*args)

    def test_no_proposal_no_blender_and_stale_input_no_report(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(cli, "BlenderRunner") as runner:
            root = Path(d)
            a, b = root / "a.blend", root / "b.vrm"
            a.touch()
            b.touch()
            def probe(vrm, out, target, sha, limit):
                out.mkdir()
                (out / "manifest.json").write_text("{}")
                if target == "stale":
                    b.write_bytes(b"changed")
                return {"missing": []}, {"weightTrial": {"plan": dict(status="review", reasons=["weak"])}}
            with mock.patch.object(cli, "experiment", probe):
                result = cli.run(a, b, root / "out", "weak")
                self.assertEqual(result["status"], "review")
                self.assertFalse((root / "out/candidate").exists())
                with self.assertRaises(InvalidInput):
                    cli.run(a, b, root / "bad", "stale")
                self.assertFalse((root / "bad/report.json").exists())
            runner.assert_not_called()

    def test_missing_report_and_swapped_file_are_not_valid_evidence(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            item = dict(file="crouch.json", cases=[], sha256="")
            manifest = dict(fps=60, modes=["crouch"], sheets=[item])
            p = d / "crouch.json"
            p.write_text(json.dumps(dict(mode="crouch", fps=60, physics=False, cases=[])))
            with self.assertRaises(InvalidInput):
                list(cli.reports(d, manifest))
            item["sha256"] = cli._sha256_file(p)
            item["file"] = "../other.json"
            with self.assertRaises(InvalidInput):
                list(cli.reports(d, manifest))

    @unittest.skipUnless(os.environ.get("ACC_WEIGHT_CANDIDATE"), "需要本机独立回放目录")
    def test_history_export_guarded_at_each_size(self):
        base = Path(os.environ["ACC_WEIGHT_CANDIDATE"])
        source = None
        for label, limit, expected in [("proof05", .5, 8.339), ("proof1", 1, 7.686), ("proof2", 2, 6.378)]:
            d = base / label
            record = json.loads((d / "report.json").read_bytes())
            self.assertEqual(record["source"], source or record["source"])
            source = record["source"]
            self.assertEqual(record["status"], "hold")
            self.assertEqual(record["vertices"], 9)
            self.assertEqual(record["maxStepPp"], limit)
            self.assertEqual(record["candidate"]["blend"], cli._sha256_file(d / "candidate/work/character_vrm_ready.blend"))
            self.assertEqual(record["candidate"]["vrm"], cli._sha256_file(d / "candidate/exports/avatar_preview.vrm"))
            for key in ("probe", "comparison"):
                self.assertEqual(record[key], cli._sha256_file(d / key / "manifest.json"))
            probe = json.loads((d / "probe/manifest.json").read_bytes())
            c, = next(cli.reports(d / "probe", probe))["cases"]
            manifest = json.loads((d / "comparison/manifest.json").read_bytes())
            self.assertEqual(manifest["sha"], [source["vrm"], record["candidate"]["vrm"]])
            paired = review(c, cli.reports(d / "comparison", manifest))
            self.assertEqual(paired["target"]["mm"], [8.992, expected])
            # Guard both P0 poses. A better bottom contour and a deeper
            # half-squat fold must survive in the same exported evidence.
            crouch = json.loads((d / "comparison/crouch.json").read_bytes())
            half, = [r for r in crouch["cases"] if r["frame"] == 236 and r["side"] == "left" and r["zone"] == "hip"]
            self.assertEqual(half["priority"], "P0")
            view, = [v for v in half["views"] if v["shot"]["angle"] == 135]
            fold, = [m for m in view["metrics"] if m["metric"] == "fold"]
            self.assertEqual(fold["mm"], [8.449, {.5: 8.674, 1: 8.935, 2: 9.865}[limit]])
            self.assertEqual(paired["risks"], record["review"]["risks"])
            self.assertEqual(len(paired["modes"]), 10)
            self.assertTrue(any(q["priority"] == "P0" for q in paired["risks"]))
            if limit == 2:
                self.assertEqual(paired["target"]["fromBaselineMm"], [10.119, 7.162])
                self.assertEqual(paired["target"]["inwardMm"], [10.119, 7.108])
                self.assertTrue(any(q["mode"] == "squat" and q["frame"] == 112 and "loss" in q["newSignals"]
                                    for q in paired["risks"]))
