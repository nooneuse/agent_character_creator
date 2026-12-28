# SPDX-License-Identifier: Apache-2.0
import hashlib
import json
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest.mock import Mock, patch

from server.project_store import ProjectStore, RevisionConflictError
from server.release_service import preview_textures, run_release_export, validate_release_meta
from server.release_textures import _payload, _read, optimize, validate_options
from server.services import InvalidInput, StaleRevision


def png(n=32, alpha=False):
    def chunk(key, data):
        return struct.pack(">I", len(data)) + key + data + struct.pack(">I", zlib.crc32(key + data))

    header = struct.pack(">IIBBBBB", n, n, 8, 6 if alpha else 2, 0, 0, 0)
    pixels = bytes(n * (1 + n * (4 if alpha else 3)))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
            + chunk(b"IDAT", zlib.compress(pixels, 0)) + chunk(b"IEND", b""))


def model(path, materials, images, *, thumb=None, accessor=0):
    data, views = bytearray(), []
    for part in [b"mesh", *images]:
        views.append(dict(buffer=0, byteOffset=len(data), byteLength=len(part)))
        data.extend(part)
        data.extend(bytes(-len(data) % 4))
    doc = dict(asset={"version": "2.0"}, buffers=[{"byteLength": len(data)}],
               bufferViews=views, accessors=[dict(bufferView=accessor)], materials=materials,
               textures=[dict(source=i) for i in range(len(images))],
               images=[dict(bufferView=i + 1, mimeType="image/png") for i in range(len(images))],
               extensions=dict(VRMC_vrm=dict(meta=dict(thumbnailImage=thumb))))
    meta = json.dumps(doc).encode()
    meta += b" " * (-len(meta) % 4)
    path.write_bytes(struct.pack("<4sIII4s", b"glTF", 2, 28 + len(meta) + len(data), len(meta), b"JSON")
                     + meta + struct.pack("<I4s", len(data), b"BIN\0") + data)


def color(name, index):
    return dict(name="acc_mat_" + name, pbrMetallicRoughness=dict(baseColorTexture=dict(index=index)))


class TextureTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.src = self.root / "exports/avatar_preview.vrm"
        self.dst = self.root / "work/candidate.vrm"

    def test_options_and_backward_compatibility(self):
        meta = dict(name="Test", authors=["test"])
        self.assertNotIn("texture_compression", validate_release_meta(meta))
        for rule in [None, [], {"mode": "invalid"}, {"mode": "compact", "regions": {}},
                     {"mode": "custom", "regions": {"typo": {}}},
                     *[dict(mode="custom", regions=dict(head=r)) for r in [
                         dict(max_size=True), dict(max_size=9999), dict(jpeg_quality=65), dict(typo=1)]]]:
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                validate_options(rule)

    def test_lossless_duplicate_and_geometry(self):
        model(self.src, [color("hair", 0), color("upper_body", 1)], [png(), png()])
        before = self.src.read_bytes()
        optimize(self.src, self.dst, {"mode": "original"}, self.fail)
        self.assertEqual(before, self.dst.read_bytes())
        report = optimize(self.src, self.dst, {"mode": "lossless"}, self.fail)
        self.assertEqual((report["duplicates"], report["resized"]), (1, 0))
        self.assertEqual(report["after_bytes"], self.dst.stat().st_size)
        self.assertLess(self.dst.stat().st_size, len(before))
        original, _ = _read(self.src)
        doc, buf = _read(self.dst)
        self.assertEqual(before, self.src.read_bytes())
        for key in ("materials", "images", "textures", "accessors", "extensions"):
            self.assertEqual(original[key], doc[key])
        mesh, left, right = doc["bufferViews"]
        self.assertEqual(_payload(buf, mesh), b"mesh")
        self.assertEqual(left, right)
        self.assertEqual(left["byteOffset"] % 4, 0)
        self.assertEqual(zlib.decompress(bytes(_payload(buf, left))[41:-16]), bytes(32 * 97))

    def test_head_data_transparent_thumbnail_and_unknown(self):
        mats = [color("head__head", 0), color("upper_body", 1), color("hair", 2),
                dict(color("upper_body", 3), alphaMode="MASK"), color("hair", 4),
                color("accessories", 5), color("unclassified", 6)]
        mats[2]["normalTexture"] = {"index": 2}
        model(self.src, mats, [png(), png(), png(31), png(30), png(29, True), png(28), png(27)], thumb=5)
        optimize(self.src, self.dst, dict(mode="compact"), Mock(side_effect=AssertionError))
        doc, buf = _read(self.dst)
        self.assertEqual(_payload(buf, doc["bufferViews"][6]), png(28))

    def test_eye_detail_protected_even_when_head_is_custom(self):
        model(self.src, [color("head__iris", 0)], [png(600)])
        options = dict(mode="custom", regions=dict(head=dict(max_size=512, jpeg_quality=75)))
        report = optimize(self.src, self.dst, options, Mock(side_effect=AssertionError))
        self.assertEqual(report["images"][0]["protected"], "eyes")

    def test_custom_shared_mtoon_uses_strictest_rule(self):
        mats = [color("upper_body__upper_skin", 0),
                dict(name="acc_mat_hair__hair", extensions=dict(VRMC_materials_mtoon=dict(
                    shadeMultiplyTexture=dict(index=1))))]
        model(self.src, mats, [png(600), png(600)])
        encoder = Mock(return_value=(png(512), "image/png", [600, 600], [512, 512]))
        rule = dict(mode="custom", regions=dict(upper_body=dict(max_size=512, jpeg_quality=80),
                                               hair=dict(max_size=1024)))
        optimize(self.src, self.dst, rule, encoder)
        encoder.assert_not_called()
        rule["regions"]["hair"]["max_size"] = 512
        report = optimize(self.src, self.dst, rule, encoder)
        encoder.assert_called_once_with(png(600), "image/png", 512, 0)
        self.assertEqual(report["resized"], 1)

    def test_compact_rewrites_image_mime_and_keeps_indices(self):
        model(self.src, [color("lower_body", 0)], [png()])
        encode = Mock(return_value=(b"jpeg", "image/jpeg", [32, 32], [32, 32]))
        optimize(self.src, self.src, dict(mode="compact"), encode)
        encode.assert_called_once_with(png(), "image/png", 1024, 90)
        doc, bin = _read(self.src)
        self.assertEqual(doc["images"], [dict(bufferView=1, mimeType="image/jpeg")])
        self.assertEqual(_payload(bin, doc["bufferViews"][1]), b"jpeg")

    def test_shared_geometry_refused_before_replacing_source(self):
        model(self.src, [], [png()], accessor=1)
        old = self.src.read_bytes()
        with self.assertRaises(ValueError):
            optimize(self.src, self.src, dict(mode="lossless"), self.fail)
        self.assertEqual(old, self.src.read_bytes())

    def test_trial_is_revision_checked_and_comparison_is_content_bound(self):
        self.src.write_bytes(b"preview")
        body = dict(action="preview", expected_revision=1, texture_compression=dict(mode="lossless"))
        def run(cmd, **kw):
            Path(cmd[-3]).write_bytes(b"candidate")
            Path(cmd[-1]).write_text("{}")
            return Mock(returncode=0)

        with patch("server.release_service.subprocess.run", side_effect=run) as worker:
            with self.assertRaises(StaleRevision):
                preview_textures(self.store, "demo", dict(body, expected_revision=2))
            worker.assert_not_called()
            trial = preview_textures(self.store, "demo", body, blender_bin=str(self.src))
        inspect = dict(action="inspect", expected_revision=1, profile="lossless")
        check = preview_textures(self.store, "demo", inspect)
        self.assertEqual(check["static_comparison"], trial["static_comparison"])
        self.assertEqual(self.store.get_project("demo")["revision"], 1)
        self.src.write_bytes(b"new preview")
        with self.assertRaisesRegex(InvalidInput, "重新试压"):
            preview_textures(self.store, "demo", inspect)
        with self.assertRaises(InvalidInput):
            preview_textures(self.store, "demo", dict(inspect, profile="../escape"))

    def test_late_revision_conflict_preserves_old_release(self):
        def fake_export(blender, src, meta, vrm, blend, thumb, check, manifest, bundle):
            artifacts = {}
            for path in (vrm, blend, thumb, bundle):
                path.write_bytes(b"new")
                artifacts[path.name] = dict(bytes=3, sha256=hashlib.sha256(b"new").hexdigest())
            check.write_text("{}")
            manifest.write_text(json.dumps(dict(artifacts=artifacts)))
            self.store.register_asset("demo", "export_test", self.src, expected_revision=1)
        (self.root / "work/character_vrm_ready.blend").write_bytes(b"scene")
        old = self.root / "exports/avatar.vrm"
        old.write_bytes(b"previous")
        self.src.write_bytes(b"preview")
        with patch("server.release_service._export", side_effect=fake_export), self.assertRaises(RevisionConflictError):
            run_release_export(self.store, "demo", dict(name="Test", authors=["test"]),
                               expected_revision=1, blender_bin=str(old))
        self.assertEqual(old.read_bytes(), b"previous")
        self.assertFalse((self.root / "work/release_meta.json").exists())
