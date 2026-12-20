# SPDX-License-Identifier: GPL-3.0-or-later
"""Blender -b --factory-startup --python-exit-code 1 --python blender/tests/test_regional_weights.py"""

import sys
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from mathutils import Vector

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
from blender import regional_weights as rw
from blender.rig_and_weight import build_parser


def skeleton():
    j = {name: np.array([0., 0., z]) for name, z in zip(rw.CORE, [1, 1.1, 1.2, 1.3, 1.5, 1.6])}
    for side, sign in zip(rw.SIDES, (1, -1)):
        for key, z in zip(rw.LEG, [1, .6, .1, .04]):
            j[side + key] = np.array([sign * .08, -.1 if key == 'Toes' else 0., z])
        for key, x in zip(rw.ARM, [.03, .14, .33, .55]):
            j[side + key] = np.array([sign * x, 0., 1.4])
    return j


class RegionalTests(unittest.TestCase):
    def test_default_still_legacy(self):
        args = build_parser().parse_args('transfer --character-blend a --rig-fbx b --rig-meta-json c '
                                         '--donor-blend d --out-blend e'.split())
        self.assertEqual(args.weight_method, 'legacy')

    def test_identity_and_leg_translation(self):
        b = skeleton()
        p = np.array([[.08, .01, .31], [.064, -.04, .79]])
        q = rw._leg_coordinates(p, b, b, 'left', None, None)
        np.testing.assert_allclose(q, p)
        a = skeleton()
        for bone in rw.LEG:
            a['left' + bone][0] += .015
        np.testing.assert_allclose(rw._leg_coordinates(p + [.015, 0., 0.], a, b, 'left', None, None), p)

    def test_sole_length_and_ankle_height(self):
        a, b = skeleton(), skeleton()
        a['leftFoot'][2] = .14
        p = np.array([[.08, -.2, 0], [.08, -.05, .14]])
        q = rw._leg_coordinates(p, a, b, 'left', (-.2, .1, 0), (-.1, .05, 0))
        np.testing.assert_allclose(q[:, 1:], [[-.1, 0], [-.025, .1]])

    def test_inner_thigh_does_not_switch_sides(self):
        points = np.array([[.09, 0, .6]] * 20 + [[-.01, 0, .6]])
        mirror = points * [-1., 1., 1.]
        both = np.vstack([points, mirror])
        mask = rw._leg_sides([points, mirror, both], [True] * 3, skeleton())
        self.assertTrue(mask[:21].all())
        self.assertFalse(mask[21:42].any())
        np.testing.assert_equal(mask[42:], both[:, 0] >= 0)

    def test_sampling_mask_and_small_regions(self):
        mapper = rw.RegionalTransfer.__new__(rw.RegionalTransfer)
        mapper.points = np.array([[0., 0., 0.], [.1, 0., 0.]])
        mapper.weights = np.zeros((2, len(rw.NAMES)))
        mapper.weights[0, rw.NAMES.index('rightFoot')] = 1
        mapper.weights[1, rw.NAMES.index('leftFoot')] = 1
        w = mapper._query(mapper.points, np.array([False, True]), ['leftFoot'], .4)
        np.testing.assert_equal(w[:, rw.NAMES.index('leftFoot')], 1)
        with self.assertRaises(ValueError):
            mapper._query(mapper.points, np.array([True, False]), ['leftFoot'], .4)

    def test_separate_thigh_follows_leg_while_joined_hem_blends(self):
        class Piece(dict):
            def __init__(self, name, points):
                super().__init__(acc_texture_group="lower_body")
                self.name = name
                self.points = np.array(points)

        mapper = rw.RegionalTransfer.__new__(rw.RegionalTransfer)
        mapper.source = mapper.target = skeleton()
        mapper.report = {"regions": {}, "foot_extent": {}}
        mapper.lower = np.empty((0, 3))
        mapper.points = np.array([[.08, 0., .85], [-.08, 0., .85], [0., 0., 1.1]])
        mapper.weights = np.zeros((3, len(rw.NAMES)))
        for i, bone in enumerate(('leftUpperLeg', 'rightUpperLeg', 'spine')):
            mapper.weights[i, rw.NAMES.index(bone)] = 1
        thigh = Piece("thigh", [[.08, 0., .85]] * 20 + [[-.001, 0., .85]])
        hem = Piece("hem", [[x, 0., .85] for x in (-.1, -.001, .001, .1)])
        with patch.object(rw, "_points", lambda o: o.points):
            mapper.prepare([thigh, hem], {s: [] for s in rw.SIDES})
        left, right = [rw.NAMES.index(side + 'UpperLeg') for side in rw.SIDES]
        self.assertGreater(mapper.results['thigh'][-1, left], .8)
        self.assertEqual(mapper.results['thigh'][-1, right], 0)
        self.assertGreater(mapper.results['hem'][1, left], .35)
        self.assertGreater(mapper.results['hem'][1, right], .35)

    def test_hip_fit_respects_edits_and_requires_both_sides(self):
        j = skeleton()
        bones = {n: (Vector(p), Vector(p + [0, 0, .1])) for n, p in j.items()}
        rear = np.array([[x, .1, 1.] for x in [-.08, .08] for _ in range(15)])
        donor = (j, rear, None)
        surface = rear - [0, 0, .04]
        for p, edited in [(surface[:15], []), (surface, ['rightUpperLeg'])]:
            self.assertIs(rw.fit_hips(bones, p, donor, edited)[0], bones)
        fitted, report = rw.fit_hips(bones, surface, donor, [])
        self.assertEqual(report['state'], 'estimated')
        self.assertAlmostEqual(fitted['leftUpperLeg'][0].z, .96, places=5)
        self.assertEqual(fitted['leftLowerLeg'], bones['leftLowerLeg'])
        self.assertEqual(bones['leftUpperLeg'][0].z, 1)

    def test_scale_and_arm_rotation(self):
        a, b = skeleton(), skeleton()
        v = b['leftLowerArm'] - b['leftUpperArm']
        a['leftLowerArm'] = a['leftUpperArm'] + [0, 0, -2 * np.linalg.norm(v)]
        result = rw._arm_coordinates(np.array([a['leftLowerArm']]), a, b, 'left')
        np.testing.assert_allclose(result[0], b['leftLowerArm'], atol=1e-6)

    def test_invalid_pose_fails(self):
        j = skeleton()
        j['leftLowerLeg'] = j['leftUpperLeg']
        with self.assertRaisesRegex(ValueError, 'nonzero'):
            rw._validate(j)

    def test_seam_stays_normalized(self):
        p = np.array([[.1, 0, 1], [.1, 0, 1], [.1, 0, 1.2]])
        w = rw._smooth_socket(p, np.eye(3), .25, np.array([0, 0, .8]))
        np.testing.assert_allclose(w[0], w[1])
        np.testing.assert_allclose(w.sum(1), 1)


if __name__ == '__main__':
    if not unittest.main(argv=[__file__], exit=False).result.wasSuccessful():
        sys.exit(1)
