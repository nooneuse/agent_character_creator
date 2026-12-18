# SPDX-License-Identifier: GPL-3.0-or-later
import json
import struct
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender.texture_polish import base_color


def glb(shared=False):
    pbr = dict(baseColorTexture=dict(index=0))
    if shared:
        pbr["metallicRoughnessTexture"] = dict(index=0)
    doc = dict(asset=dict(version="2.0"), buffers=[dict(byteLength=12)],
               bufferViews=[dict(buffer=0, byteLength=4), dict(buffer=0, byteOffset=4, byteLength=3),
                            dict(buffer=0, byteOffset=8, byteLength=4)],
               images=[dict(bufferView=1, mimeType="image/jpeg")],
               materials=[dict(pbrMetallicRoughness=pbr)], textures=[dict(source=0)],
               accessors=[dict(bufferView=0), dict(bufferView=2)])
    body = json.dumps(doc).encode()
    body += b" "*(-len(body) % 4)
    return (struct.pack("<4sIII4s", b"glTF", 2, 40+len(body), len(body), b"JSON")
            + body + struct.pack("<I4s", 12, b"BIN\0") + b"meshjpg\0norm")


class ImageTests(unittest.TestCase):
    def test_only_image_changes_and_next_view_stays_aligned(self):
        original, replace = base_color(glb())
        self.assertEqual(original, b"jpg")
        edited = replace(b"new-image")
        self.assertEqual(base_color(edited)[0], b"new-image")
        size = struct.unpack_from("<I", edited, 12)[0]
        doc = json.loads(edited[20:20+size])
        self.assertEqual(doc["bufferViews"][2]["byteOffset"], 16)
        self.assertEqual(edited[28+size:], b"meshnew-image\0\0\0norm")
        self.assertEqual(doc["images"][0]["mimeType"], "image/png")

    def test_shared_material_channel_refused(self):
        with self.assertRaises(ValueError):
            base_color(glb(True))


if __name__ == "__main__":
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        raise RuntimeError("Failed texture polish tests")
