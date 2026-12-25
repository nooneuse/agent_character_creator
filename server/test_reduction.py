# SPDX-License-Identifier: Apache-2.0
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from server.project_store import ProjectStore
from server.services import InvalidInput, jobs, reduction, rework
from server.services.materials_and_assembly import file_triangles, inspect_texture_groups
from server.test_hair_rebuild import model


def pieces(n, other="Face"):
    """Simple independent mesh instances for testing budgets and approval, not Blender."""
    raw = model("Hair_Surface", other)
    length = struct.unpack_from("<I", raw, 12)[0]
    doc = json.loads(raw[20:20 + length])
    doc["bufferViews"].append(dict(buffer=0, byteOffset=36, byteLength=12*n))
    doc["accessors"].append(dict(bufferView=1, type="SCALAR", count=3*n, componentType=5125))
    doc["meshes"].append(dict(primitives=[dict(attributes=dict(POSITION=0), indices=1)]))
    doc["nodes"][0]["mesh"] = 1
    data = raw[28 + length:] + struct.pack("<III", 0, 1, 2) * n
    doc["buffers"][0]["byteLength"] = len(data)
    js = json.dumps(doc).encode()
    js += b" " * (-len(js) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(js) + len(data), len(js), b"JSON")
            + js + struct.pack("<I4s", len(data), b"BIN\0") + data)


class ReductionTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.store = ProjectStore(folder.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.head = self.root / reduction.path_for("head")
        self.head.write_bytes(pieces(100))
        self.body = self.root / reduction.path_for("body")
        self.body.write_bytes(pieces(60))
        groups = {"hair": {"parts": ["head__Hair_Surface", "head__Face"]},
                  "body": {"parts": ["body__Hair_Surface", "body__Face"]}}
        self.project = self.store.set_groups("demo", groups, {}, expected_revision=1)
        self.runner = Mock()
        self.runner.run.side_effect = self.generate
        self.plan = self.call("reduction-plan")
        self.opts = dict(token=self.plan["token"], group="hair", mode="target", value=25)

    @staticmethod
    def generate(script, args, **kw):
        folder = Path(args[0])
        request = json.loads((folder / "request.json").read_bytes())
        (folder / "preview.glb").write_bytes(pieces(24))
        (folder / "report.json").write_text(json.dumps({k: {"reason": ""} for k in request["budgets"]}))
        return Mock(returncode=0)

    def call(self, action, **opts):
        return rework.execute(self.store, "demo", dict(action=action, expected_revision=2, **opts), self.runner)

    def test_allocation(self):
        counts = {"a": 4, "b": 100, "c": 1000}
        for n in (28, 100, 500, 1103):
            budgets = reduction.allocate(counts, n)
            self.assertEqual(sum(budgets.values()), n)
            self.assertEqual(budgets["a"], 4)
            self.assertGreaterEqual(budgets["b"] * 10, budgets["c"])
        with self.assertRaises(InvalidInput):
            reduction.allocate(counts, 27)

    def test_ratio_and_defaults(self):
        self.assertEqual(self.plan["total"], 162)
        self.assertEqual(self.plan["groups"][0]["protected"], ["head__Face"])
        opts = dict(self.opts, mode="ratio", value=50)
        self.assertEqual(reduction.prepare(self.root, self.project, opts)["budgets"], {"head__Hair_Surface": 50})
        for bad in [dict(value=0), dict(value=True), dict(value=101), dict(mode="uv"),
                    dict(protected=["body__Face"]), dict(protected=["head__Hair_Surface"])]:
            with self.subTest(bad), self.assertRaises(InvalidInput):
                self.call("reduce", reduction={**self.opts, **bad})
        self.body.write_bytes(pieces(59))
        with self.assertRaisesRegex(InvalidInput, "变化"):
            self.call("reduce", reduction=self.opts)
        self.runner.run.assert_not_called()

    def test_uv_and_file_measurement(self):
        path = self.root / "parts/group_hair.glb"
        path.write_bytes(pieces(80000))
        self.assertEqual(file_triangles(path), 80001)
        self.head.write_bytes(path.read_bytes())
        plan = self.call("reduction-plan")
        options = dict(self.opts, mode="uv", token=plan["token"])
        self.assertEqual(reduction.prepare(self.root, self.project, options)["target"], 76000)
        api = Mock(store=self.store)
        api.preview.return_value = {}
        body = dict(group="hair", expected_revision=2)
        self.assertIn("80,001", jobs.run_texture_api(api, "demo", body)["warnings"][0])
        with self.assertRaisesRegex(InvalidInput, "Smart UV"):
            jobs.run_texture_api(api, "demo", dict(body, confirmed=True))
        api.client.assert_not_called()
        path.write_bytes(pieces(79999))
        self.assertFalse(jobs.run_texture_api(api, "demo", body)["warnings"])

    def test_save_and_accept_body(self):
        result = self.call("reduce", reduction=dict(self.opts, group="body"))
        self.assertEqual(result["task"]["reduction"]["after"], 25)
        self.assertTrue(result["static_comparison"]["url"])
        self.assertEqual(self.body.read_bytes(), pieces(60))
        key = result["task"]["workspace"]
        args = dict(workspace=key, token=result["token"])
        updated = self.call("save-reduction", **args)
        saved = updated["task"]["saved_reduction"]
        self.assertEqual((Path(result["directory"]) / saved["key"] / "body.glb").read_bytes(), pieces(24))
        self.assertEqual(self.store.get_project("demo")["revision"], 2)
        with self.assertRaisesRegex(InvalidInput, "刷新"):
            self.call("accept", **args)
        accepted = self.call("accept", workspace=key, token=updated["token"])
        self.assertTrue(accepted["backup"])
        self.assertEqual(self.body.read_bytes(), pieces(24))
        self.assertEqual(self.head.read_bytes(), pieces(100))
        project = self.store.get_project("demo")
        self.assertEqual(project["groups"], self.project["groups"])
        (self.root / "parts/group_body.glb").write_bytes(pieces(60))
        rows, _, _ = inspect_texture_groups(self.root, project["assets"], project["groups"])
        self.assertIn("重新导出", rows["body"]["problem"])
        self.assertFalse(rows["body"]["group_glb"]["exists"])

    def test_tampering_and_failures(self):
        result = self.call("reduce", reduction=self.opts)
        (Path(result["directory"]) / "files" / reduction.path_for("head")).write_bytes(pieces(23))
        inspected = self.call("inspect", workspace=result["task"]["workspace"])
        self.assertFalse(inspected["can_accept"])
        self.runner.run.side_effect = OSError()
        with self.assertRaisesRegex(InvalidInput, "Blender"):
            self.call("reduce", reduction=self.opts)
        self.assertEqual(self.head.read_bytes(), pieces(100))
        self.assertEqual(len(self.call("list", stage="groups")["tasks"]), 1)

    def test_priority_is_optional_disjoint_and_bounded(self):
        self.assertEqual(reduction.prepare(self.root, self.project, self.opts)["strategy"], "balanced")
        weights = {"a": 1, "b": 2, "c": 6}
        counts = dict.fromkeys(weights, 100)
        for target in (36, 130, 290):
            budgets = reduction.allocate(counts, target, weights)
            self.assertEqual(sum(budgets.values()), target)
            self.assertTrue(all(12 <= n <= 100 for n in budgets.values()))
        budgets = reduction.allocate(counts, 130, weights)
        self.assertLess(budgets["a"], budgets["b"])
        self.assertLess(budgets["b"], budgets["c"])
        key = "head__Hair_Surface"
        for bad in [dict(strategy="bad"), dict(priority=[key]), dict(observation={}),
                    dict(strategy="adaptive", priority=[key, key]), dict(strategy="adaptive", priority=["head__Face"]),
                    dict(strategy="adaptive", priority=["body__Face"]), dict(strategy="adaptive", observation="path")]:
            with self.subTest(bad=bad), self.assertRaises(InvalidInput):
                self.call("reduce", reduction=dict(self.opts, **bad))
        self.runner.run.assert_not_called()

    def test_adaptive_observations_and_failure_isolation(self):
        from unittest.mock import patch
        def observe(folder, phase):
            if phase == "measure":
                info = {"name": "Hair_Surface", "mask": "", "visible": .5, "pixels": 100,
                        "opening": 2, "outline": .1, "bend": .5}
                (folder / "visibility.json").write_text(json.dumps({"0/0": info}))
            else:
                views = dict(angles=[{"camera": ["正面", 0, 0, 0, 1, 0, 0]}], gaps=[])
                (folder / "changes.json").write_text(json.dumps(views))
        opts = dict(self.opts, strategy="adaptive", priority=["head__Hair_Surface"])
        with patch.object(reduction, "_observe", side_effect=observe):
            result = self.call("reduce", reduction=opts)
        data = result["task"]["reduction"]
        self.assertEqual(data["after"], 25)
        self.assertEqual(data["details"]["head__Hair_Surface"]["observed"]["opening"], 2)
        self.assertNotIn("mask", str(data))
        self.assertIn("#views=", result["static_comparison"]["url"])
        with patch.object(reduction.shutil, "which", return_value=None), self.assertRaisesRegex(InvalidInput, "Node"):
            self.call("reduce", reduction=opts)
        self.assertEqual(len(self.call("list", stage="groups")["tasks"]), 1)
        self.assertEqual(self.head.read_bytes(), pieces(100))
