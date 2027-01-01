# SPDX-License-Identifier: Apache-2.0
import io
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from server import baseline


class BaselineTests(unittest.TestCase):
    def test_missing_pillow_explains_dev_setup(self):
        with patch.dict("sys.modules", {"PIL": None}), patch("sys.argv", ["baseline"]), \
                patch.object(baseline, "python_tests") as tests, redirect_stderr(io.StringIO()) as err:
            self.assertEqual(baseline.main(), 1)
            tests.assert_not_called()
            self.assertIn("Pillow", err.getvalue())
            self.assertIn("pip install -r requirements-dev.txt", err.getvalue())

    def test_removed_or_skipped_case_cannot_be_replaced_by_new_successes(self):
        with patch.object(baseline, "CAPABILITIES", {"示例": ["原有能力"]}), \
                patch.object(baseline.subprocess, "run") as run, redirect_stdout(io.StringIO()):
            run.return_value.returncode = 0
            for suffix in (" # SKIP", " # TODO follow up", " 已改名", ""):
                with self.subTest(suffix=suffix):
                    run.return_value.stdout = f"ok 1 - 新用例\nok 2 - 原有能力{suffix}\n"
                    passed = set()
                    self.assertTrue(baseline.node_tests(passed))
                    self.assertEqual(baseline.check_capabilities(passed), not suffix)
            run.return_value.returncode = 1
            self.assertFalse(baseline.node_tests(set()))
