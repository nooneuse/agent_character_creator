# SPDX-License-Identifier: Apache-2.0
import unittest
from unittest.mock import patch

from server.services import InvalidInput, expression_reduction as face


class BudgetTests(unittest.TestCase):
    def setUp(self):
        self.info = dict(total=3001, token="v1", missing=[], parts={
            k: dict(before=n, minimum=12+n%2, roles=["aa"], keys=["A"], suggested=k=="lip",
                    reason="", optimized=k=="old") for k, n in [("lip",1001), ("old",1000)]})
        snapshot = dict(total=3001, token="v1", source={}, parts={
            k: dict(eligible=True, triangles=n, protected="形态键")
            for k, n in [("lip",1001), ("old",1000), ("eye",1000)]})
        mock = patch.object(face, "inventory", return_value=(self.info, snapshot))
        mock.start()
        self.addCleanup(mock.stop)

    def test_first_and_manual_are_local(self):
        r = face.prepare(None, None, dict(automatic=True))
        self.assertEqual(r["target"], 801)
        self.assertEqual(r["plan"]["budgets"], dict(lip=801, eye=1000, old=1000))
        self.assertEqual(r["prior"], ["old"])
        r = face.prepare(None, None, dict(token="v1", parts=["lip","old"], target=1501))
        self.assertEqual(r["plan"]["target"], 2501)
        self.assertEqual(r["expected"]["expression"], ["lip/A","old/A","preset/aa"])

    def test_stale_invalid_and_missing(self):
        for opt in [dict(token="v0"),dict(parts=[]),dict(parts=["lip","lip"]),dict(parts=["eye"]),
                    dict(target=10),dict(target=True),dict(target=800),dict(target=1001),dict(path="other")]:
            with self.assertRaises(InvalidInput):
                face.prepare(None, None, dict({"parts":["lip"],"token":"v1","target":801}, **opt))
        self.info["missing"] = ["blink"]
        with self.assertRaises(InvalidInput):
            face.prepare(None, None, dict(automatic=True))
