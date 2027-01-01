# SPDX-License-Identifier: Apache-2.0
import json
import struct
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from server.project_store import ProjectStore, _sha256_file
from server.services import InvalidInput, StaleRevision, expression_art as art, expressions, history, references, rework
try:
    from PIL import Image, ImageDraw
except ImportError:
    Image = None


def confirmed_art(root):
    """Prepare an already approved set for tests of downstream packet routing."""
    head = root / "images/head_front.png"
    head.parent.mkdir(exist_ok=True)
    head.write_bytes(b"confirmed head")
    rows = {}
    for key in art.PRESETS:
        rel = f"work/expression_art/{key}.png"
        (root / rel).parent.mkdir(exist_ok=True)
        (root / rel).write_bytes(key.encode())
        rows[key] = dict(neutral=_sha256_file(head), path=rel, sha256=_sha256_file(root / rel), notes={})
    (root / art.ACTIVE).write_text(json.dumps(rows))
    return rows


class ProjectCase(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.store = ProjectStore(self.base / "projects")
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.head = self.root / "images/head_front.png"
        self.head.parent.mkdir(exist_ok=True)
        self.head.write_bytes(b"neutral")
        self.rev = 1

    def call(self, action, **body):
        result = art.execute(self.store, "demo", dict({"action":action, "expected_revision":self.rev}, **body))
        self.rev = result["revision"]
        return result

    def approve(self, items):
        options = dict(items=items, decision="只采用列出的格子")
        proposal = self.call("preview", **options)
        return self.call("confirm", **options, impact_token=proposal["impact_token"])


class ArtTest(ProjectCase):
    def test_first_build_and_rebuild_require_current_art(self):
        ready = self.root / "work/character_vrm_ready.blend"
        ready.write_bytes(b"BLENDER ready")
        preview = self.root / "exports/avatar_preview.vrm"

        def packet():
            with self.assertRaisesRegex(InvalidInput, "停用"):
                expressions.build(self.store, "demo", {"expected_revision":1})
            return expressions.agent_bundle(self.store, "demo", {"expected_revision":1})

        for existing in (False, True):
            if existing:
                preview.write_bytes(b"approved")
            self.assertTrue(packet()["needs_expression_art"])
            rows = confirmed_art(self.root)
            self.assertNotIn("needs_expression_art", packet())
            (self.root / art.ACTIVE).write_text(json.dumps({"happy":rows["happy"]}))
            self.assertTrue(packet()["needs_expression_art"])
            self.head.write_bytes(b"other")
            self.assertEqual(packet()["expression_art"]["stale"], ["happy"])
            (self.root / art.ACTIVE).unlink()
        self.assertEqual(ready.read_bytes(), b"BLENDER ready")
        self.assertEqual(preview.read_bytes(), b"approved")

    def test_legacy_review_and_workspace_switch_to_art(self):
        from server.services import review_policy, impact
        from server.test_rework import vrm
        (self.root / impact.READY).write_bytes(b"BLENDER original")
        (self.root / rework.PREVIEW).write_bytes(vrm("original"))
        def call(action, **args):
            return rework.execute(self.store, "demo", dict(expected_revision=1, action=action, **args))
        draft = call("create", stage="expressions", goal="局部", preserve="其他", paths=sorted(rework.PAIR))
        d = Path(draft["directory"])
        key = d.name
        task = rework._read(d.parent, key, "demo")
        old = dict(task["review"])
        del old["expressionArt"], old["key"]
        task["review"] = review_policy.save_plan(d / "scratch", old)
        rework._save(d, task)
        (d / "files" / impact.READY).write_bytes(b"BLENDER new")
        (d / "files" / rework.PREVIEW).write_bytes(vrm("new"))
        rows = confirmed_art(self.root)
        status = review_policy.execute(self.store,"demo",dict(action="status", key=task["review"]["key"],
                                                             workspace=key, expected_revision=1))
        self.assertFalse(status["report"]["technicalClear"])
        result = call("inspect", workspace=key)
        self.assertFalse(result["can_accept"])
        with self.assertRaises(InvalidInput):
            call("accept",workspace=key,token=result["token"])
        renewed = call("continue",workspace=key,token=result["token"],feedback="按图复核")
        self.assertEqual(renewed["review"]["expressionArt"]["confirmed"],rows)
        self.assertNotEqual(renewed["review"]["key"],task["review"]["key"])
        rows["happy"]["notes"]["profile"] = "以修正后的下唇为准"
        (self.root / art.ACTIVE).write_text(json.dumps(rows))
        self.assertFalse(call("inspect",workspace=key)["can_accept"])

    def test_impact_tracks_confirmed_not_drafts_and_ignores_rig_only(self):
        from server.services import impact
        check = self.root / "work/vrm_preview_check.json"
        def status():
            data = impact.execute(self.store,"demo",dict(expected_revision=1,action="status"))
            return next(r for r in data["steps"] if r["step"] == "preview")
        check.write_text('{"base_expression_count":0}')
        self.assertNotIn("images/head_front.png", status()["inputs"])
        check.write_text('{"base_expression_count":13}')
        impact.execute(self.store,"demo",dict(expected_revision=1,action="protect",stage="expressions"))
        (self.root/art.PENDING).write_text("{}")
        self.assertNotEqual(status()["state"], "review")
        rows = confirmed_art(self.root)
        self.assertEqual(status()["state"], "review")
        impact.execute(self.store,"demo",dict(expected_revision=1,action="review",step="preview",token=status()["token"]))
        rows["happy"]["notes"]["profile"] = "侧影校正"
        (self.root/art.ACTIVE).write_text(json.dumps(rows))
        self.assertIn(art.ACTIVE, str(status()["reasons"]))

    def test_head_in_another_format_invalidates_review_even_if_png_remains(self):
        from server.services import review_policy
        body = dict(expected_revision=self.rev)
        packet = expressions.agent_bundle(self.store, "demo", body)
        plan = review_policy.attach(self.root, "demo", "expressions", body, packet)["review"]
        body.update(action="status", key=plan["key"])
        self.assertEqual(review_policy.execute(self.store, "demo", body)["report"]["state"], "new")
        other = self.base / "new.jpg"
        other.write_bytes(b"another head")
        body["expected_revision"] = self.store.register_asset(
            "demo", "head_front", other, expected_revision=self.rev)["revision"]
        self.assertTrue(self.head.exists())
        self.assertTrue(review_policy.execute(self.store, "demo", body)["report"]["changedTargets"])

    def test_missing_targets_keep_old_projects_readable(self):
        self.head.unlink()
        self.assertEqual(self.call("status")["missing"], list(art.PRESETS))
        brief = expressions.agent_bundle(self.store, "demo", {"expected_revision":1})["agent_instruction"]
        self.assertIn("局部修复", brief)
        self.assertNotIn("expression-style", brief)
        self.assertNotIn("眼窝线是否固定", brief)
        with self.assertRaises(StaleRevision):
            self.call("draft", expected_revision=0)
        with self.assertRaises(InvalidInput):
            self.call("draft", items={"blink":{"file":"x"}})

    def test_unsafe_paths_and_damaged_assets(self):
        self.assertFalse(history._belongs("refs","work/expression_art/../blink.png"))
        self.assertFalse(history._belongs("refs","work/expression_art/extra.png"))
        self.assertTrue(history._belongs("refs","work/expression_art/happy_draft.png"))
        (self.root/art.ACTIVE).write_text('{"happy":{"path":"../../secret"}}')
        with self.assertRaises(InvalidInput):
            self.call("status")


@unittest.skipUnless(Image, "Pillow is only needed by the expression-art image commands")
class ImageTest(ProjectCase):
    def setUp(self):
        super().setUp()
        self.im = Image.new("RGB", (240,240), "white")
        ImageDraw.Draw(self.im).line((60,95,180,95), fill="black", width=3)
        self.im.save(self.head)
        self.file = dict(file=str(self.head))
        self.call("draft", items={k:self.file for k in art.PRESETS})

    def test_refs_rework_cannot_split_art_from_its_manifest(self):
        self.approve({"blink": {}})
        before = self.call("status")
        args = dict(stage="refs", expected_revision=self.rev)
        choices = rework.execute(self.store, "demo", dict(args, action="list"))["choices"]
        self.assertIn("images/head_front.png", choices)
        for path in (art.ACTIVE, art.PENDING, before["confirmed"]["blink"]["path"],
                     before["drafts"]["happy"]["path"]):
            with self.subTest(path=path):
                self.assertNotIn(path, choices)
                with self.assertRaises(InvalidInput):
                    rework.execute(self.store, "demo", dict(args, action="create", paths=[path],
                                                          goal="单独替换", preserve="其他格"))
        self.assertEqual(self.call("status"), before)

    def test_overlapping_bands_and_dense_columns_measure_unmarked_pixels(self):
        from server.expression_images import _measure

        band = dict(box=[-.6, -.5, .6, -.1], threshold=140, columns=16)
        dense = dict(band, box=[-.01, -.5, .01, -.1], columns=9)

        def measure(**bands):
            frame = Image.new("RGB", (960, 960), "white")
            ImageDraw.Draw(frame).line((180, 370, 780, 370), fill="black", width=4)
            return _measure([frame, frame.copy()], bands, True)

        expected = measure(liner=band)["liner"]
        self.assertTrue(all("unverified" not in row for row in expected))
        self.assertEqual(measure(eye=band, liner=band)["liner"], expected)
        for row in measure(liner=dense)["liner"]:
            self.assertEqual(row["art"], expected[0]["art"])
            self.assertEqual(row["model"], row["art"])

    def test_isolation_approval_and_rollback(self):
        status = self.call("status")
        self.assertFalse(status["confirmed"])
        self.assertEqual(len(status["drafts"]),6)
        self.assertTrue(set(art.PRESETS).isdisjoint(references.REF_SLOTS_ORDER))
        self.assertEqual(self.store.get_project("demo")["assets"], {})
        self.assertEqual(list((self.root/"images").iterdir()),[self.head])
        with self.assertRaises(InvalidInput):
            self.call("confirm", items={"happy":{}}, decision="ok")
        proposal = self.call("preview", items={"blink":{}}, decision="ok")
        with self.assertRaises(InvalidInput):
            self.call("confirm", items={"happy":{}}, decision="ok", impact_token=proposal["impact_token"])
        self.assertEqual(self.call("status"),status)
        result = self.approve({"blink":{"structure":"下方线"}, "sad":{}})
        self.assertEqual(set(result["recheck"]), {"blink","blinkLeft","blinkRight","sad"})
        self.assertEqual(self.call("status")["confirmed"]["blink"]["notes"]["structure"],"下方线")
        b = expressions.agent_bundle(self.store, "demo", {"expected_revision":self.rev})
        self.assertIn("下方线",b["agent_instruction"])
        self.assertNotIn("happy_draft", b["agent_instruction"])
        opts = dict(stage="refs", snapshot=result["backup"], expected_revision=self.rev)
        preview = history.execute(self.store,"demo",dict(action="compare",**opts))
        restored = history.execute(self.store,"demo",dict(action="restore",token=preview["token"],**opts))
        self.rev = restored["revision"]
        self.assertEqual(self.call("status")["drafts"], status["drafts"])
        self.assertFalse(self.call("status")["confirmed"])

    def test_crop_partial_confirm_notes_and_stale_source(self):
        self.approve({k:{} for k in art.PRESETS})
        before = self.call("status")["confirmed"]
        self.call("draft",items={"happy":dict(self.file,crop=[0,0,120,120])})
        self.assertEqual(self.call("status")["confirmed"],before)
        self.approve({"happy":{"amend":True,"profile":"侧影按已采用版，勿再次减半"}})
        self.assertIn("happy",self.call("status")["drafts"])
        self.assertEqual(before["happy"]["sha256"],self.call("status")["confirmed"]["happy"]["sha256"])
        self.assertEqual(self.approve({"happy":{}})["recheck"],["happy"])
        after = self.call("status")["confirmed"]
        self.assertEqual([k for k in before if before[k]!=after[k]], ["happy"])
        with Image.open(self.root/after["happy"]["path"]) as im:
            self.assertEqual(im.size,(120,120))
        self.call("sheet",out=str(self.base/"first"))
        self.assertTrue((self.base/"first/sheet.png").exists())
        self.head.write_bytes(b"new head")
        self.assertEqual(len(self.call("status")["stale"]),6)
        self.assertFalse(self.call("status")["confirmed"])

    def test_atomic_invalid_batch_and_failure(self):
        old = self.call("status")
        with self.assertRaises(InvalidInput):
            self.call("draft",items={"blink":self.file,"happy":dict(self.file,crop=[1,0,300,240])})
        with patch.object(self.store,"_atomic_write",side_effect=OSError("busy")), self.assertRaises(OSError):
            self.approve({"blink":{}})
        self.assertEqual(old,self.call("status"))
        with self.assertRaises(InvalidInput):
            self.call("draft",items={"../happy":self.file})
        with self.assertRaises(InvalidInput):
            expressions.build(self.store,"demo",dict(expected_revision=self.rev),None,None)

    def test_measured_height_local_tail_and_uncertain_alignment(self):
        self.approve({"blink":{}})
        vrm, frame = self.base/"model.vrm", self.base/"frame.png"
        info = dict(extensions=dict(VRMC_vrm=dict(specVersion="1.0",expressions=dict(preset=dict(blink={})))))
        raw = json.dumps(info).encode()
        raw += b" "*(-len(raw)%4)
        vrm.write_bytes(struct.pack("<4sIII4s",b"glTF",2,28+len(raw),len(raw),b"JSON")+raw+struct.pack("<I4s",0,b"BIN\0"))
        model = Image.new("RGB", self.im.size,"white")
        ImageDraw.Draw(model).line([(60,85),(95,95),(180,95)],fill="black",width=3)
        model.save(frame)
        face = dict(nose=[120,120],pose_nose=[120,120],pupils=[[70,80],[170,80]])
        spec = dict(preset="blink", vrm=str(vrm),sha256=_sha256_file(vrm),camera="front",alignment_checked=True,
                    frame=str(frame),neutral_frame=str(self.head),art=face,model=dict(face),
                    bands=dict(eye=dict(box=[-.5,-.5,.5,-.1],threshold=155,columns=5,skip=[4])))
        p = self.base/"spec.json"
        def run(name):
            p.write_text(json.dumps(spec))
            return self.call("compare",spec=str(p),out=str(self.base/name))
        self.assertTrue(run("pass")["aligned"])
        m = json.loads((self.base/"pass/measurements.json").read_bytes())
        rows = m["bands"]["eye"]
        self.assertGreater(rows[0]["model_minus_art"]["height"],.05)
        self.assertEqual(rows[2]["model_minus_art"]["height"],0)
        self.assertEqual(rows[-1]["unverified"],"occluded")
        spec["art"]["pose_nose"] = [120,130]
        drift = run("drift")
        self.assertEqual(drift["unverified"],5)
        self.assertFalse(drift["aligned"])
        self.assertIn("暂停数值比较", drift["warnings"][0])
        self.assertIn("睁眼", drift["warnings"][1])
        data = json.loads((self.base/"drift/measurements.json").read_bytes())
        self.assertEqual(data["warnings"], drift["warnings"])
        self.assertEqual(data["frame_sha256"], m["frame_sha256"])
        spec["sha256"] = "other"
        with self.assertRaises(InvalidInput):
            run("changed")
