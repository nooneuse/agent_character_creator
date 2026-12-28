# SPDX-License-Identifier: Apache-2.0
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from server.services import InvalidInput, avatar_reduction as avatar
from server.services.vrm_diff import Model
from server.test_rework_diff import model


class Inventory(unittest.TestCase):
    def test_primitives_and_shapes(self):
        def twice(doc, data):
            parts = doc["meshes"][0]["primitives"]
            parts.append(parts[0])
        one = avatar.inventory(Model(model()))["cloth"]
        two = avatar.inventory(Model(model(twice)))["cloth"]
        self.assertTrue(one["skin"] and one["morph"] and one["protected"])
        self.assertEqual(two["triangles"], 2 * one["triangles"])
        self.assertEqual(two["primitives"], 2)

    def test_head_roles_do_not_depend_on_morphs_or_atlas(self):
        def inventory(role=None, material="silk", **extras):
            def edit(doc, blob):
                doc["nodes"][5].update(name="head__part", extras=extras)
                if role:
                    extras["acc_material_group"] = role
                doc["materials"][0]["name"] = material
                doc["meshes"][0]["primitives"][0].pop("targets")
                doc["extensions"]["VRMC_vrm"].pop("expressions")
            return avatar.with_roles(Model(model(edit)))["head__part"]
        self.assertEqual(inventory("head")["protected"], "面部")
        self.assertEqual(inventory("hair")["protected"], "头发")
        self.assertEqual(inventory(material="acc_mat_hair__hair.001")["protected"], "头发")
        self.assertEqual(inventory()["protected"], "面部")
        self.assertEqual(inventory("accessories", acc_texture_group="hair",
                                   acc_physics_group="swing_hair")["protected"], "小件")
        self.assertEqual(inventory(material="acc_mat_hair__accessories.004")["protected"], "小件")

    def test_mapped_face_requires_opt_in_and_hair_never_uses_pose_solver(self):
        for role in ("hair", "head"):
            source = Model(model())
            source.nodes[5]["extras"] = dict(acc_material_group=role)
            source.groups["mesh"]["cloth"]["primitives"][0]["triangles"] = 100
            parts = avatar.with_roles(source)
            self.assertEqual(parts["cloth"]["eligible"], role == "head")
            snapshot = dict(parts=parts, total=100, source={}, token="test")
            with self.assertRaises(InvalidInput):
                avatar.resolve(snapshot, dict(brief=dict(target=80)))
            request = dict(brief=dict(target=80, morphs=["cloth"]))
            if role == "head":
                self.assertEqual(avatar.resolve(snapshot, request)["budgets"], {"cloth": 80})
            else:
                with self.assertRaises(InvalidInput):
                    avatar.resolve(snapshot, request)

    def test_surface_locks_cover_auto_and_manual_quota(self):
        parts = {key: dict(protected=reason, triangles=100, morph=False, vertices=60)
                 for key, reason in [("face", "面部"), ("strand", "头发"), ("flower", "")]}
        snapshot = dict(parts=parts, total=300, source={}, token="test")
        brief = dict(target=250, focus=["face"], editable=list(parts))
        plan = avatar.resolve(snapshot, dict(brief=brief))
        self.assertEqual(plan["budgets"], {"face": 100, "strand": 100, "flower": 50})
        for name in ("face", "strand"):
            with self.assertRaises(InvalidInput):
                avatar.resolve(snapshot, dict(brief=brief, edits=[dict(part=name, quota=80)]))
            with self.assertRaises(InvalidInput):
                avatar.resolve(snapshot, dict(brief=dict(brief, morphs=[name])))
        with self.assertRaises(InvalidInput):
            avatar.resolve(snapshot, dict(brief=dict(target=200)))

    def test_stale_pair_and_revision(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            project = dict(id="demo", revision=1, assets={})
            for path, slot, data in [(avatar.BLEND, "work_character_vrm_ready", b"scene"),
                                     (avatar.VRM, "export_avatar_preview", model())]:
                (root / path).parent.mkdir()
                (root / path).write_bytes(data)
                project["assets"][slot] = dict(sha256=sha256(data).hexdigest())
            first = avatar.inspect(root, project)
            project["revision"] += 1
            self.assertNotEqual(avatar.inspect(root, project)["token"], first["token"])
            (root / avatar.BLEND).write_bytes(b"other")
            with self.assertRaises(InvalidInput):
                avatar.inspect(root, project)


class Bounds(unittest.TestCase):
    def test_caps_floors_and_remainders(self):
        from server.services.reduction import bounded
        count = dict(a=10, b=10, c=5)
        floor = dict(a=3, b=2, c=5)
        weight = dict(a=1, b=1, c=8)
        self.assertEqual(bounded(count, floor, weight, 16), dict(a=6, b=5, c=5))
        for n in range(10, 26):
            out = bounded(count, floor, weight, n)
            self.assertEqual(sum(out.values()), n)
            self.assertTrue(all(floor[k] <= out[k] <= count[k] for k in out))
        for n in [9, 26, 14.0]:
            with self.assertRaises(InvalidInput):
                bounded(count, floor, weight, n)
        self.assertEqual(bounded({}, {}, {}, 0), {})


class Plan(unittest.TestCase):
    def setUp(self):
        self.data = dict(token="source", total=301, source={}, parts={
            k: dict(triangles=n, protected=k == "c", vertices=80)
            for k, n in zip("abc", [100, 101, 100])})

    def plan(self, edits=None, **brief):
        return avatar.resolve(self.data, dict(brief=dict({"target": 201}, **brief), edits=edits or []))

    def test_exact_limit_and_full_table(self):
        edits = [dict(part="a", quota=60)]
        p = self.plan(edits)
        self.assertEqual(p["budgets"], dict(a=60, b=41, c=100))
        self.assertEqual(self.plan(edits + [dict(part="b", quota=41)])["budgets"], p["budgets"])
        self.assertEqual(self.plan(target=202, mode="limit")["planned"], 201)
        self.assertEqual(self.plan(target=100, mode="percent")["planned"], 301)
        self.assertEqual(self.plan(target=301, editable=[])["planned"], 301)

    def test_rejects_ambiguous_and_unsafe_changes(self):
        row = dict(part="a", quota=60)
        for edits in [[row, row], [dict(part="c")], [dict(part="a", path="x")],
                      [dict(part="a", quota=True)], [dict(part="a", quota=61)],
                      [dict(part="b", pins=[3, 3])], [dict(part="unknown")]]:
            with self.assertRaises(InvalidInput):
                self.plan(edits)
        for options in [dict(locked=["a"]), dict(target=200), dict(target=12), dict(editable=[])]:
            with self.assertRaises(InvalidInput):
                self.plan(**options)
        with self.assertRaises(InvalidInput):
            avatar.resolve(self.data, dict(token=self.plan()["token"], brief={"target": 299}))


class Template(unittest.TestCase):
    def test_template_roundtrip(self):
        from unittest.mock import patch
        data = model()
        with TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            project = dict(id="demo", revision=1, assets={})
            for path, slot in [(avatar.BLEND, "work_character_vrm_ready"), (avatar.VRM, "export_avatar_preview")]:
                (root / path).parent.mkdir()
                (root / path).write_bytes(data)
                project["assets"][slot] = dict(sha256=sha256(data).hexdigest())
            with patch.object(avatar, "observe", return_value="no views"):
                brief = dict(target=avatar.inspect(root, project)["total"])
                result = avatar.prepare(root, project, dict(brief=brief), preview=True)
                self.assertEqual(result["views"], [])
                self.assertEqual(avatar.prepare(root, project, result["template"], preview=False), result["plan"])
                with self.assertRaises(InvalidInput):
                    avatar.prepare(root, project, dict(brief=brief), preview=False)


class Retry(unittest.TestCase):
    def test_uses_measured_count_and_preserves_locks(self):
        prior = dict(plan=dict(source="x", brief=dict(target=100, mode="limit", locked=["a"]), edits=[]),
                     actual=98)
        request = avatar.retry({"previous": "old"}, prior, "x")
        self.assertEqual(request["brief"], dict(mode="exact", target=98, locked=["a"]))
        with self.assertRaises(InvalidInput):
            avatar.retry(dict(request, brief={"target": 98}), prior, "x")
        with self.assertRaises(InvalidInput):
            avatar.retry(request, prior, "y")


class Workspace(unittest.TestCase):
    def test_preview_cannot_replace_master_even_with_token(self):
        from unittest.mock import patch
        from server.services import rework
        from server.project_store import ProjectStore, _sha256_file

        with TemporaryDirectory() as tmp:
            store = ProjectStore(tmp)
            project = store.create_project("demo")
            root = store.project_dir("demo")
            for path, slot, data in [(avatar.BLEND, "work_character_vrm_ready", b"BLENDER original"),
                                     (avatar.VRM, "export_avatar_preview", model())]:
                (root / path).write_bytes(data)
                project = store.register_asset("demo", slot, root / path, expected_revision=project["revision"])
            source = avatar.source(root, project)

            def run(action, **kw):
                return rework.execute(store, "demo", dict(action=action, expected_revision=project["revision"], **kw))

            def build(directory, plan, runner):
                files = directory / "files"
                (files / avatar.BLEND).write_bytes(b"BLENDER trial")
                (files / avatar.VRM).write_bytes(model(lambda d, b: d.update(extras={"trial": True})))
                return dict(plan=plan, files={p: _sha256_file(files / p) for p in rework.PAIR})

            with patch.object(avatar, "prepare", return_value=dict(source=source, target=50)), patch.object(
                    avatar, "build", side_effect=build):
                trial = run("avatar-reduce", avatar={})
            self.assertFalse(trial["can_accept"])
            self.assertFalse(trial["problems"])
            key = trial["task"]["workspace"]
            self.assertEqual(rework.preview_candidate(root, project, key), f".rework/{key}/files/{avatar.VRM}")
            with self.assertRaises(InvalidInput):
                run("accept", workspace=key, token=trial["token"])
            (Path(trial["directory"]) / "files" / avatar.BLEND).write_bytes(b"BLENDER edited")
            self.assertTrue(run("inspect", workspace=key)["problems"])
            with self.assertRaises(InvalidInput):
                rework.preview_candidate(root, project, key)
            self.assertEqual(avatar.source(root, project), source)


class StageSeven(unittest.TestCase):
    def test_review_covers_donor_and_restored_cloth(self):
        parts = dict(lid=dict(morph=True, physics=None, bones=["head"]),
                     skirt=dict(morph=False, physics="swing_skirt", bones=["hips"]),
                     hand=dict(morph=False, physics=None, bones=["rightHand"]))
        rows = dict(lid=dict(before=20, actual=18, delta=-2), skirt=dict(before=20, actual=20, delta=2),
                    hand=dict(before=20, actual=20, delta=0))
        checks = avatar.checks(parts, rows)
        self.assertTrue({"face", "gaze", "walk", "recover", "drag", "brake", "stop", "crouch"} <= set(checks))
        self.assertNotIn("hands", checks)

    def test_retry_may_lock_more_but_cannot_relax_constraints(self):
        prior = dict(plan=dict(source="a", brief=dict(mode="limit", target=81, locked=["b"],
                     focus=["f"], morphs=["lip"]), edits=[]), actual=80)
        valid = dict(mode="exact", target=80, locked=["b", "lip"], focus=["f", "r"], morphs=[])
        self.assertEqual(avatar.retry(dict(brief=valid), prior, "a")["brief"], valid)
        for change in [dict(target=81), dict(locked=[]), dict(morphs=["eye"]), dict(focus=[]), dict(mode="limit")]:
            with self.assertRaises(InvalidInput):
                avatar.retry(dict(brief=dict(valid, **change)), prior, "a")

    def test_inventory_previous_tamper_and_stale_revision(self):
        from unittest.mock import patch
        from server.project_store import ProjectStore, _sha256_file
        from server.services import rework
        from server.test_expression_reduction import WorkspaceTests
        with TemporaryDirectory() as tmp:
            store = ProjectStore(tmp)
            project = store.create_project("demo")
            root = store.project_dir("demo")
            files = {avatar.BLEND: b"BLENDER original", avatar.VRM: WorkspaceTests.preview(1500)}
            for name, data in files.items():
                (root / name).write_bytes(data)
                slot = Path(rework.MIRRORS[name]).stem
                project = store.register_asset("demo", slot, root / name, expected_revision=project["revision"])
            package = root / "exports/bundle.zip"
            package.write_bytes(b"previous release")
            rev = project["revision"]

            def run(action, **args):
                return rework.execute(store, "demo", dict(action=action, expected_revision=rev, **args), studio=True)

            def worker(directory, plan, runner):
                dest = directory / "files"
                for rel, data in files.items():
                    self.assertEqual((dest / rel).read_bytes(), data)
                (dest / avatar.BLEND).write_bytes(b"BLENDER changed")
                (dest / avatar.VRM).write_bytes(WorkspaceTests.preview(plan["planned"]))
                return dict(plan=plan, actual=plan["planned"], met=True, missed=[],
                            parts=dict(cloth=dict(actual=plan["planned"], before=1500)),
                            files={path: _sha256_file(dest / path) for path in rework.PAIR})

            def trial(request):
                template = run("avatar-plan", avatar=request)["template"]
                return run("avatar-reduce", avatar=template)

            self.assertEqual(run("avatar-list")["candidates"], [])
            with patch.object(avatar, "observe", return_value=""), patch.object(avatar, "build", side_effect=worker):
                first = trial(dict(brief=dict(mode="limit", target=1201, morphs=["cloth"])))
                key = first["task"]["workspace"]
                second = trial(dict(previous=key))
                latest = second["task"]["workspace"]
                plan = second["task"]["avatar"]["plan"]
                self.assertEqual(plan["target"], 1200)
                self.assertEqual(plan["original_brief"]["target"], 1201)
                self.assertEqual(plan["prior_counts"], {"cloth": 1200})
                self.assertEqual(second["task"]["expected"]["mesh"], ["cloth"])
                self.assertIn("preset/blink", second["task"]["expected"]["expression"])
                self.assertNotIn("review", second["task"])
                self.assertEqual(second["previous"]["sha"], first["preview"])
                self.assertEqual(len(run("avatar-list")["candidates"]), 2)
                self.assertEqual(run("inspect", workspace=key)["preview"], first["preview"])
                (Path(first["directory"]) / "files" / avatar.BLEND).write_bytes(b"BLENDER edited")
                with self.assertRaises(InvalidInput):
                    trial(dict(previous=key))
                self.assertNotIn("viewer", run("inspect", workspace=key))
                checked = run("inspect", workspace=latest)
                self.assertIn("previous_warning", checked)
                self.assertIn("viewer", checked)
            self.assertEqual(store.get_project("demo"), project)
            self.assertEqual(package.read_bytes(), b"previous release")
            for rel, data in files.items():
                self.assertEqual((root / rel).read_bytes(), data)
            store.set_default_provider("demo", "manual_web", expected_revision=rev)
            rev += 1
            self.assertTrue(all(row["stale"] for row in run("avatar-list")["candidates"]))
            self.assertNotIn("viewer", run("inspect", workspace=latest))
