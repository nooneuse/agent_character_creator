# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest.mock import patch

from server.services import InvalidInput, expression_reduction as face


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.info = dict(total=3001, token="v1", missing=[], parts={
            k: dict(before=n, minimum=12+n%2, roles=["aa"], keys=["A"], suggested=k=="lip",
                    reason="", optimized=k=="old") for k, n in [("lip",1001), ("old",1000)]})
        snapshot = dict(total=3001, token="v1", source={}, parts={
            k: dict(eligible=True, triangles=n, protected="形态键")
            for k, n in [("lip",1001), ("old",1000), ("eye",1000)]})
        mock = patch.object(face, "inventory", return_value=(self.info, snapshot))
        mock.start()
        self.addCleanup(mock.stop)

    def test_first_and_manual_are_local(self):
        r = face.prepare(None, None, dict(automatic=True))
        self.assertEqual(r["target"], 801)
        self.assertEqual(r["plan"]["budgets"], dict(lip=801, eye=1000, old=1000))
        self.assertEqual(r["prior"], ["old"])
        r = face.prepare(None, None, dict(token="v1", parts=["lip","old"], target=1501))
        self.assertEqual(r["plan"]["target"], 2501)
        self.assertEqual(r["expected"]["expression"], ["lip/A","old/A","preset/aa"])

    def test_stale_invalid_and_missing(self):
        for opt in [dict(token="v0"),dict(parts=[]),dict(parts=["lip","lip"]),dict(parts=["eye"]),
                    dict(target=10),dict(target=True),dict(target=800),dict(target=1001),dict(path="other")]:
            with self.assertRaises(InvalidInput):
                face.prepare(None, None, dict({"parts":["lip"],"token":"v1","target":801}, **opt))
        self.info["missing"] = ["blink"]
        with self.assertRaises(InvalidInput):
            face.prepare(None, None, dict(automatic=True))


class WorkspaceTests(unittest.TestCase):
    @staticmethod
    def preview(triangles):
        from server.test_rework_diff import model

        def edit(doc, blob):
            # Expand the small test fixture's index stream, keeping all morph rows.
            primitive = doc["meshes"][0]["primitives"][0]
            accessor = doc["accessors"][primitive["indices"]]
            view = doc["bufferViews"][accessor["bufferView"]]
            start = view["byteOffset"]
            view.update(byteOffset=len(blob), byteLength=triangles*6)
            blob.extend(blob[start:start+6]*triangles)
            accessor["count"] = triangles*3
            doc["buffers"][0]["byteLength"] = len(blob)
            presets = doc["extensions"]["VRMC_vrm"]["expressions"]["preset"]
            presets.update({name: presets["blink"] for name in face.FACE})
        return model(edit)

    def setUp(self):
        from tempfile import TemporaryDirectory
        from server.project_store import ProjectStore
        from server.services import rework
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        project = self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.original = {face.avatar.BLEND: b"BLENDER custom lips", face.avatar.VRM: self.preview(1500)}
        for path, data in self.original.items():
            (self.root / path).write_bytes(data)
            slot = rework.MIRRORS[path].split("/")[-1].split(".")[0]
            project = self.store.register_asset("demo", slot, self.root / path, expected_revision=project["revision"])
        self.rev = project["revision"]

    def call(self, action, studio=False, **options):
        from server.services import rework
        return rework.execute(self.store, "demo", dict(action=action, expected_revision=self.rev, **options),
                              studio=studio)

    def generate(self, automatic=True, met=True):
        from server.project_store import _sha256_file

        def worker(directory, plan, runner):
            files = directory / "files"
            for path, data in self.original.items():
                self.assertEqual((files / path).read_bytes(), data)
            n = plan["target"] if met else plan["target"]+2
            (files / face.avatar.BLEND).write_bytes(b"BLENDER reduced")
            (files / face.avatar.VRM).write_bytes(self.preview(n))
            return dict(actual=n, met=met, files={p: _sha256_file(files / p) for p in self.original},
                        parts={"cloth": dict(before=1500, actual=n, poses=30, peak_pose="blink", peak_error=.0001)})

        options = dict(automatic=True) if automatic else dict(
            token=self.call("expression-plan")["token"], parts=["cloth"], target=1300)
        with patch.object(face.avatar, "build", side_effect=worker), patch("server.services.expressions.build") as build:
            trial = self.call("expression-reduce", face_reduction=options, review_mode="fine")
            build.assert_not_called()
        self.args = dict(workspace=trial["task"]["workspace"], token=trial["token"])
        return trial

    def amend(self):
        from server.services import expression_art
        options = dict(expected_revision=self.rev, items={"happy":{"amend":True,"profile":"检查下唇"}},
                       decision="补充侧面要求")
        token = expression_art.execute(self.store, "demo", dict(options, action="preview"))["impact_token"]
        self.rev = expression_art.execute(self.store, "demo", dict(options, action="confirm", impact_token=token))["revision"]

    def test_refresh_trial_review_without_reducing_or_unlocking(self):
        from pathlib import Path
        from server.services import review_policy
        from server.test_expression_art import confirmed_art
        confirmed_art(self.root)
        before = self.generate()
        folder = Path(before["directory"]) / "files"
        pair = {path:(folder / path).read_bytes() for path in self.original}
        self.call("handoff", **self.args, note=dict(subject="试减", check="复查原侧面"))
        self.amend()
        def status():
            return review_policy.execute(self.store, "demo", dict(action="status", workspace=self.args["workspace"],
                                         expected_revision=self.rev, key=before["review"]["key"]))["report"]
        self.assertEqual(status()["state"], "stale")
        with self.assertRaises(InvalidInput):
            self.call("accept", studio=True, **self.args)
        with patch.object(face.avatar, "build", side_effect=AssertionError):
            after = self.call("inspect", **self.args)
            repeat = self.call("inspect", **self.args)
        self.assertTrue(after["review_refreshed"])
        self.assertTrue(repeat["stale_handoff"])
        self.assertNotIn("handoff", repeat)
        self.assertEqual(after["review"]["previous_review"], before["review"]["key"])
        self.assertNotEqual(before["review"]["key"], after["review"]["key"])
        self.assertEqual(after["review"]["mode"], before["review"]["mode"])
        self.assertEqual(after["review"], repeat["review"])
        self.assertEqual(status()["state"], "stale")
        self.assertTrue(after["can_accept"])
        for path, data in self.original.items():
            self.assertEqual((self.root / path).read_bytes(), data)
            self.assertEqual((folder / path).read_bytes(), pair[path])
        with self.assertRaisesRegex(InvalidInput, "只供验收"):
            self.call("continue", workspace=self.args["workspace"], token=after["token"], feedback="改下巴")

    def test_changed_pair_cannot_refresh_trial_review(self):
        from pathlib import Path
        from server.test_expression_art import confirmed_art
        confirmed_art(self.root)
        trial = self.generate()
        self.amend()
        for location in (self.root, Path(trial["directory"]) / "files"):
            path = location / face.avatar.BLEND
            old = path.read_bytes()
            path.write_bytes(b"BLENDER changed")
            result = self.call("inspect", **self.args)
            self.assertFalse(result["can_accept"])
            self.assertEqual(trial["review"], result["review"])
            path.write_bytes(old)

    def test_generated_pair_single_review_and_restore(self):
        from server.http_api.project_views import build_stage56_payload
        from server.services import history
        grid = self.root / "work/expressions_13_grid.png"
        grid.write_bytes(b"unreduced grid")

        def grid_url():
            assets = self.store.get_project("demo")["assets"]
            return build_stage56_payload(self.root, "demo", assets, self.root / "donor")["expressions_qa_url"]

        trial = self.generate()
        self.assertTrue(trial["can_accept"])
        self.assertEqual(trial["review"]["task"], "expressions")
        self.assertEqual(trial["review"]["mode"], "fine")
        self.assertEqual(trial["agent_instruction"].count("## 本次验收"), 1)
        self.assertIn("只读面部试减", trial["agent_instruction"])
        self.assertEqual(self.call("diff", **self.args)["diff"]["checks"][:2], ["face", "gaze"])
        with self.assertRaises(InvalidInput):
            self.call("accept", **self.args)
        result = self.call("accept", studio=True, **self.args)
        self.rev = result["revision"]
        self.assertIsNone(grid_url())
        row = self.call("expression-plan")["parts"]["cloth"]
        self.assertTrue(row["optimized"])
        self.assertFalse(row["suggested"])
        snapshot = self.call("avatar-list")
        self.assertTrue(snapshot["parts"]["cloth"]["optimized"])
        self.assertEqual(snapshot["total"], 1200)
        with self.assertRaises(InvalidInput):
            face.avatar.resolve(snapshot, dict(brief=dict(target=1100)))
        plan = face.avatar.resolve(snapshot, dict(brief=dict(target=1100, morphs=["cloth"])))
        self.assertEqual(plan["before"] - plan["planned"], 100)
        args = dict(expected_revision=self.rev, stage="expressions", snapshot=result["backup"]["id"])
        diff = history.execute(self.store, "demo", dict(args, action="compare"))
        history.execute(self.store, "demo", dict(args, action="restore", token=diff["token"]))
        self.assertTrue(grid_url())
        for path, data in self.original.items():
            self.assertEqual((self.root / path).read_bytes(), data)

    def test_manual_discard_and_modified_pair(self):
        from pathlib import Path
        trial = self.generate(automatic=False)
        self.assertEqual(trial["task"]["expression_reduction"]["actual"], 1300)
        (Path(trial["directory"]) / "files" / face.avatar.BLEND).write_bytes(b"BLENDER tampered")
        check = self.call("inspect", **self.args)
        self.assertFalse(check["can_accept"])
        self.call("discard", workspace=self.args["workspace"], token=check["token"])
        for path, data in self.original.items():
            self.assertEqual((self.root / path).read_bytes(), data)
        self.assertEqual(self.store.get_project("demo")["revision"], self.rev)

    def test_unmet_target_only_allows_comparison(self):
        trial = self.generate(met=False)
        self.assertFalse(trial["can_accept"])
        with self.assertRaises(InvalidInput):
            self.call("accept", studio=True, **self.args)
