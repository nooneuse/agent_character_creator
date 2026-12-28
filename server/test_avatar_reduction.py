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
