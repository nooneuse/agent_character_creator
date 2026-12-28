# SPDX-License-Identifier: Apache-2.0
import unittest

from server.services.morph_reduction import bindings, samples
from server.services.vrm_diff import Model
from server.test_rework_diff import model


class Poses(unittest.TestCase):
    def test_bindings_not_mesh_names(self):
        source = Model(model())
        self.assertEqual(bindings(source, 5)["presets"], {"blink": {"blink": 1}})
        source.vrm["expressions"]["preset"].clear()
        self.assertFalse(bindings(source, 5))

    def test_transition_mix_and_diagonal(self):
        roles = ["blink", "happy", "aa", "lookLeft", "lookUp"]
        poses = samples(dict(names=roles, presets={k: {k: 1.} for k in roles}))
        self.assertIn((.5, 0, 0, 1, 1), poses["weights"])
        self.assertIn((0, .5, .5, 0, 0), poses["weights"])
        self.assertIn((.25, 0, 0, 0, 0), poses["weights"])
        self.assertEqual(len(poses["labels"]), len(set(poses["weights"])))
