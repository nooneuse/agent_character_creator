# SPDX-License-Identifier: Apache-2.0
import unittest

from server.services.morph_reduction import bindings, samples
from server.services.vrm_diff import Model
from server.test_rework_diff import model


class Poses(unittest.TestCase):
    def test_distinct_materials_must_share_complete_target_table(self):
        source = Model(model())
        primitives = source.doc["meshes"][0]["primitives"]
        primitives.append(dict(primitives[0], material=1))
        self.assertTrue(bindings(source, 5))
        primitives[1] = dict(primitives[0])
        self.assertFalse(bindings(source, 5))
        primitives[1].update(material=1, targets=[])
        self.assertFalse(bindings(source, 5))

    def test_bindings_not_mesh_names(self):
        source = Model(model())
        self.assertEqual(bindings(source, 5)["presets"], {"blink": {"blink": 1}})
        source.vrm["expressions"]["preset"].clear()
        self.assertFalse(bindings(source, 5))

    def test_player_binary_overrides_and_shared_morph_peaks(self):
        # Verified against @pixiv/three-vrm-core 3.7.0, VRMExpressionManager.update().
        names = ["happy", "blink"]
        rules = {"happy": {"overrideBlink":"blend"}, "blink":{"isBinary":True}}
        weights = samples(dict(names=names, presets={k:{k:1.} for k in names}, overrides=rules))["weights"]
        self.assertNotIn((.5,.5), weights)
        self.assertIn((.5,0), weights)
        self.assertIn((0,1), weights)
        self.assertTrue(all(w[1] in (0,1) for w in weights))
        shared = dict(names=["a"], presets={k:{"a":1.} for k in names}, overrides={"happy":{"overrideBlink":"none"}})
        self.assertIn((2.,), samples(shared)["weights"])
        # A modifier on a separate mesh still attenuates a binary blink.
        mapping = dict(names=["lid"], presets={"blink":{"lid":.8}}, overrides=rules)
        self.assertEqual(set(samples(mapping)["weights"]), {(0.,),(1.,),(.8,)})
        # All override amounts use the original mix, even for interacting channels.
        mapping = dict(names=["blink","lookUp"], presets={"blink":{"blink":1.},"lookUp":{"lookUp":1.}},
                       overrides={"blink":{"overrideLookAt":"blend"}, "lookUp":{"overrideBlink":"blend"}})
        self.assertIn((0.,.5), samples(mapping)["weights"])

    def test_transition_mix_and_diagonal(self):
        roles = ["blink", "happy", "aa", "lookLeft", "lookUp"]
        poses = samples(dict(names=roles, presets={k: {k: 1.} for k in roles}))
        self.assertIn((.5, 0, 0, 1, 1), poses["weights"])
        self.assertIn((0, .5, .5, 0, 0), poses["weights"])
        self.assertIn((.25, 0, 0, 0, 0), poses["weights"])
        self.assertIn((1, 1, 0, 0, 0), poses["weights"])
        self.assertIn((0, 1, 1, 0, 0), poses["weights"])
        for mood in ("happy", "relaxed"):
            names = [mood, "blink", "aa"]
            rules = {mood: dict(overrideBlink="block", overrideMouth="blend")}
            mixes = samples(dict(names=names, presets={k:{k:1.} for k in names}, overrides=rules))["weights"]
            self.assertNotIn((1,1,0), mixes)
            self.assertNotIn((1,0,1), mixes)
            self.assertIn((.75,0,.25), mixes)
        self.assertEqual(len(poses["labels"]), len(set(poses["weights"])))


class GuardTests(unittest.TestCase):
    def test_rejects_changed_vertex_and_bind_weight(self):
        import struct
        from server.services.morph_reduction import verify
        source = Model(model())
        self.assertEqual(verify(source, Model(model()), {"cloth"}), {"cloth/blink"})

        def moved(doc, data):
            view = doc["accessors"][doc["meshes"][0]["primitives"][0]["targets"][0]["POSITION"]]
            struct.pack_into("<f", data, doc["bufferViews"][view["bufferView"]]["byteOffset"], .7)

        def rebound(doc, data):
            doc["extensions"]["VRMC_vrm"]["expressions"]["preset"]["blink"]["morphTargetBinds"][0]["weight"] = .9

        from server.services import InvalidInput
        for change in (moved, rebound):
            with self.assertRaises(InvalidInput):
                verify(source, Model(model(change)), {"cloth"})

    def test_opt_in_respects_explicit_protection(self):
        from server.services import avatar_reduction, InvalidInput
        snapshot = dict(token="x", total=100, source={}, parts={
            "lid": dict(eligible=True, protected="形态键", triangles=100)})
        with self.assertRaises(InvalidInput):
            avatar_reduction.resolve(snapshot, dict(brief=dict(target=80)))
        brief = dict(target=80, morphs=["lid"])
        self.assertEqual(avatar_reduction.resolve(snapshot, dict(brief=brief))["budgets"], {"lid": 80})
        for limits in [dict(locked=["lid"]), dict(editable=[]), dict(morphs=["lid", "lid"])]:
            with self.assertRaises(InvalidInput):
                avatar_reduction.resolve(snapshot, dict(brief=dict(brief, **limits)))
