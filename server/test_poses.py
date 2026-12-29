# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_access import project_access
from server.project_store import ProjectStore, _sha256_file
from server.services import InvalidInput, StaleRevision, history, impact, poses, rework, rig_trials, rigging
from server.test_rework import vrm


class PoseLibraryTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        (self.root / impact.READY).write_bytes(b"BLENDER original")
        self.preview = self.root / poses.PREVIEW
        self.preview.write_bytes(vrm("first"))
        self.sha = _sha256_file(self.preview)
        self.shot = dict(mode="crouch", frame=236, start=233, end=239, physics=True, angle=-135,
                         region="hips", tilt=-19, crop=dict(zoom=4, x=.2, y=-.3))
        self.verification = dict(angle=90, tilt=-19, start=233, end=239)
        self.note = dict(source="user", area="右髋", kind="defect", priority="P0",
                         shot=self.shot, sha=self.sha, note="上缘下沉")

    def call(self, action, **data):
        return poses.execute(self.store, "demo", dict(action=action, expected_revision=1, data=data))

    def add(self, **data):
        return self.call("add", **{**self.note, **data})["entry"]

    def workspace(self):
        result = rework.execute(self.store, "demo", dict(action="create", expected_revision=1, stage="rig",
                                paths=sorted(rework.PAIR), goal="测试", preserve="原造型"))
        return result["task"]["workspace"], Path(result["directory"]) / "files" / poses.PREVIEW

    def test_capture_survives_edits_and_does_not_adopt(self):
        key, path = self.workspace()
        path.write_bytes(vrm("observed"))
        sha = _sha256_file(path)
        self.call("capture", workspace=key, sha=sha)
        path.write_bytes(vrm("next"))
        with self.assertRaises(InvalidInput):
            self.add(sha=sha, workspace=key)
        entry = self.add(sha=sha, kind="better", against=self.sha)
        self.assertEqual(entry, self.add(sha=sha, kind="better", against=self.sha))
        result = self.call("compare", entry=entry, workspace=key)
        self.assertEqual([m["sha"] for m in result["sources"]], [sha, self.sha, _sha256_file(path)])
        self.assertEqual(result["shot"], self.shot)
        self.assertIn(result["token"], result["viewer"])
        self.assertEqual((self.root / result["sources"][0]["path"]).read_bytes(), vrm("observed"))
        path.write_bytes(vrm("edited"))
        with self.assertRaises(InvalidInput):
            self.call("compare", entry=entry, workspace=key, token=result["token"])
        with patch.object(poses, "_motion_version", return_value="changed"), self.assertRaises(InvalidInput):
            self.call("compare", entry=entry)
        self.assertEqual(self.preview.read_bytes(), vrm("first"))
        self.assertEqual(len(self.call("list")["entries"]), 1)
        self.assertEqual(len(self.call("list")["captures"]), 2)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_motion_and_baseline_drift(self):
        self.add(kind="pin")
        with patch.object(poses, "_motion_version", return_value="changed"):
            row = self.call("list")["entries"][0]
            self.assertTrue(row["motion_stale"])
            self.assertIsNone(row["reference"])
            self.assertIn("需重新定位", poses.brief(self.root))
        key, _ = self.workspace()
        self.preview.write_bytes(vrm("other"))
        with self.assertRaises(InvalidInput):
            self.call("list", workspace=key)

    def test_recovery_views_preserve_legacy_pins_and_distinguish_active_legs(self):
        left = dict(self.shot, mode="recover", frame=47, start=44, end=50)
        right = dict(left, mode="recoverRight")
        with patch.object(poses, "_motion_version", return_value="f82ca363f02a2e3e8262dc02b9ee7dfec98d005eae3ff14d7e249b3f4949b8be"):
            old = self.add(kind="pin", shot=left)
        self.assertEqual(self.call("compare", entry=old)["shot"], left)
        self.add(priority="P00", shot=left)
        new = self.add(kind="pin", shot=right)
        self.assertEqual(self.call("compare", entry=new)["shot"], right)
        active, previous = self.call("list", kind="pin")["entries"]
        self.assertEqual(active["reference"], self.sha)
        self.assertTrue(previous["blocked"])
        with patch.object(poses, "_sha256_file", return_value="0"*64):
            self.assertTrue(all(r["motion_stale"] for r in poses._entries(poses._read(self.root))))

    def test_stale_failure_warns_without_blocking_relocated_pose(self):
        with patch.object(poses, "_motion_version", return_value="old"):
            old = self.add(priority="P00")
        self.add(kind="pin")
        current, stale = self.call("list")["entries"]
        self.assertEqual(stale["id"], old)
        self.assertTrue(stale["motion_stale"])
        self.assertIn("需重新定位", poses.brief(self.root))
        self.assertFalse(current["blocked"])
        self.assertEqual(current["reference"], self.sha)
        with self.assertRaises(InvalidInput):
            self.call("compare", entry=old)
        self.add(priority="P00", shot=dict(self.shot, angle=90))
        self.assertTrue(self.call("list", kind="pin")["entries"][0]["blocked"])

    def test_verified_needs_a_distinct_view_covering_the_claimed_interval(self):
        claim = dict(kind="verified", source="agent", evidence="侧面与斜后方连看髋部")
        v = self.verification
        for change in [dict(evidence="只看正面，侧面未验证"), dict(verification={}),
                       dict(verification=dict(v, angle=-135)), dict(verification=dict(v, tilt=91)),
                       dict(verification=dict(v, start=234)), dict(verification=dict(v, end=235)),
                       dict(verification=dict(v, start=False)), dict(verification=dict(v, end=300)),
                       dict(verification=dict(v, mode="walk")), dict(verification=dict(v, angle=181)),
                       dict(verification=dict(v, angle=-180), shot=dict(self.shot, angle=180)),
                       dict(verification=dict(v, tilt=90), shot=dict(self.shot, tilt=90)),
                       dict(verification=v, shot=dict(self.shot, start=236, end=236))]:
            with self.subTest(change=change), self.assertRaises(InvalidInput):
                self.add(**{**claim, **change})
        with self.assertRaises(InvalidInput):
            self.add(kind="pin", verification=v)
        with self.assertRaises(InvalidInput):
            self.add(kind="verified", source="agent", verification=v)
        self.assertFalse((self.root / poses.INDEX).exists())
        second = dict(v, angle=-135, tilt=0, end=240)
        entry = self.add(**claim, verification=second)
        row, = self.call("list")["entries"]
        self.assertEqual(row["verification"], second)
        self.assertEqual(row["reference"], self.sha)
        self.assertEqual(self.call("compare", entry=entry)["shot"], self.shot)

    def test_legacy_verification_keeps_replay_but_needs_new_evidence(self):
        self.call("capture", sha=self.sha)
        index = poses._read(self.root)
        row = dict(self.note, kind="verified", source="agent", evidence="连看侧面", motion_version=poses._motion_version())
        entry = history._hash(row)
        index["entries"][entry] = dict(row, id=entry, sequence=1, revision=1, archived=False)
        poses._write(self.root, index)
        legacy, = self.call("list")["entries"]
        self.assertTrue(legacy["needs_verification"])
        self.assertIsNone(legacy["reference"])
        self.assertIn("待补复验", poses.brief(self.root))
        self.assertEqual(self.call("compare", entry=entry)["shot"], self.shot)

    def test_feedback_sources_and_scoped_failure(self):
        self.add(kind="pin")
        self.add(kind="tolerated", area="靴跟")
        self.add(kind="verified", area="左髋", source="agent", evidence="侧面和斜侧连看",
                 verification=self.verification)
        failed = self.add(priority="P00", shot=dict(self.shot, angle=90, frame=239, start=239, end=240))
        rows = self.call("list", area="右髋")["entries"]
        self.assertTrue(all(row["blocked"] and not row["reference"] for row in rows))
        self.assertEqual(self.call("list", kind="verified")["entries"][0]["reference"], self.sha)
        self.assertIsNone(self.call("list", kind="tolerated")["entries"][0]["reference"])
        self.call("archive", entry=failed)
        self.assertEqual(self.call("list", area="右髋")["entries"][0]["reference"], self.sha)
        self.assertEqual(len(self.call("list", archived=True)["entries"]), 4)
        self.call("restore", entry=failed)
        self.assertIn("需复查结构", poses.brief(self.root))

    def test_baseline_reused_and_comparison_direction(self):
        history.execute(self.store, "demo", dict(action="save", stage="rig", expected_revision=1))
        self.assertEqual(self.call("list")["baselines"][0]["sha"], self.sha)
        self.assertEqual(self.call("list")["entries"], [])
        self.preview.write_bytes(vrm("second"))
        second = _sha256_file(self.preview)
        entry = self.add(sha=second, kind="worse", against=self.sha)
        self.assertEqual(self.call("list")["entries"][0]["reference"], self.sha)
        compare = self.call("compare", entry=entry)
        self.assertEqual([m["sha"] for m in compare["sources"]], [self.sha, second])
        self.assertEqual(len(list((self.root / ".history/objects").glob(self.sha))), 1)
        history._object(self.root, self.sha).write_bytes(b"damaged")
        with self.assertRaises(InvalidInput):
            self.call("compare", entry=entry)

    def test_unlocated_text_and_task_boundaries(self):
        self.preview.unlink()
        pending = dict(kind="pending", source="user", area="左膝", note="不确定是哪一版", priority="P1")
        entry = self.call("add", **pending)["entry"]
        with self.assertRaises(InvalidInput):
            self.call("compare", entry=entry)
        self.assertFalse(self.call("list")["captures"])
        for opts in ({}, {"trial": True}, {"inspection_only": True}):
            brief = rigging.agent_bundle(self.store, "demo", opts)["agent_instruction"]
            self.assertEqual("不确定是哪一版" in brief, not opts.get("inspection_only"))
            self.assertEqual("poses list" in brief, not opts.get("inspection_only"))
        self.preview.write_bytes(vrm("first"))
        key, _ = self.workspace()
        result = rework.execute(self.store, "demo", dict(action="inspect", workspace=key, expected_revision=1))
        self.assertIn("不确定是哪一版", result["agent_instruction"])
        self.assertNotIn("poses", result["task"]["paths"])

    def test_invalid_claims_and_untrusted_sources(self):
        for change in [dict(kind="pin", source="agent"), dict(kind="tolerated", source="agent"),
                       dict(kind="better"), dict(kind="worse", against=self.sha), dict(kind="pending"),
                       dict(kind="verified", source="agent"), dict(kind="pin", priority="P00"),
                       dict(sha=self.sha[:12]), dict(sha="b"*64), dict(path="../x"), dict(workspace="../../"),
                       dict(shot=dict(self.shot, frame=True)), dict(shot=dict(self.shot, angle=float("nan"))),
                       dict(shot=dict(self.shot, end=300)), dict(shot=dict(self.shot, crop=dict(zoom=2, x=1))),
                       dict(shot=dict(self.shot, physics="yes")), dict(shot=dict(self.shot, mode="unknown"))]:
            with self.subTest(change=change), self.assertRaises(InvalidInput):
                self.add(**change)
        self.assertFalse((self.root / poses.INDEX).exists())
        with self.assertRaises(StaleRevision):
            poses.execute(self.store, "demo", dict(action="add", data=self.note, expected_revision=0))
        with project_access(self.store, "demo"):
            self.assertEqual(self.call("list")["entries"], [])
            with self.assertRaises(InvalidInput):
                self.add()
        self.preview.unlink()
        self.preview.symlink_to(self.root / impact.READY)
        with self.assertRaises(InvalidInput):
            self.call("capture", sha=self.sha)

    def test_trial_manifest_and_project_isolation(self):
        key = "1"*32
        base = self.root / rig_trials.BASE / key
        (base / "exports").mkdir(parents=True)
        model = base / poses.PREVIEW
        model.write_bytes(vrm("trial"))
        sha = _sha256_file(model)
        manifest = dict(id=key, files=dict.fromkeys([*rig_trials.OUTPUTS, "rig_plan.json"], sha),
                        inputs={}, input_sha256="", audit={}, revision=1, intent="trial")
        (base / "manifest.json").write_text(json.dumps(manifest))
        self.add(trial=key, sha=sha)
        model.write_bytes(vrm("tampered"))
        with self.assertRaises(InvalidInput):
            self.call("list", trial=key)
        self.store.create_project("other")
        with self.assertRaises(InvalidInput):
            poses.execute(self.store, "other", dict(action="add", expected_revision=1, data=dict(self.note, sha=sha)))

    def test_cli_and_mcp_share_data(self):
        args = ["--projects-root", str(self.root.parent)]
        data = dict(self.note, kind="verified", source="agent", evidence="侧面及斜后方确认",
                    verification=self.verification)
        result = subprocess.run([sys.executable, "-m", "server.cli", *args, "poses", "add", "--id", "demo",
                                 "--expected-revision", "1", "--data", json.dumps(data)],
                                capture_output=True, text=True, check=True)
        msg = dict(id=1, jsonrpc="2.0", method="tools/call", params=dict(name="poses",
                   arguments=dict(id="demo", expected_revision=1, action="list")))
        catalog = dict(id=2, jsonrpc="2.0", method="tools/list")
        out = subprocess.run([sys.executable, "mcp/history_stdio.py", *args],
                             input=json.dumps(msg)+"\n"+json.dumps(catalog)+"\n",
                             capture_output=True, text=True, check=True)
        reply, tools = map(json.loads, out.stdout.splitlines())
        schema = next(t["inputSchema"] for t in tools["result"]["tools"] if t["name"] == "poses")
        self.assertIn("verification", schema["properties"]["data"]["properties"])
        rows = json.loads(reply["result"]["content"][0]["text"])["entries"]
        self.assertEqual(rows[0]["id"], json.loads(result.stdout)["entry"])
        self.assertEqual(rows[0]["verification"], self.verification)
