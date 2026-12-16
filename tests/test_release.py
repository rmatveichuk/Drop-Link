"""Regression tests for user identity, project boundaries and transfer receipts."""
import unittest
from unittest.mock import patch
from droplink.clickup import ClickUpClient, ClickUpTaskWorker, assigned_to
from droplink.mcp_host import plan_project
from droplink.sync_view import ReportDialog
from tests import test_sync as sync_cases, test_ui as ui_cases


class ClickUpTests(unittest.TestCase):
    def test_matching_uses_ids_only(self):
        self.assertTrue(assigned_to({"assignees": [{"id": 12}, {"id": "11"}]}, 11))
        self.assertFalse(assigned_to({"assignees": [{"id": 13, "initials": "RM"}]}, 11))
        self.assertFalse(assigned_to({"assignees": [{"id": None}]}, None))
        self.assertFalse(assigned_to({"assignees": [None, "name"]}, 11))

    def test_project_boundaries_and_pages(self):
        client = ClickUpClient("offline", "demo")
        exact = {"id": 1, "list": {"name": "12345 - Alpha"}, "name": "Review"}
        longer = {"id": 2, "list": {"name": "123456 - Beta"}}
        pages = [{"tasks": [exact, longer], "last_page": False},
                 {"tasks": [exact, {"id": 3, "name": "New 12345"}], "last_page": True}]
        with patch.object(client, "_request", side_effect=pages) as http:
            tasks = client.get_tasks_for_project("12345 - Alpha")
        self.assertEqual([item["id"] for item in tasks], [1, 3])
        self.assertTrue(http.call_args_list[0].args[1].endswith("page=0"))
        self.assertTrue(http.call_args_list[1].args[1].endswith("page=1"))

    def test_repeated_page_fails_instead_of_looping(self):
        client = ClickUpClient("offline", "demo")
        with patch.object(client, "_request", return_value={"tasks": [{"id": "1"}], "last_page": False}):
            with self.assertRaises(ValueError):
                client.get_tasks_for_project("12345 - Alpha")

    def test_worker_forwards_authorized_user_id(self):
        worker = ClickUpTaskWorker()
        events = []
        worker.tasks_loaded.connect(lambda *args: events.append(args))
        with patch("droplink.clickup.ClickUpClient") as api:
            client = api.return_value
            client.get_user.return_value = {"user": {"id": 56}}
            client.get_tasks_for_project.return_value = []
            client.get_current_time_entry.return_value = None
            worker.fetch_tasks(dict(clickup_api_key="offline", clickup_team_id="demo"), "12345")
        self.assertEqual(events, [("12345", [], {}, 56)])


class TransferTests(unittest.TestCase):
    def setUp(self):
        self.case = sync_cases.SyncTests()
        self.addCleanup(self.case.doCleanups)
        self.case.setUp()
        self.reports = []
        self.case.worker.report_ready.connect(self.reports.append)

    def test_no_folder_means_no_cloud_connection(self):
        c = self.case
        c.config["projects"]["test"]["folders"]["Output"]["enabled"] = False
        with patch("droplink.sync.dropbox.Dropbox") as client:
            c.run_sync()
            client.assert_not_called()
        self.assertEqual(c.finished[-1][1], "Нет выбранных папок")

    def test_plan_and_receipt_in_both_directions(self):
        c = self.case
        proj = c.config["projects"]["test"]
        src = c.local.parent / "Source"
        src.mkdir()
        (src / "old.dwg").write_bytes(b"local")
        c.dbx.put("/test/Source/old.dwg", b"cloud")
        c.dbx.put("/test/Source/new.dwg", b"new")
        c.dbx.put("/test/Output/old.jpg", b"cloud")
        (c.local / "old.jpg").write_bytes(b"local")
        (c.local / "new.jpg").write_bytes(b"new")
        proj["folders"]["Source"] = {"direction": "download", "enabled": True}
        first = plan_project(c.config["settings"], proj, summary_only=True)
        self.assertEqual((first["add"], first["skip_existing"]), (2, 2))
        self.assertFalse(c.dbx.uploads)
        self.assertFalse((src / "new.dwg").exists())
        c.run_sync()
        c.run_sync()
        totals = [(sum(row["add"] for row in r["rows"]), sum(row["skip_existing"] for row in r["rows"]))
                  for r in self.reports]
        self.assertEqual(totals, [(2, 2), (0, 4)])
        self.assertEqual((src / "old.dwg").read_bytes(), b"local")
        self.assertEqual(c.dbx.data["/test/output/old.jpg"], b"cloud")
        self.assertEqual((src / "new.dwg").read_bytes(), b"new")

    def test_receipt_on_failure(self):
        self.case.dbx.list_error = OSError("offline test failure")
        self.case.run_sync()
        self.assertFalse(self.reports[0]["ok"])
        self.assertEqual(sum(r["errors"] for r in self.reports[0]["rows"]), 1)


class ViewerTests(unittest.TestCase):
    def test_filtered_tree_and_report(self):
        cls = ui_cases.UiTests
        cls.setUpClass()
        self.addCleanup(cls.tearDownClass)
        case = cls()
        self.addCleanup(case.doCleanups)
        case.setUp()
        w = case.make_window()
        case.select(w, "10001 - A")
        rows = [{"id": "x", "name": "Alpha", "assignees": [{"id": 1, "username": "User"}]},
                {"id": "y", "name": "Beta", "assignees": [{"id": 2, "initials": "RM"}]}]
        w.on_clickup_tasks_loaded("10001 - A", rows, {}, 1)
        self.assertEqual(w.clickup_tree.topLevelItemCount(), 1)
        self.assertEqual(w.clickup_tree.topLevelItem(0).text(0), "Alpha")
        w.chk_only_my_tasks.setChecked(False)
        self.assertEqual(w.clickup_tree.topLevelItemCount(), 2)
        data = {"rows": [dict(project="A", folder="Output", direction="upload", enabled=True,
                              add=2, skip_existing=1)]}
        dialog = ReportDialog(w, data, preview=True)
        self.assertEqual(dialog.table.item(0, 3).text(), "2")
        dialog.deleteLater()
