# SPDX-License-Identifier: Apache-2.0
"""Small self-contained skins with deliberately shuffled joint palettes."""

import base64
import json
import os
import struct
import tempfile
import unittest
from pathlib import Path

from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision
from server.services.skirt_weights import analyze, inspect_skirt, save_dynamics


def fixture(tag=True, chain="Skirt_B", invalid_joint=False, active=5):
    binary = bytearray()
    accessors, views = [], []

    def add(fmt, rows, shape, dtype, normalized=False):
        start = len(binary)
        for row in rows:
            binary.extend(struct.pack("<" + fmt, *row))
        views.append(dict(buffer=0, byteOffset=start, byteLength=len(binary) - start,
                          byteStride=struct.calcsize("<" + fmt)))
        accessors.append(dict(bufferView=len(views) - 1, count=len(rows), type=shape,
                              componentType=dtype, normalized=normalized))
        return len(accessors) - 1

    # Vertex 1 is unused. Vertex 2 has 60% left + 20% right leg split across sets.
    attrs = dict(
        POSITION=add("3f4x", [(0, 0, 0), (0, 18, 0), (1, 1, 0), (0, 2, 0)], "VEC3", 5126),
        JOINTS_0=add("4B", [(0, 0, 0, 0), (2, 0, 0, 0), (9 if invalid_joint else 2, 1, 0, 0),
                            (3, 0, 0, 0)], "VEC4", 5121),
        WEIGHTS_0=add("4B", [(255, 0, 0, 0), (255, 0, 0, 0), (153, 51, 0, 0), (255, 0, 0, 0)],
                      "VEC4", 5121, True),
        JOINTS_1=add("4H", [(4, 0, 0, 0)] * 4, "VEC4", 5123),
        WEIGHTS_1=add("4f", [(0, 0, 0, 0), (0, 0, 0, 0), (.2, 0, 0, 0), (0, 0, 0, 0)], "VEC4", 5126),
    )
    indices = add("H", [(0,), (2,), (3,)], "SCALAR", 5123)
    binary.extend(b"\0\0")
    nodes = [dict(name=f"bone_{i}") for i in range(5)]
    nodes += [dict(name="cloth", skin=0, mesh=0, extras={"acc_physics_group": "swing_skirt"} if tag else {}),
              dict(name="trim", skin=1, mesh=0)]
    human = {"hips": {"node": 2}, "leftUpperLeg": {"node": 0}, "rightLowerLeg": {"node": 4}}
    nodes.append(dict(children=[active]))
    doc = dict(nodes=nodes, scenes=[dict(nodes=[7]), dict(nodes=[5, 6])], scene=1 if active == 5 else 0,
               skins=[{"joints": [2, 1, 0, 3, 4]}, {"joints": [2, 2, 2, 2, 2]}],
               meshes=[{"primitives": [dict(attributes=attrs, indices=indices)]}],
               bufferViews=views, accessors=accessors, buffers=[dict(byteLength=len(binary))],
               extensions={"VRMC_vrm": {"humanoid": {"humanBones": human}},
                           "VRMC_springBone": {"springs": [{"name": chain, "joints": [{"node": 3}]}]}})
    data = json.dumps(doc).encode()
    data += b" " * (-len(data) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, len(data) + len(binary) + 28, len(data), b"JSON") +
            data + struct.pack("<I4s", len(binary), b"BIN\0") + binary)


class TestSkirtWeights(unittest.TestCase):
    def test_palette_stride_normalization_extra_sets_and_peak_location(self):
        out = analyze(fixture(), with_geometry=True)
        report = out["report"]
        self.assertEqual(len(report["parts"]), 1)
        self.assertEqual(out["geometry"][0]["indices"], [0, 1, 2])
        self.assertEqual([r["vertices"] for r in report["regions"]], [1, 1, 1])
        total = report["total"]
        self.assertEqual(total["vertices"], 3)
        self.assertEqual(total["non_unit"], 0)
        cats = total["categories"]
        self.assertAlmostEqual(cats["legs"]["peak"], 0.8)
        self.assertAlmostEqual(cats["legs"]["mean"], 0.8 / 3)
        self.assertEqual(cats["legs"]["count"], 1)
        self.assertEqual(cats["legs"]["location"], dict(node=5, primitive=0, vertex=2, position=(1, 1, 0)))
        self.assertEqual(cats["skirt"]["peak"], 1)
        self.assertEqual(report["bones"][3]["chains"], ["Skirt_B"])

    def test_tag_and_chain_are_independent_and_manual_selection_uses_own_skin(self):
        self.assertFalse(analyze(fixture(tag=False))["report"]["parts"][0]["tagged"])
        report = analyze(fixture(chain="Cape"))["report"]
        self.assertFalse(report["parts"][0]["influenced"])
        self.assertEqual(report["total"]["categories"]["skirt"]["count"], 0)
        empty = analyze(fixture(tag=False, chain="Cape"))["report"]
        self.assertFalse(empty["parts"])
        self.assertTrue(empty["warnings"])
        manual = analyze(fixture(), extra_node=6)["report"]["parts"][1]
        self.assertAlmostEqual(manual["categories"]["hips"]["mean"], 1)
        self.assertEqual(manual["categories"]["legs"]["peak"], 0)

    def test_default_scene_excludes_unreferenced_skirt(self):
        result = analyze(fixture(active=6))
        self.assertEqual([p["node"] for p in result["candidates"]], [6])
        self.assertFalse(result["report"]["parts"])

    def test_invalid_skin_and_unknown_node(self):
        with self.assertRaises(InvalidInput):
            analyze(fixture(invalid_joint=True))
        with self.assertRaises(InvalidInput):
            analyze(fixture(), extra_node=0)

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(Path(tmp.name))
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.file = self.root / "exports/avatar_preview.vrm"
        self.file.write_bytes(fixture())

    def check(self, **fields):
        return inspect_skirt(self.store, "demo", {"expected_revision": 1, **fields})

    def test_report_tracks_studio_file_selection_and_stale_revision(self):
        final = self.file.with_name("avatar.vrm")
        final.write_bytes(fixture(chain="Cape"))
        os.utime(final, ns=(self.file.stat().st_mtime_ns,) * 2)
        self.assertEqual(self.check()["report"]["source"], "exports/avatar.vrm")
        with self.assertRaises(StaleRevision):
            self.check(expected_revision=0)
        with self.assertRaises(InvalidInput):
            self.check(expected_revision=None)
        final.write_bytes(b"bad")
        with self.assertRaises(InvalidInput):
            self.check()

    def test_explicit_preview_does_not_fall_back_to_latest(self):
        from server.http_api.project_views import build_files_payload
        with self.assertRaises(InvalidInput):
            self.check(preview_source="release")
        self.file.with_name("avatar.vrm").write_bytes(fixture(chain="Cape"))
        files = build_files_payload(self.root, "demo", {})
        for key, field in [("release", "release_vrm"), ("master", "vrm_master")]:
            report = self.check(preview_source=key)["report"]
            self.assertEqual(files[field], "/api/projects/demo/files/" + report["source"])
        with self.assertRaises(InvalidInput):
            self.check(preview_source="../other")

    def test_bundle_binds_to_bytes_and_never_overwrites(self):
        png = "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="
        args = dict(png=png, sha256=self.check()["report"]["sha256"], view={"mode": "legs"})
        with self.assertRaises(InvalidInput):
            self.check(**{**args, "view": {"mode": "legs", "isolated_node": 6}})
        first, second = self.check(**args), self.check(**args)
        self.assertNotEqual(first["directory"], second["directory"])
        dest = self.root / first["directory"]
        self.assertIn(str(dest.resolve()), first["agent_instruction"])
        self.assertIn("docs/skirt-weights.md", first["agent_instruction"])
        self.assertEqual((dest / "weights.png").read_bytes(), base64.b64decode(png))
        self.assertEqual(json.loads((dest / "report.json").read_text())["view"], args["view"])
        self.file.write_bytes(fixture(chain="Cape"))
        with self.assertRaises(InvalidInput):
            self.check(**args)
        self.assertEqual(len(list(dest.parent.iterdir())), 2)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_dynamics_bundle_snapshot_validation_and_source_change(self):
        report = dict(action="walk", fps=60, end=184, sha256=self.check()["report"]["sha256"],
                      view={"frames": [98, 119, 141, 163]}, chains=[])
        body = dict(expected_revision=1, report=report,
                    png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII=")

        def save(**overrides):
            return save_dynamics(self.store, "demo", {**body, **overrides})

        with self.assertRaises(StaleRevision):
            save(expected_revision=0)
        for override in [dict(expected_revision=None), dict(png="broken"), dict(report=None),
                         dict(report=dict(report, view={"frames": [0, 2, 3, 185]}))]:
            with self.assertRaises(InvalidInput):
                save(**override)
        first, second = save(), save()
        self.assertNotEqual(first["directory"], second["directory"])
        dest = self.root / first["directory"]
        self.assertIn(str(dest.resolve()), first["agent_instruction"])
        self.assertIn("docs/skirt-dynamics.md", first["agent_instruction"])
        self.assertEqual((dest / "frames.png").read_bytes(), base64.b64decode(body["png"]))
        archived = json.loads((dest / "report.json").read_text())
        self.assertEqual(archived["view"], report["view"])
        self.assertEqual(archived["source"], "exports/avatar_preview.vrm")
        self.assertEqual(archived["origin"], "studio-playback")
        self.file.write_bytes(fixture(chain="Cape"))
        with self.assertRaises(InvalidInput):
            save()
        self.assertEqual(len(list(dest.parent.iterdir())), 2)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_library_review_preserves_view_and_checks_length(self):
        report = dict(action="pickup", fps=60, end=299, sha256=self.check()["report"]["sha256"],
                      view={"frames": [86, 122, 168, 212], "region": "hips"}, chains=[])

        def save(**updates):
            return save_dynamics(self.store, "demo", dict(
                expected_revision=1, report={**report, **updates},
                png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="))

        result = save()
        self.assertIn("docs/motion-library.md", result["agent_instruction"])
        doc = json.loads((self.root / result["directory"] / "report.json").read_text())
        self.assertEqual(doc["view"], report["view"])
        right = save(action="recoverRight", end=120, view={"frames": [36, 47, 54, 90]})
        self.assertEqual(json.loads((self.root / right["directory"] / "report.json").read_text())["action"],
                         "recoverRight")
        for change in [dict(action="unknown"), dict(action="run"), dict(end=300)]:
            with self.assertRaises(InvalidInput):
                save(**change)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_strain_bundle_requires_complete_motion_and_consistent_counts(self):
        frame = dict(count=2, above=1, worst=dict(id="2:0", a=0, b=1, ratio=2, restMm=3, currentMm=6))
        data = dict(side="left", focus="palm", baseline="bind", physics=False,
                    radiusMm=130, minMm=1.2, frames=[frame] * 121)
        report = dict(action="grasp", fps=60, end=120, sha256=self.check()["report"]["sha256"],
                      view={"frames": [0, 30, 65, 100]}, chains=[], strain=data)

        def save(**updates):
            return save_dynamics(self.store, "demo", dict(
                expected_revision=1, report={**report, **updates},
                png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="))

        for update in [dict(action="walk"), dict(action="raise"), dict(attachment={}), dict(strain=None)]:
            with self.assertRaises(InvalidInput):
                save(**update)
        for update in [dict(side="both"), dict(physics=True), dict(baseline="F0"), dict(frames=[frame]),
                       dict(frames=[dict(frame, above=3)] * 121), dict(frames=[dict(frame, count=-1)] * 121)]:
            with self.assertRaises(InvalidInput):
                save(strain=dict(data, **update))
        result = save()
        self.assertIn("docs/deformation.md", result["agent_instruction"])
        doc = json.loads((self.root / result["directory"] / "report.json").read_text())
        self.assertEqual(doc["strain"], data)
        with self.assertRaises(InvalidInput):
            save(action="reach", end=299)
        instruction = save(action="reach", end=299, strain=dict(data, frames=[frame] * 300))["agent_instruction"]
        self.assertIn("docs/motion-library.md", instruction)
        self.assertIn("docs/deformation.md", instruction)
        self.assertEqual(self.store.get_project("demo")["revision"], 1)

    def test_attachment_bundle_keeps_anchors_and_rejects_invalid_pair(self):
        a = dict(node=5, primitive=0, vertex=2)
        b = dict(node=6, primitive=0, face=[0, 1, 2], barycentric=[0.1, 0.2, 0.7])
        track = dict(frames=[dict(gapMm=1, driftMm=0)] * 4)
        data = dict(intent="swing", a=a, b=b, on=track, off=track)
        report = dict(action="walk", fps=60, end=3, sha256=self.check()["report"]["sha256"],
                      view={"frames": [0, 1, 2, 3]}, chains=[])

        def save(**updates):
            return save_dynamics(self.store, "demo", dict(
                expected_revision=1, report=dict(report, attachment={**data, **updates}),
                png="iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAQAAAC1HAwCAAAAC0lEQVR42mP8/x8AAwMCAO+jRZkAAAAASUVORK5CYII="))

        for override in [dict(b=a), dict(a=None), dict(intent="invalid"), dict(on=dict(frames=[])),
                         dict(b=dict(b, barycentric=[0, 0, 0])), dict(b=dict(b, face=[0, 1, -1]))]:
            with self.assertRaises(InvalidInput):
                save(**override)
        result = save()
        self.assertIn("饰品跟随", result["agent_instruction"])
        self.assertIn("docs/attachment-tracking.md", result["agent_instruction"])
        doc = json.loads((self.root / result["directory"] / "report.json").read_text())
        self.assertEqual(doc["attachment"], data)
        tip = dict(c=dict(a, vertex=9), on=track, off=track)
        result = save(tip=tip)
        doc = json.loads((self.root / result["directory"] / "report.json").read_text())
        self.assertEqual(doc["attachment"]["tip"], tip)
        for invalid in [dict(tip, c=a), dict(tip, on=dict(frames=[])), None]:
            with self.assertRaises(InvalidInput):
                save(tip=invalid)
        self.assertIn("接缝", save(intent="seam")["agent_instruction"])
        self.assertIn("饰品跟随", save(b=dict(a, vertex=1))["agent_instruction"])
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
