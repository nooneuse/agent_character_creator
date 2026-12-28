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
