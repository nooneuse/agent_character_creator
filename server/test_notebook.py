# SPDX-License-Identifier: Apache-2.0
import json
import subprocess
import sys
import tempfile
import unittest

from mcp.history_stdio import dispatch
from server.project_store import ProjectStore
from server.services import InvalidInput, StaleRevision, impact, notebook


class NotebookTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.store = ProjectStore(tmp.name)
        self.project = self.store.create_project("demo")
        self.root = self.store.project_dir("demo")
        self.note = dict(subject="虹膜", goal="下缘圆顺", method="调整 UV", check="换眼片后再看", evidence="work/iris.png")

    def call(self, action, **args):
        return notebook.execute(self.store, "demo", dict(action=action, expected_revision=1, **args))

    def test_defaults_archive_restore_and_project_isolation(self):
        self.assertEqual(self.call("list")["entries"], [])
        self.assertFalse((self.root / ".history").exists())
        key = self.call("add", stage="proportion", note=self.note)["entry"]
        self.assertEqual(self.call("list", stage="expressions")["entries"][0]["id"], key)
        self.assertEqual(self.call("list", stage="refs")["entries"], [])
        self.store.create_project("second")
        self.assertNotIn("虹膜", notebook.brief(self.store, "second", "rig"))
        self.call("archive", entry=key)
        self.assertTrue(self.call("list")["entries"][0]["archived"])
        self.assertEqual(self.call("list", stage="expressions")["entries"], [])
        self.assertEqual(notebook.brief(self.store, "demo", "rig"), "")
        with self.assertRaises(InvalidInput):
            self.call("archive", entry=key)
        self.call("restore", entry=key)
        self.assertIn("下缘圆顺", notebook.brief(self.store, "demo", "rig"))
        self.assertEqual(self.store.get_project("demo"), self.project)
        self.assertIsNone(impact.execute(self.store, "demo", dict(action="status", expected_revision=1))["last_build"])

    def test_no_writes_on_bad_input_or_stale_revision(self):
        for note in [None, {}, dict(subject="x"), dict(self.note, check="x"*241), dict(self.note, extra=1),
                     dict(self.note, targets=[]), dict(self.note, targets=["eyes"]), dict(self.note, targets="rig")]:
            with self.assertRaises(InvalidInput):
                self.call("add", stage="rig", note=note)
        with self.assertRaises(StaleRevision):
            notebook.execute(self.store, "demo", dict(action="add", expected_revision=0, stage="rig", note=self.note))
        self.assertFalse((self.root / ".history").exists())

    def test_brief_is_bounded_and_favors_explicit_notes(self):
        for i in range(12):
            self.call("add", stage="rig", note=dict(self.note, subject=f"笔记{i}", goal="a"*240, check="b"*240, method="c"*240, evidence="d"*240))
        impact._append(self.root, impact._records(self.root), self.project, "rework", {},
                       changes={"rig": []}, goal="旧目标"*60, workspace="a"*32)
        text = notebook.brief(self.store, "demo", "expressions")
        self.assertLess(len(text), 1200)
        self.assertIn("条未摘录", text)
        self.assertIn("笔记11", text)
        self.assertNotIn("笔记0", text)
        self.assertNotIn("旧目标", text)
        listing = self.call("list")
        self.assertEqual(len(listing["entries"]), 13)
        self.assertEqual(len(listing["excerpts"]["expressions"]), text.count("- rev "))

    def test_short_early_fix_survives_subsequent_promotions(self):
        events = []
        for i in range(10):
            event = impact._append(self.root, events, self.project, "rework", {}, changes={"proportion": []},
                                   goal="虹膜下缘" if i == 0 else "发丝精修", workspace=f"{i:032x}")
            events.append(event)
        self.assertIn("虹膜下缘", notebook.brief(self.store, "demo", "expressions"))

    def test_old_workspace_needs_accepted_matching_revision(self):
        from server.services import rework
        key = "b"*32
        folder = self.root / ".rework" / key
        folder.mkdir(parents=True)
        task = dict(workspace=key, project="demo", revision=1, stage="rig", goal="肩袖")
        impact._append(self.root, [], self.project, "rework", {}, changes={"rig": ["scene"]}, workspace=key)
        for status, rev in [("open", 1), ("discarded", 1), ("accepted", 2), ("accepted", 1)]:
            rework._save(folder, dict(task, status=status, revision=rev))
            text = notebook.brief(self.store, "demo", "expressions")
            self.assertEqual("肩袖" in text, (status, rev) == ("accepted", 1))
        self.assertIn("仅原任务目标", text)
        (folder / "task.json").write_text("{}")
        self.assertEqual(self.call("list")["entries"][0]["original_goal"], "")

    def test_ledger_tampering_blocks_writes_but_not_production_briefs(self):
        self.call("add", stage="rig", note=self.note)
        path = next((self.root / ".history/operations").glob("*.json"))
        path.write_text("{}")
        with self.assertRaises(InvalidInput):
            self.call("add", stage="rig", note=self.note)
        self.assertIn("无法读取", notebook.brief(self.store, "demo", "rig"))

    def test_cli_and_mcp_share_revision_and_content(self):
        data = dispatch(self.store, dict(method="tools/call", params=dict(name="notebook", arguments=dict(
            id="demo", action="add", stage="proportion", expected_revision=1, note=self.note))))
        key = json.loads(data["result"]["content"][0]["text"])["entry"]
        listing = subprocess.check_output([sys.executable, "-B", "-m", "server.cli", "--projects-root",
            str(self.root.parent), "notebook", "list", "--stage", "rig", "--id", "demo", "--expected-revision", "1"])
        self.assertEqual(json.loads(listing)["entries"][0]["id"], key)
