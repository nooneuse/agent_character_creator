# SPDX-License-Identifier: GPL-3.0-or-later
"""Run with python3 -m unittest blender.tests.test_hair_budget, without Blender."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from blender.hair_budget import estimate_strand, plan_budget, transition_report
from blender.hair_sections import PROFILES, profile_points


class Budget(unittest.TestCase):
    def test_cut_and_compensated_area_at_full_dimensions(self):
        cases = {"fan": (.982, .9895, .981792, 1.010397),
                 "offset": (.973, .967, .971230, 1.032245),
                 "dart": (.9595, .9155, .945954, 1.076878),
                 "slim": (.832, .838, .85, 1.219134),
                 "fine": (.787, .85, .775, 1.158532)}
        for profile, expected in cases.items():
            r = transition_report(profile, width=12, depth=5)
            self.assertAlmostEqual(r["before"]["width"], 12)
            self.assertAlmostEqual(r["before"]["depth"], 5)
            self.assertAlmostEqual(r["preserved"]["width"], 12)
            self.assertAlmostEqual(r["preserved"]["depth"], 5)
            actual = [r["cut"]["ratio"][k] for k in ("width", "depth", "area")]
            for a, b in zip([*actual, r["preserved"]["ratio"]["area"]], expected):
                self.assertAlmostEqual(a, b, places=6)
        self.assertAlmostEqual(transition_report("fine", width=12, depth=5)["before"]["area"], 30)

    def test_slim_chord_uses_actual_aspect_ratio_at_all_three_stages(self):
        report = transition_report("slim", width=12, depth=5)
        for key, expected in (("before", (12.006665, 5.045198, 1.909152)),
                              ("cut", (10.043324, 4.493445, 6.230572)),
                              ("preserved", (12.070288, 5.362556, 6.186309))):
            stage = report[key]
            self.assertEqual(stage["axes"], dict(width="local_width", depth="local_depth"))
            chord = stage["chord"]
            self.assertEqual(chord["axes"], dict(width="edge_chord", depth="ring_span_perpendicular_to_chord"))
            for field, value in zip(("width", "depth", "angle_degrees"), expected):
                self.assertAlmostEqual(chord[field], value, places=6)
        self.assertEqual(set(report["preserved"]["ratio"]), {"width", "depth", "area"})

    def test_chord_uses_flat_edge_midpoints_and_unsigned_angle(self):
        rectangle = [(1, -1), (1, 1), (-1, 1), (-1, -1)]
        for i in range(4):
            chord = transition_report(rectangle[i:]+rectangle[:i], width=12, depth=5)["before"]["chord"]
            self.assertEqual((chord["width"], chord["depth"], chord["angle_degrees"]), (12, 5, 0))
        for sign in (-1, 1):
            ring = [(1, sign), (0, .5), (-1, -sign), (0, -.5)]
            chord = transition_report(ring, width=4, depth=3)["before"]["chord"]
            self.assertAlmostEqual(chord["width"], 5)
            self.assertAlmostEqual(chord["depth"], 1.2)
            self.assertAlmostEqual(chord["angle_degrees"], 36.869898, places=6)

    def test_restores_bounds_before_mirror_without_recentering_a_custom_loop(self):
        custom = [(6, 0), (1, 7), (-4, 0), (-3, -3), (0, -2.8), (3, -3)]
        for name in [*PROFILES, custom]:
            before = profile_points(name)
            final = profile_points(name, transition=True, preserve_size=True)
            self.assertEqual(len(final), len(before)*2)
            for a, b in zip(zip(*before), zip(*final)):
                self.assertAlmostEqual(min(a), min(b))
                self.assertAlmostEqual(max(a), max(b))
            mirrored = profile_points(name, transition=True, preserve_size=True, mirror=True)
            self.assertEqual(mirrored, tuple((-final[-i][0], final[-i][1]) for i in range(len(final))))
            self.assertEqual(profile_points(name, transition=True),
                             profile_points(name, transition=True, preserve_size=False))

    def test_costs_include_caps_subdivision_and_optional_reservations(self):
        self.assertEqual(estimate_strand(2, profile="triangle", levels=0)["triangles"], 8)
        self.assertEqual(estimate_strand(2, form="sheet", levels=2)["triangles"], 128)
        self.assertEqual(estimate_strand(2, profile="bevel", levels=1)["triangles"], 120)
        items = [dict(name="arches", rows=33, levels=0, profile="offset", transition=True, count=2),
                 dict(name="tips", rows=12, levels=0, profile="fine")]
        r = plan_budget(items, reserved=500, target=3000)
        self.assertEqual(r["triangles"], 500+2*1316+68)
        self.assertEqual(r["transition_extra"], 1320)
        self.assertEqual(r["items"][0]["unit"]["extra_row"], 40)
        self.assertEqual(r["remaining"], -200)
        self.assertIsNone(plan_budget(items)["remaining"])
        self.assertEqual(estimate_strand(33, profile="offset", levels=0, transition=True, preserve_size=True),
                         r["items"][0]["unit"])

    def test_reject_invalid_or_ambiguous_inputs(self):
        for args in (dict(rows=1), dict(rows=True), dict(rows=3, levels=4), dict(rows=2, count=0),
                     dict(rows=4, profile="fan", form="sheet"), dict(rows=4, profile="slim", preserve_size=True),
                     dict(rows=2, transition=True), dict(rows=5, profile="fine", preserve_size=1)):
            with self.assertRaises(ValueError):
                plan_budget([args])
        for value in (0, True, float("nan"), float("inf"), 10**400):
            with self.assertRaises(ValueError):
                transition_report("offset", depth=value)
        for size in (1e-200, 1e200):
            with self.assertRaises(ValueError):
                transition_report("fine", width=size, depth=size)
        with self.assertRaises(ValueError):
            plan_budget([dict(rows=10)], reserved=-1)

    def test_readonly_cli(self):
        cmd = [sys.executable, "-m", "blender.hair_budget"]
        self.assertEqual(set(json.loads(subprocess.check_output(cmd))), set(PROFILES))
        sized = [*cmd, "--size", "12", "5"]
        self.assertEqual(json.loads(subprocess.check_output(sized))["slim"],
                         transition_report("slim", width=12, depth=5))
        with tempfile.TemporaryDirectory() as d:
            f = Path(d)/"plan.json"
            source = '{"items":[{"rows":5,"profile":"fine","levels":0}]}'
            f.write_text(source)
            self.assertEqual(json.loads(subprocess.check_output([*cmd, str(f)]))["triangles"], 26)
            self.assertIn(b"--size applies", subprocess.run([*sized, str(f)], capture_output=True).stderr)
            self.assertEqual(f.read_text(), source)
            self.assertEqual(list(f.parent.iterdir()), [f])
