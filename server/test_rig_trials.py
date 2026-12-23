# SPDX-License-Identifier: Apache-2.0
import json
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, impact, rig_trials, rigging


class Runner:
    def __init__(self, **audit):
        self.audit = audit

    def run(self, script, args):
        def path(arg):
            return Path(args[args.index(arg) + 1])

        if args[0] == "transfer":
            assert path("--rig-plan").is_file()
            audit = dict(operations=[], unweighted=0, zero_fixed=0, sleeve_non_arm_verts=0,
                         sleeve_hand_or_finger_verts=0, distal_finger_dominant_counts={})
            audit.update(self.audit)
            path("--out-report-json").write_text(json.dumps(dict(audit=audit)))
            path("--qa-pose-png").write_bytes(b"pose")
        else:
            assert path("--blend").is_file()
            path("--out-vrm-check-json").write_text("{}")
            path("--out-springs-json").write_text("{}")
            path("--out-qa-image").write_bytes(b"physics")
            path("--out-vrm").write_bytes(b"trial")
        path("--out-blend").write_bytes(b"blend")
        return SimpleNamespace(returncode=0)


class RigTrialTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(temp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        for name in ("work/character.blend", "work/rig_input_meta.json", "work/rig_tripo_vrm.fbx",
                     "work/character_vrm_ready.blend", "exports/avatar_preview.vrm"):
            (self.root / name).write_bytes(b"old")
        self.preview = self.root / rig_trials.OUTPUTS[-1]
        self.plan = self.call("list")["template"]

    def call(self, action, runner=None, **kw):
        return rig_trials.run(self.store, "demo", dict(expected_revision=1, action=action, **kw), runner or Runner())

    def trial(self):
        t = self.call("try", plan=self.plan)["trial"]
        self.folder = self.root / rig_trials.BASE / t["id"]
        return dict(trial_id=t["id"], trial_digest=t["digest"])

    def adopt(self, **opts):
        op = "rig/build-vrm"
        result = impact.execute(self.store, "demo", dict(action="preview", expected_revision=1,
                                                        operation=op, options=opts))
        self.assertTrue(result["impact"]["needs_confirmation"])
        body = dict(opts, expected_revision=1, impact_token=result["impact"]["token"])
        return impact.run(self.store, "demo", body, op,
                          lambda: rigging.build_vrm(self.store, "demo", body, None).fields)

    def test_publish_reviewed_pair_only_after_impact(self):
        opts = self.trial()
        self.assertEqual(self.preview.read_bytes(), b"old")
        self.assertEqual(self.call("list")["trials"][0]["plan"], self.plan)
        result = self.adopt(**opts)
        self.assertEqual(result["revision"], 3)
        self.assertTrue(result["protection"])
        self.assertEqual(self.preview.read_bytes(), b"trial")
        for name in rig_trials.OUTPUTS:
            self.assertEqual((self.folder / name).read_bytes(), (self.root / name).read_bytes())

    def test_stale_input_or_modified_output(self):
        opts = self.trial()
        (self.folder / rig_trials.OUTPUTS[0]).write_bytes(b"changed")
        with self.assertRaisesRegex(InvalidInput, "候选文件变化"):
            self.adopt(**opts)
        (self.root / "work/rig_corrections.json").write_text("{}")
        self.assertTrue(self.call("list")["trials"][0]["stale"])
        with self.assertRaisesRegex(InvalidInput, "输入已变化"):
            self.adopt(**opts)
        with self.assertRaisesRegex(InvalidInput, "输入已变化"):
            self.call("try", plan=self.plan)
        self.assertEqual(self.preview.read_bytes(), b"old")

    def test_reject_bad_ids_instructions_and_revision(self):
        for key in ("../demo", True, "XXX"):
            with self.assertRaises(InvalidInput):
                rig_trials._read(self.root, key)
        with self.assertRaises(StaleRevision):
            rig_trials.run(self.store, "demo", dict(action="list", expected_revision=2), Runner())
        with self.assertRaises(InvalidInput):
            self.call("try", plan=dict(self.plan, steps=[dict(op="execute", mesh="body", why="test")]))
        with self.assertRaises(InvalidInput):
            self.call("try", plan=dict(self.plan, path="/tmp"))
        self.assertFalse((self.root / rig_trials.BASE).exists())

    def test_bad_plan_does_not_hide_other_trials(self):
        bad = self.trial()
        (self.folder / "rig_plan.json").write_text("{}")
        good = self.trial()
        result = self.call("list")
        self.assertEqual(result["unreadable"], [bad["trial_id"]])
        self.assertEqual([row["id"] for row in result["trials"]], [good["trial_id"]])

    def test_waist_chain_deviation_is_visible_without_blocking_adoption(self):
        deviations = {"pendant": {"vertices": 39, "other_bones": ["leftUpperLeg"]}}
        runner = Runner(waist_chain_deviations=deviations)
        trial = self.call("try", plan=self.plan, runner=runner)["trial"]
        listed = self.call("list")["trials"][0]
        self.assertEqual(listed["audit"]["waist_chain_deviations"], deviations)
        self.assertFalse(listed["adoption_error"])
        self.adopt(trial_id=trial["id"], trial_digest=trial["digest"])
        self.assertEqual(self.preview.read_bytes(), b"trial")

    def test_shoulder_report_never_overrides_sleeve_errors(self):
        cap = {"sleeve": dict(vertices=8, seam_vertices=5, sources=["coat"], bones=["upperChest"])}
        examples = {"sleeve": [dict(vertex=23, bones=["leftHand"])]}
        for hand in (1, 0):
            runner = Runner(sleeve_shoulder_transitions=cap, sleeve_hand_or_finger_verts=hand,
                            sleeve_violation_examples=examples if hand else {})
            trial = self.call("try", plan=self.plan, runner=runner)["trial"]
            row = next(r for r in self.call("list")["trials"] if r["id"] == trial["id"])
            self.assertEqual(row["audit"]["sleeve_shoulder_transitions"], cap)
            self.assertEqual(row["audit"]["sleeve_violation_examples"], examples if hand else {})
            opts = dict(trial_id=row["id"], trial_digest=row["digest"])
            if hand:
                with self.assertRaisesRegex(InvalidInput, "袖口"):
                    self.adopt(**opts)
            else:
                self.adopt(**opts)
                self.assertEqual(self.preview.read_bytes(), b"trial")

    def test_sleeve_errors_allow_review_but_prevent_adoption(self):
        for non_arm, hand in [(1964, 0), (0, 1964), (1964, 1964)]:
            with self.subTest(non_arm=non_arm, hand=hand):
                runner = Runner(sleeve_non_arm_verts=non_arm, sleeve_hand_or_finger_verts=hand)
                trial = self.call("try", plan=self.plan, runner=runner)["trial"]
                with self.assertRaisesRegex(InvalidInput, "袖口"):
                    self.adopt(trial_id=trial["id"], trial_digest=trial["digest"])
                listed = next(t for t in self.call("list")["trials"] if t["id"] == trial["id"])
                self.assertIn("袖口", listed["adoption_error"])
                self.assertEqual(self.preview.read_bytes(), b"old")
                self.assertEqual((self.root / "work/character_vrm_ready.blend").read_bytes(), b"old")

    def test_wrong_digest_does_not_publish(self):
        opts = self.trial()
        with self.assertRaises(InvalidInput):
            self.adopt(**dict(opts, trial_digest="wrong"))
        self.assertEqual(self.preview.read_bytes(), b"old")
