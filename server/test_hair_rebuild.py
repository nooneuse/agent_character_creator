# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
import shlex
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, hair_rebuild as hair, notebook, parts, rework


def model(*names, move=None, indexed=False):
    binary = struct.pack("<9f", 0, 0, 0, 1, 0, 0, 0, 1, 0)
    nodes = [dict(mesh=0, name=name) for name in names]
    if move:
        nodes[names.index(move)]["translation"] = [0, 1, 0]
    primitive = dict(attributes=dict(POSITION=0))
    views = [dict(buffer=0, byteLength=len(binary))]
    accessors = [dict(bufferView=0, type="VEC3", count=3, componentType=5126)]
    if indexed:
        primitive["indices"] = 1
        views.append(dict(buffer=0, byteOffset=len(binary), byteLength=12))
        accessors.append(dict(bufferView=1, type="SCALAR", count=6, componentType=5123))
        binary += struct.pack("<6H", 0, 1, 2, 2, 1, 0)
    doc = dict(asset=dict(version="2.0"), scenes=[dict(nodes=list(range(len(names))))],
               nodes=nodes, meshes=[dict(primitives=[primitive])], bufferViews=views,
               accessors=accessors, buffers=[dict(byteLength=len(binary))])
    raw = json.dumps(doc).encode()
    raw += b" " * (-len(raw) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 28 + len(raw) + len(binary), len(raw), b"JSON")
            + raw + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


class HairRebuildTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.store = ProjectStore(temp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.head = self.root / hair.HEAD
        self.head.write_bytes(model("face", "curl", "tip"))
        self.body = self.root / "parts/parts_body_segmented.glb"
        self.body.write_bytes(b"body")
        self.rev = 1
        self.options = dict(stage="groups", goal="重建卷梢", preserve="五官", paths=[hair.HEAD], hair_rebuild="local")

    def call(self, action, **kw):
        return rework.execute(self.store, "demo", dict(expected_revision=self.rev, action=action, **kw))

    def start(self):
        info = self.call("create", **self.options)
        self.assertEqual(info["review"]["task"], "hair_rebuild")
        self.assertEqual(info["review"]["method"], "independent")
        self.key = info["task"]["workspace"]
        self.directory = Path(info["directory"])
        self.copy = self.directory / "files" / hair.HEAD
        return info

    def test_local_snapshot_survives_iteration_and_discard(self):
        (self.root / "images/head_front.png").write_bytes(b"front")
        first = self.start()
        self.assertFalse(first["can_accept"])
        for word in ("局部发束", "head__curl", "hair-rebuild.md", "images/head_front.png"):
            self.assertIn(word, first["agent_instruction"])
        self.assertFalse((self.directory / "files" / self.body.relative_to(self.root)).exists())
        self.copy.write_bytes(model("face", "curl", "new", indexed=True))
        blend = self.directory / "scratch/hair.blend"
        blend.write_bytes(b"BLENDER edit")
        result = self.call("inspect", workspace=self.key)
        self.assertEqual(result["hair"]["after"]["triangles"], 6)
        self.assertIn("compare.html", result["static_comparison"]["url"])
        saved = self.call("save-hair", workspace=self.key, token=result["token"])
        self.assertEqual(saved["revision"], 1)
        snapshot = self.directory / saved["task"]["saved_hair"][0]["key"]
        self.call("continue", workspace=self.key, token=saved["token"], feedback="再收一点")
        self.copy.write_bytes(model("face", "short"))
        blend.write_bytes(b"BLENDER edited")
        with self.assertRaises(InvalidInput):
            self.call("accept", workspace=self.key, token=saved["token"])
        latest = self.call("inspect", workspace=self.key)
        self.call("discard", workspace=self.key, token=latest["token"])
        self.assertEqual(self.call("list", stage="groups")["tasks"][0]["saved_hair"], saved["task"]["saved_hair"])
        self.assertEqual((snapshot / "head.glb").read_bytes(), model("face", "curl", "new", indexed=True))
        self.assertEqual((snapshot / "hair.blend").read_bytes(), b"BLENDER edit")
        self.assertEqual(self.head.read_bytes(), model("face", "curl", "tip"))
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_regroup_and_protection(self):
        groups = dict(texture_groups={"head": {"parts": ["head__face"]}, "hair": {"parts": ["head__curl", "head__tip"]}},
                      material_groups={"hair": {"parts": ["head__tip"]}},
                      physics_groups={"fixed": {"parts": ["head__face", "body__coat", "head__tip"]}},
                      part_nudges={"body__coat": [0, 1, 0], "head__curl": [1, 0, 0]})
        self.rev = self.store.set_groups("demo", expected_revision=1, **groups)["revision"]
        self.options["hair_rebuild"] = "whole"
        self.start()
        self.copy.write_bytes(model("face", "curl", "end", move="curl"))
        result = self.call("inspect", workspace=self.key)
        h = result["hair"]
        self.assertEqual(h["kept"], ["head__face"])
        self.assertEqual(h["modified"], ["head__curl"])
        self.assertEqual(h["added"], ["head__end"])
        self.assertEqual(h["removed"], ["head__tip"])
        self.assertEqual(h["after"]["changed_triangles"], 2)
        self.assertEqual(h["after"]["by_part"]["head__end"], 1)
        with patch.object(self.store, "_atomic_write", side_effect=OSError("full")):
            with self.assertRaises(InvalidInput):
                self.call("accept", workspace=self.key, token=result["token"])
        self.assertEqual(self.head.read_bytes(), model("face", "curl", "tip"))
        self.assertEqual(json.loads((self.root / "parts/groups.json").read_text()), groups)
        result = self.call("inspect", workspace=self.key)
        accepted = self.call("accept", workspace=self.key, token=result["token"])
        project = self.store.get_project("demo")
        self.assertTrue(accepted["backup"]["id"])
        self.assertEqual(project["assets"][hair.SLOT]["source_meta"]["stage"], "hair_rebuild")
        after = project["groups"]
        self.assertEqual(after, json.loads((self.root / "parts/groups.json").read_text()))
        self.assertEqual(after["texture_groups"], {"head": {"parts": ["head__face"]}})
        self.assertEqual(after["material_groups"], {})
        self.assertEqual(after["physics_groups"]["fixed"]["parts"], ["head__face", "body__coat"])
        self.assertEqual(after["part_nudges"], {"body__coat": [0, 1, 0]})
        self.assertEqual(self.body.read_bytes(), b"body")
        self.assertEqual(self.head.read_bytes(), self.copy.read_bytes())
        with self.assertRaisesRegex(InvalidInput, "纹理分组"):
            parts.export_part_groups(self.store, "demo", dict(expected_revision=accepted["revision"]), None)

    def test_scope_incomplete_and_stale(self):
        for kw in [dict(stage="rig"), dict(paths=[hair.HEAD, "parts/parts_body_segmented.glb"]),
                   dict(hair_rebuild="face")]:
            with self.assertRaises(InvalidInput):
                self.call("create", **{**self.options, **kw})
        self.start()
        for bad in [b"glTF", model("bang", "bang"), model("body__arm"), model("face")[:-4]]:
            self.copy.write_bytes(bad)
            result = self.call("inspect", workspace=self.key)
            self.assertFalse(result["can_accept"])
            self.assertTrue(result["problems"])
        self.copy.write_bytes(model("face", "new"))
        self.head.write_bytes(model("other"))
        self.assertFalse(self.call("inspect", workspace=self.key)["can_accept"])
        self.rev = 0
        with self.assertRaises(StaleRevision):
            self.call("inspect", workspace=self.key)

    def test_selected_source_and_reference_changes(self):
        src = self.root / "work/example.glb"
        src.write_bytes(model("original"))
        slot = "candidate_head_05"
        self.store.register_asset("demo", slot, src, expected_revision=1)
        self.rev = self.store.select_candidates("demo", {"head": slot}, expected_revision=2)["revision"]
        created = self.start()
        self.assertIn(slot, created["agent_instruction"])
        self.copy.write_bytes(model("face", "new"))
        ref = self.root / "images/head_left.png"
        ref.write_bytes(b"changed")
        self.assertFalse(self.call("inspect", workspace=self.key)["can_accept"])
        ref.unlink()
        self.assertTrue(self.call("inspect", workspace=self.key)["can_accept"])
        (self.root / created["task"]["hair_rebuild"]["source"]["path"]).write_bytes(b"other")
        self.assertFalse(self.call("inspect", workspace=self.key)["can_accept"])

    def test_hybrid_locks_and_continuation(self):
        self.options["hair_design"] = dict(method="hybrid", locked=["head__face"], regions={"braid": "keep"},
                                           match=" 下缘 ", free="翘起角度")
        first = self.start()
        design = first["task"]["hair_rebuild"]["design"]
        self.assertEqual(design["regions"], dict(front="lock", crown="sheet", back="sheet", braid="keep"))
        for label in ("分区混合", "几何锁 · head__face", "编发 · 保留原件", "尽量接近 · 下缘", "翘起角度"):
            self.assertIn(label, first["agent_instruction"])
        for bad in [model("curl"), model("face", "new", move="face"), model("face", "new", indexed=True)]:
            self.copy.write_bytes(bad)
            review = self.call("inspect", workspace=self.key)
            self.assertFalse(review["can_accept"])
            self.assertIn("几何锁", str(review["problems"]))
            with self.assertRaises(InvalidInput):
                self.call("accept", workspace=self.key, token=review["token"])
        self.copy.write_bytes(model("face", "new"))
        good = self.call("inspect", workspace=self.key)
        self.assertTrue(good["can_accept"])
        args = dict(workspace=self.key, token=good["token"], feedback="收紧")
        with self.assertRaises(InvalidInput):
            self.call("continue", **args, hair_design={"method": "pieces"})
        result = self.call("continue", **args)
        self.assertEqual(result["task"]["hair_rebuild"]["design"], design)
        self.assertIn("hair-check-2", result["agent_instruction"])

    def test_design_scope_and_invalid_inputs(self):
        self.assertEqual(self.start()["task"]["hair_rebuild"]["design"]["method"], "pieces")
        for bad in [None, {}, {"method": []}, {"method": "bad"}, {"method": "hybrid", "regions": {"front": "curve"}},
                    dict(method="pieces", regions={"front": "sheet"}), dict(method="reference", free="x"*801),
                    dict(method="pieces", locked=["head__face"]*2), dict(method="hybrid", locked=["head__???"]),
                    dict(method="pieces", extra=True), dict(method="hybrid", regions={"tail": "lock"})]:
            with self.subTest(bad=bad), self.assertRaises(InvalidInput):
                self.call("create", **self.options, hair_design=bad)
        del self.options["hair_rebuild"]
        with self.assertRaises(InvalidInput):
            self.call("create", **self.options, hair_design={"method": "pieces"})

    def test_reference_defers_hints_and_preserves_constraints(self):
        src = self.root / "work/source.glb"
        src.write_bytes(model("source"))
        slot = "candidate_head_05"
        repair = "上次在鬓角内侧加了短束"
        note = "旧版分叉在眉尾上方"
        self.store.register_asset("demo", slot, src, source_meta={"repair": repair}, expected_revision=1)
        self.rev = self.store.select_candidates("demo", {"head": slot}, expected_revision=2)["revision"]
        notebook.execute(self.store, "demo", dict(action="add", stage="groups", expected_revision=self.rev,
                                                 note=dict(subject="前发", goal=note)))
        ref = self.root / "images/head_front.png"
        ref.write_bytes(b"front")
        self.options["hair_design"] = dict(method="reference", locked=["head__face"], match="保持偏分")
        first = self.start()
        self.assertNotIn(repair, (self.directory / "task.json").read_text())
        self.copy.write_bytes(model("face", "fresh"))
        review = self.call("inspect", workspace=self.key)
        self.assertTrue(review["can_accept"])
        self.assertIn("static_comparison", review)
        again = self.call("continue", workspace=self.key, token=review["token"], feedback="梢端收尖")
        self.assertIn("梢端收尖", again["agent_instruction"])
        for result in (first, review, again):
            brief = result["agent_instruction"]
            self.assertFalse(result["task"]["hair_rebuild"]["handoff"])
            for hint in (slot, repair, note, "compare-parts", "head__curl"):
                self.assertNotIn(hint, brief)
            for requirement in (self.options["goal"], self.options["preserve"], "保持偏分", "head__face"):
                self.assertIn(requirement, brief)
            self.assertIn("hair_review.mjs start", brief)
            self.assertIn("hair_flow.mjs", brief)
            self.assertIn("结构优先", brief)
            self.assertIn("共同漏项", brief)
            self.assertIn("review-fields.json", brief)
            commands = [line for line in brief.splitlines() if "hair_structure.mjs" in line]
            self.assertEqual(len(commands), 5)
            self.assertEqual(shlex.split(commands[0])[-1], str(ref))
            self.assertNotIn(".glb", commands[0])
            for line in commands[1:3]:
                self.assertIn("blockout-", line)
                self.assertNotIn(str(self.head), line)
                self.assertNotIn(str(self.copy), line)
            for line in commands[3:]:
                self.assertIn("fitted-", line)
                self.assertNotIn(str(self.head), line)
                self.assertEqual(shlex.split(line.split(" > ")[0])[-1], str(self.copy))
            self.assertIn("仅在副本已换成本轮新稿后使用", brief)
            self.assertIn("structures 与 qualityReview", brief)
            self.assertIn("group-*.png", brief)
            self.assertIn("docs/hair-form.md", brief)
            self.assertIn("smooth_passes", brief)
            self.assertIn("docs/hair-sections.md", brief)
            self.assertIn("docs/hair-budget.md", brief)
            self.assertIn("preserve_size=True", brief)
            self.assertIn("budget.actual", brief)
            budget = [line for line in brief.splitlines() if line.startswith("python3 -m blender.hair_budget ")]
            self.assertEqual(len(budget), 1)
            number = len(result["task"]["feedback"]) + 1
            self.assertEqual(shlex.split(budget[0])[-1], str(self.directory / "scratch" / f"budget-{number}.json"))
            self.assertIn("sectionChoices", brief)
            self.assertIn("strand_from_edges", brief)
            self.assertIn("fork_from_edges", brief)
            self.assertIn("独立首稿完成前只比自己的内部稿", brief)
            commands = [line for line in brief.splitlines() if "observe.mjs" in line]
            self.assertEqual(len(commands), 2)
            for line in commands:
                argv = shlex.split(line.split(" > ")[0])
                self.assertEqual(argv[-2:], [str(self.copy), str(ref)])
                self.assertNotIn(str(self.head), argv)
        source = self.root / first["task"]["hair_rebuild"]["source"]["path"]
        original = source.read_bytes()
        source.write_bytes(b"other")
        self.assertFalse(self.call("inspect", workspace=self.key)["can_accept"])
        source.write_bytes(original)
        for method in ("pieces", "hybrid"):
            self.options["hair_design"] = dict(method=method)
            brief = self.start()["agent_instruction"]
            self.assertIn("整组审视", brief)
            self.assertIn("assessment.json", brief)
            for hint in ("fan", "offset", "dart", "slim", "fine", "transition=True", "自定义点列",
                         "blender.hair_budget", "budget.parts", "preserve_size=True", "默认不切"):
                self.assertIn(hint, brief)
            for hint in (slot, repair, note, "compare-parts", "head__curl"):
                self.assertIn(hint, brief)

    def test_resuming_older_independent_task_keeps_notes_out_of_summary(self):
        self.options["hair_design"] = {"method": "reference"}
        self.start()
        task = rework._read(self.directory.parent, self.key, "demo")
        task["hair_rebuild"]["handoff"] = "旧候选备注"
        rework._save(self.directory, task)
        before = (self.directory / "task.json").read_bytes()
        review = self.call("inspect", workspace=self.key)
        self.assertNotIn("旧候选备注", review["agent_instruction"])
        self.assertFalse(review["task"]["hair_rebuild"]["handoff"])
        self.assertFalse(self.call("list", stage="groups")["tasks"][0]["hair_rebuild"]["handoff"])
        self.assertEqual((self.directory / "task.json").read_bytes(), before)

    def test_independent_and_report_cameras(self):
        self.options["hair_design"] = {"method": "reference"}
        self.assertIn("未找到参考图", self.start()["agent_instruction"])
        (self.root / "images/head_front.png").write_bytes(b"front")
        first = self.start()
        cmd = next(line for line in first["agent_instruction"].splitlines() if "observe.mjs hair" in line)
        self.assertIn("--projects-root", first["agent_instruction"])
        self.assertIn(str(self.copy), cmd)
        self.assertNotIn(str(self.head), cmd)
        self.assertIn("head_front.png", cmd)
        self.copy.write_bytes(model("face", "new"))
        out = self.directory / "scratch/hair-check-1/report.json"
        out.parent.mkdir()
        cam = ["耳前", 0, 0, 0, .3, 45, 0]
        src = dict(type="model", sha256=hashlib.sha256(self.copy.read_bytes()).hexdigest())
        data = dict(version=1, projection="orthographic", sources=[src], views=[dict(camera=cam)],
                    results=[dict(name=cam[0], readings=[{}])])

        def check(status):
            out.write_text(json.dumps(data))
            review = self.call("inspect", workspace=self.key)
            self.assertTrue(review["can_accept"])
            self.assertEqual(review["hair"]["observation"]["status"], status)
            self.assertEqual("#views=" in review["static_comparison"]["url"], status == "current")
            return review

        check("current")
        cam[6] = 90
        check("invalid")
        cam[6] = 0
        data["sources"].append(dict(type="image", sha256="other"))
        check("stale")
        data["sources"][-1]["sha256"] = hashlib.sha256(b"front").hexdigest()
        check("current")
        self.copy.write_bytes(model("face", "another"))
        check("stale")
