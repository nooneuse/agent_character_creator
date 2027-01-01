# SPDX-License-Identifier: Apache-2.0
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_store import ProjectStore, _sha256_file
from server.services import InvalidInput, StaleRevision, impact, part_assembly, rework


def model(attached=True, stiffness=1):
    nodes = [{"name": "Hip", "children": [1]}, {"name": "Hair"}]
    springs = [{"name": "original", "joints": [{"node": 1}]}]
    if attached:
        nodes[0]["children"].extend([2, 4])
        nodes.extend([{"name": "Wing", "children": [3]}, {"name": "joint"},
                      {"name": "Tail", "children": [5]}, {"name": "tip"}])
        springs.extend([{"name": "wingL", "joints": [{"node": 3}], "center": 0},
                        {"name": "swish", "joints": [{"node": 5, "stiffness": stiffness}],
                         "colliderGroups": [0]}])
    doc = {"nodes": nodes, "extensions": {
        "VRMC_vrm": {"specVersion": "1.0", "humanoid": {"humanBones": {"hips": {"node": 0}}}},
        "VRMC_springBone": {"springs": springs, "colliders": [{"node": 0, "shape": {"sphere": {}}}],
                            "colliderGroups": [{"name": "hips", "colliders": [0]}]}}}
    data = json.dumps(doc).encode()
    return (struct.pack("<4sIII4s", b"glTF", 2, len(data)+28, len(data), b"JSON") + data
            + struct.pack("<I4s", 0, b"BIN\0"))


class RepairTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        (self.root / impact.READY).write_bytes(b"BLENDER A")
        (self.root / rework.PREVIEW).write_bytes(model(False))

        def build(work, files, *_):
            (files / impact.READY).write_bytes(b"BLENDER B")
            (files / rework.PREVIEW).write_bytes(model())
        with patch.object(part_assembly, "_build", build):
            self.result = part_assembly.prepare(self.store, "demo", dict(
                expected_revision=1, packages=["AA=="], plan={"target": _sha256_file(self.root / rework.PREVIEW)}), None)
        self.source = self.result["workspace"]
        self.original = self.root / ".rework" / self.source

    def act(self, action, key, **kw):
        body = dict(action=action, workspace=key, expected_revision=1)
        body.update(kw)
        return rework.execute(self.store, "demo", body, studio=True)

    def fork(self, **kw):
        args = dict(preference="balanced", parts=["Tail"], token=self.result["token"])
        return self.act("repair", self.source, **{**args, **kw})

    def test_compare_against_assembly_and_publish_only_after_review(self):
        choices = self.result["attachment_options"]["parts"]
        self.assertEqual([p["name"] for p in choices], ["Wing", "Tail"])
        repair = self.fork()
        key = repair["task"]["workspace"]
        folder = Path(repair["directory"])
        files = folder / "files"
        self.assertEqual(repair["task"]["expected"], {"physics": ["swish"]})
        self.assertIn("碰撞体 hips", repair["agent_instruction"])
        self.assertIn("转身反向", repair["agent_instruction"])
        self.assertNotIn("wingL", repair["agent_instruction"])
        self.assertFalse(repair["can_accept"])
        self.assertEqual(repair["changed"], [])
        (files / impact.READY).write_bytes(b"BLENDER C")
        self.assertFalse(self.act("inspect", key)["can_accept"])
        (files / rework.PREVIEW).write_bytes(model(stiffness=2))
        diff = self.act("diff", key)
        self.assertTrue(diff["can_accept"])
        self.assertEqual(diff["diff"]["counts"], {"expected": 1})
        self.assertEqual(diff["diff"]["checks"], ["quickLook", "reversal", "sideStop", "stride", "run", "aboutTurn", "crouch", "stop"])
        self.assertEqual(diff["original"], _sha256_file(self.original / "files" / rework.PREVIEW))
        self.assertEqual(diff["diff"]["sources"][0]["original"], diff["original"])
        self.assertIn("tab=rig", diff["viewer"])
        self.assertIn("original=" + diff["original"], diff["viewer"])
        pair, = diff["static_comparison"]["pairs"]
        self.assertIn(key + "/baseline/", pair["before"]["model"]["path"])
        self.assertIn(key + "/files/", pair["after"]["model"]["path"])
        self.assertEqual((self.root / rework.PREVIEW).read_bytes(), model(False))
        self.assertEqual((self.original / "files" / rework.PREVIEW).read_bytes(), model())
        self.assertEqual(self.act("inspect", self.source)["token"], self.result["token"])
        self.act("accept", key, token=diff["token"], review_digest=diff["review_digest"])
        self.assertEqual((self.root / impact.READY).read_bytes(), b"BLENDER C")
        self.assertEqual((self.root / rework.PREVIEW).read_bytes(), model(stiffness=2))
        self.assertFalse(self.act("inspect", self.source, expected_revision=2)["can_accept"])

    def test_legacy_static_attachment_needs_neither_spring_chains_nor_expressions(self):
        task = rework._read(self.original.parent, self.source, "demo")
        del task["assembly"]
        rework._save(self.original, task)
        with patch("server.services.attachment_repair._mounts", return_value=[]):
            fresh = self.act("inspect", self.source)
            self.assertNotIn("attachment_options", fresh)
            self.assertTrue(fresh["can_accept"], fresh["problems"])
            updated = self.act("continue", self.source, token=fresh["token"], feedback="检查静态帽子")
            self.assertTrue(updated["can_accept"], updated["problems"])
        (self.original / "scratch/assembly.json").write_text('{"target":"other"}')
        self.assertFalse(self.act("inspect", self.source)["can_accept"])

    def test_old_assembly_multiple_preferences_and_independent_snapshots(self):
        task = rework._read(self.original.parent, self.source, "demo")
        del task["assembly"]
        rework._save(self.original, task)
        fresh = self.act("inspect", self.source)
        paths = set()
        for name, title in [("shape", "造型优先"), ("balanced", "自然平衡"), ("contact", "碰撞优先")]:
            result = self.fork(token=fresh["token"], preference=name)
            self.assertIn(title, result["agent_instruction"])
            paths.add(result["directory"])
        self.assertEqual(len(paths), 3)
        (self.original / "files" / impact.READY).write_bytes(b"BLENDER changed")
        for folder in paths:
            self.assertEqual((Path(folder) / "baseline" / impact.READY).read_bytes(), b"BLENDER B")
            self.assertEqual((Path(folder) / "files" / impact.READY).read_bytes(), b"BLENDER B")

    def test_unselected_chain_changes_are_flagged(self):
        result = self.fork(parts=["Wing"])
        files = Path(result["directory"]) / "files"
        (files / impact.READY).write_bytes(b"BLENDER C")
        (files / rework.PREVIEW).write_bytes(model(stiffness=3))
        diff = self.act("diff", result["task"]["workspace"])
        self.assertEqual(diff["diff"]["counts"], {"unexpected": 1})

    def test_invalid_or_stale_request_never_forks(self):
        for args in [dict(parts=[]), dict(parts=["Hair"]), dict(parts=["Tail", "Tail"]),
                     dict(preference="unknown"), dict(token="stale")]:
            with self.assertRaises(InvalidInput):
                self.fork(**args)
        with self.assertRaises(StaleRevision):
            self.fork(expected_revision=2)
        (self.original / "files" / impact.READY).write_bytes(b"BLENDER modified")
        with self.assertRaises(InvalidInput):
            self.fork()
        self.assertEqual(list(self.original.parent.iterdir()), [self.original])

    def test_snapshot_drift_or_production_change_blocks_promotion(self):
        result = self.fork()
        folder = Path(result["directory"])
        key = result["task"]["workspace"]
        (folder / "files" / impact.READY).write_bytes(b"BLENDER C")
        (folder / "files" / rework.PREVIEW).write_bytes(model(stiffness=3))
        ready = self.act("inspect", key)
        self.assertTrue(ready["can_accept"])
        for path in [folder / "baseline" / impact.READY, self.root / impact.READY]:
            old = path.read_bytes()
            path.write_bytes(b"BLENDER altered")
            stale = self.act("inspect", key)
            self.assertFalse(stale["can_accept"])
            self.assertNotIn("static_comparison", stale)
            with self.assertRaises(InvalidInput):
                self.act("accept", key, token=ready["token"])
            path.write_bytes(old)
