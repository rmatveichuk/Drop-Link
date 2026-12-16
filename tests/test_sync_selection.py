"""Offline checks of folder flags, directions and explicit project selection."""

from copy import deepcopy
from itertools import product
from unittest.mock import Mock

from droplink.config import STANDARD_FOLDERS
from droplink.sync import SyncWorker
from tests.support import OfflineTemporaryTest


class SyncSelectionTests(OfflineTemporaryTest):
    def test_empty_explicit_selection_does_not_authenticate_or_sync(self):
        client = self.patch("droplink.sync.dropbox.Dropbox")
        finished = []
        self.worker.sync_finished.connect(lambda *args: finished.append(args))
        self.worker.run_sync({}, [])
        client.assert_not_called()
        self.assertEqual(finished, [(True, "Нет выбранных проектов")])

    def setUp(self):
        super().setUp()
        self.worker = SyncWorker()
        self.worker._list_files = Mock(return_value={})
        self.worker._upload_folder = Mock(return_value=True)
        self.worker._download_folder = Mock(return_value=True)
        self.dbx = Mock()

    def config(self, enabled_a, directions_a, enabled_b=(True, True, True)):
        projects = {}
        for name, enabled, directions in (
            ("A", enabled_a, directions_a),
            ("B", enabled_b, ("download", "upload", "download")),
        ):
            root = self.directory / name
            root.mkdir(exist_ok=True)
            projects[name] = {
                "local_root_path": str(root),
                "dropbox_root_path": "/test/" + name,
                "folders": {
                    folder: {"enabled": flag, "direction": direction,
                             "last_sync_timestamp": 0}
                    for folder, flag, direction in zip(STANDARD_FOLDERS, enabled, directions)
                },
            }
        return {"projects": projects}

    def reset_calls(self):
        self.worker._list_files.reset_mock()
        self.worker._upload_folder.reset_mock()
        self.worker._download_folder.reset_mock()

    def assert_calls_match(self, config, selected):
        expected = {"upload": [], "download": []}
        for name in selected:
            for folder, settings in config["projects"][name]["folders"].items():
                if settings["enabled"]:
                    expected[settings["direction"]].append(f"/test/{name}/{folder}")
        self.assertCountEqual(
            [call.args[1] for call in self.worker._list_files.call_args_list],
            expected["upload"] + expected["download"],
        )
        for direction, method in (("upload", self.worker._upload_folder),
                                  ("download", self.worker._download_folder)):
            self.assertCountEqual(
                [call.args[2] for call in method.call_args_list], expected[direction]
            )

    def test_each_folder_flag_and_direction_for_selected_project(self):
        # 8 flag combinations x 8 direction combinations. B is always enabled,
        # so an accidental expansion from the selected project is observable.
        for enabled in product((False, True), repeat=3):
            for directions in product(("upload", "download"), repeat=3):
                with self.subTest(enabled=enabled, directions=directions):
                    self.reset_calls()
                    config = self.config(enabled, directions)
                    self.assertTrue(self.worker._sync_projects(self.dbx, config, ["A"]))
                    self.assert_calls_match(config, ["A"])
                    self.assertTrue(all(s["last_sync_timestamp"] == 0
                                        for s in config["projects"]["B"]["folders"].values()))

    def test_explicit_multi_project_request_honors_independent_folder_flags(self):
        config = self.config((True, False, True), ("upload", "download", "download"),
                             enabled_b=(False, True, False))
        self.assertTrue(self.worker._sync_projects(self.dbx, config, ["A", "B"]))
        self.assert_calls_match(config, ["A", "B"])

    def test_all_disabled_folders_do_not_scan_transfer_or_create_subfolders(self):
        config = self.config((False, False, False), ("upload",) * 3,
                             enabled_b=(False, False, False))
        before = deepcopy(config)
        self.assertTrue(self.worker._sync_projects(self.dbx, config, ["A", "B"]))
        self.assert_calls_match(config, ["A", "B"])
        self.assertEqual(config, before)
        for name in ("A", "B"):
            self.assertEqual(list((self.directory / name).iterdir()), [])

    def test_missing_folder_settings_are_not_implicitly_enabled(self):
        config = self.config((True, True, True), ("upload",) * 3)
        config["projects"]["A"]["folders"] = {}
        self.assertTrue(self.worker._sync_projects(self.dbx, config, ["A"]))
        self.worker._list_files.assert_not_called()
        self.worker._upload_folder.assert_not_called()
        self.worker._download_folder.assert_not_called()

    def test_unknown_explicit_project_never_falls_back_to_other_projects(self):
        config = self.config((True, True, True), ("upload",) * 3)
        self.assertTrue(self.worker._sync_projects(self.dbx, config, ["not-linked"]))
        self.worker._list_files.assert_not_called()
        self.worker._upload_folder.assert_not_called()
        self.worker._download_folder.assert_not_called()
