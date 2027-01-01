# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, expressions, hair_rebuild as head, reduction, rework
from server.test_hair_rebuild import model
from server.test_reduction import pieces


class FaceTopologyTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(temp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.head = self.root / head.HEAD
        self.head.write_bytes(pieces(12, "hat"))
        self.rev = 1
        self.target = "head__Hair_Surface"  # arbitrary exporter name, no semantic guesses
        self.plan = dict(sha256=self.call("face-plan")["sha256"], regions=["eyes", "mouth"], parts=[self.target])
        self.options = dict(stage="groups", goal="重排眼口", preserve="眼尾上挑", paths=[head.HEAD])

    def call(self, action, **kw):
        return rework.execute(self.store, "demo", dict(expected_revision=self.rev, action=action, **kw))

    def start(self):
        result = self.call("create", face_topology=self.plan, **self.options)
        self.assertEqual(result["review"]["task"], "face_topology")
        self.assertEqual(result["review"]["method"], "independent")
        self.key = result["task"]["workspace"]
        self.directory = Path(result["directory"])
        self.copy = self.directory / "files" / head.HEAD
        self.assertFalse(result["can_accept"])
        self.assertIn("face-topology.md", result["agent_instruction"])
        self.assertIn("眼窝线", result["agent_instruction"])
        self.assertNotIn("- 脸壳 ·", result["agent_instruction"])

    def inspect(self):
        return self.call("inspect", workspace=self.key)

    def test_scope_and_revision(self):
        for patch in [dict(sha256="old"), dict(parts=[]), dict(parts=["head__lost"]),
                      dict(regions=["eye"]), dict(regions=[]), dict(parts=[self.target]*2), dict(extra=True)]:
            with self.assertRaises(InvalidInput):
                self.call("create", face_topology={**self.plan, **patch}, **self.options)
        with self.assertRaises(InvalidInput):
            self.call("create", face_topology=self.plan, hair_rebuild="whole", **self.options)
        with self.assertRaises(StaleRevision):
            rework.execute(self.store, "demo", dict(action="face-plan", expected_revision=9))

    def test_geometry_guard_and_inputs(self):
        self.start()
        for invalid in (pieces(6, "another"), model("Hair_Surface", "hat", indexed=True),
                        model("Hair_Surface", "hat", move="Hair_Surface"), b"glTFbroken"):
            self.copy.write_bytes(invalid)
            result = self.inspect()
            self.assertTrue(result["problems"])
            self.assertFalse(result["can_accept"])
            with self.assertRaises(InvalidInput):
                self.call("accept", workspace=self.key, token=result["token"])
        self.copy.write_bytes(pieces(5, "hat"))
        (self.root / "images/head_front.png").write_bytes(b"different")
        self.assertIn("参考图", str(self.inspect()["problems"]))

    def test_matching_cameras_only(self):
        self.start()
        self.copy.write_bytes(pieces(6, "hat"))
        check = self.directory / "scratch/face-check-1"
        check.mkdir()
        report = dict(version=1, projection="orthographic",
                      sources=[dict(type="model", sha256=hashlib.sha256(p.read_bytes()).hexdigest())
                               for p in (self.head, self.copy)],
                      views=[dict(camera=["斜仰", 0, 1, 0, .2, 40, -25])],
                      results=[dict(name="斜仰", readings=[{}, {}])])
        (check / "report.json").write_text(json.dumps(report))
        self.assertIn("#views=", self.inspect()["static_comparison"]["url"])
        self.copy.write_bytes(pieces(7, "hat"))
        result = self.inspect()
        self.assertNotIn("#views=", result["static_comparison"]["url"])
        self.assertEqual(result["face"]["observation"]["status"], "stale")

    def test_snapshot_does_not_adopt(self):
        self.start()
        self.copy.write_bytes(pieces(6, "hat"))
        result = self.inspect()
        self.assertEqual(result["face"]["kept"], ["head__hat"])
        self.assertEqual(result["face"]["after"]["changed_triangles"], 6)
        self.assertIn("compare.html", result["static_comparison"]["url"])
        (self.directory / "scratch/face.blend").write_bytes(b"BLENDER edit")
        with self.assertRaises(InvalidInput):
            self.call("save-hair", workspace=self.key, token=result["token"])
        saved = self.call("save-face", workspace=self.key, token=result["token"])
        snapshot = self.directory / saved["task"]["saved_face"][0]["key"]
        self.copy.write_bytes(pieces(7, "hat"))
        with self.assertRaises(InvalidInput):
            self.call("accept", workspace=self.key, token=saved["token"])
        self.assertEqual((snapshot / "head.glb").read_bytes(), pieces(6, "hat"))
        self.assertEqual((snapshot / "face.blend").read_bytes(), b"BLENDER edit")
        self.assertEqual(self.head.read_bytes(), pieces(12, "hat"))

    def test_adoption_handoff_and_later_edit(self):
        self.rev = self.store.set_groups("demo", expected_revision=1,
            texture_groups={"head": {"parts": [self.target, "head__hat"]}},
            physics_groups={"fixed": {"parts": [self.target, "head__hat"]}})["revision"]
        self.start()
        self.copy.write_bytes(pieces(6, "hat"))
        self.rev = self.call("accept", workspace=self.key, token=self.inspect()["token"])["revision"]
        project = self.store.get_project("demo")
        self.assertEqual(project["groups"]["texture_groups"]["head"]["parts"], ["head__hat"])
        self.assertEqual(project["assets"][head.SLOT]["source_meta"]["stage"], "face_topology")
        from server.test_expression_art import confirmed_art
        confirmed_art(self.root)
        prompt = expressions.agent_bundle(self.store, "demo", dict(expected_revision=self.rev))["agent_instruction"]
        for text in ["来源待核对", self.target, "眼尾上挑", "五元音", "25%"]:
            self.assertIn(text, prompt)
        groups = project["groups"]
        groups["texture_groups"]["head"]["parts"].append(self.target)
        (self.root / "parts/groups.json").write_text(json.dumps(groups))
        self.assertIn(self.target, reduction.plan(self.root, project)["groups"][0]["protected"])
        task = self.call("create", hair_rebuild="local", **self.options)
        key = task["task"]["workspace"]
        (Path(task["directory"]) / "files" / head.HEAD).write_bytes(pieces(5, "hat"))
        token = self.call("inspect", workspace=key)["token"]
        self.call("accept", workspace=key, token=token)
        meta = self.store.get_project("demo")["assets"][head.SLOT]["source_meta"]
        self.assertTrue(meta["face_topology"]["regions"]["eyes"]["stale"])
