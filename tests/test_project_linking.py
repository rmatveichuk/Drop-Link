"""Offline regression checks: no GUI, real configuration, local folders or network."""

import copy
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import quote

import droplink.ui as app
from dropbox.exceptions import ApiError
from dropbox.files import (
    CreateFolderError, FolderMetadata, GetMetadataError, LookupError,
    WriteConflictError, WriteError,
)


ROOT = "/Demo Studio/30001 - Shared project"
PROJECT = ROOT.rsplit("/", 1)[1]
STANDARD_FOLDERS = ("Output", "Project", "Source")


def api_error(error):
    return ApiError("offline-test", error, None, None)


class FakeDropbox:
    """Only the three Dropbox operations needed to link a project are available."""

    def __init__(self, paths):
        self.folders = {
            path.lower(): FolderMetadata(
                name=path.rsplit("/", 1)[1], id="id:offline-test",
                path_lower=path.lower(), path_display=path,
            )
            for path in paths
        }
        self.read_errors = {}
        self.create_errors = {}
        self.created = []
        self.concurrent_folders = set()

    def files_get_metadata(self, path):
        key = path.lower()
        if key in self.read_errors:
            raise self.read_errors[key]
        if key not in self.folders:
            raise api_error(GetMetadataError.path(LookupError.not_found))
        return self.folders[key]

    def files_create_folder_v2(self, path, autorename=False):
        if autorename:
            raise AssertionError("Automatic renaming must never be enabled")
        self.created.append(path)
        key = path.lower()
        if key in self.create_errors:
            raise self.create_errors[key]
        if key in self.concurrent_folders:
            self.folders[key] = FolderMetadata(name=path.rsplit("/", 1)[1], id="id:concurrent")
            raise api_error(CreateFolderError.path(WriteError.conflict(WriteConflictError.folder)))
        if key in self.folders:
            raise AssertionError("Attempt to create an existing folder")
        self.folders[key] = FolderMetadata(name=path.rsplit("/", 1)[1], id="id:created")

    def sharing_get_shared_link_metadata(self, url):
        return SimpleNamespace(path_lower=ROOT.lower())


def existing_project():
    return FakeDropbox([ROOT] + [f"{ROOT}/{name}" for name in STANDARD_FOLDERS])


class OfflineTestCase(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.socket.connect", "socket.socket.connect_ex"):
            blocker = patch(target, side_effect=AssertionError("Network is forbidden in these tests"))
            blocker.start()
            self.addCleanup(blocker.stop)


class ProjectPathTests(OfflineTestCase):
    def test_relative_candidate_is_only_used_after_exact_not_found(self):
        relative = '/' + PROJECT
        dbx = FakeDropbox([ROOT, relative])
        meta, confirm = app.resolve_existing_project(dbx, ROOT, 'Demo Studio', allow_relative=True)
        self.assertEqual(meta.path_display, ROOT)
        self.assertFalse(confirm)
        del dbx.folders[ROOT.lower()]
        meta, confirm = app.resolve_existing_project(dbx, ROOT, 'Demo Studio', allow_relative=True)
        self.assertEqual(meta.path_display, relative)
        self.assertTrue(confirm)
        self.assertEqual(dbx.created, [])

    def test_relative_resolution_does_not_hide_access_errors(self):
        dbx = FakeDropbox(['/' + PROJECT])
        dbx.read_errors[ROOT.lower()] = api_error(GetMetadataError.path(LookupError.restricted_content))
        with self.assertRaises(ApiError):
            app.resolve_existing_project(dbx, ROOT, 'Demo Studio', allow_relative=True)

    def test_relative_resolution_requires_explicit_web_prefix(self):
        dbx = FakeDropbox(['/' + PROJECT])
        self.assertEqual(app.resolve_existing_project(dbx, ROOT, 'Demo Studio'), (None, False))
        self.assertEqual(app.resolve_existing_project(dbx, ROOT, 'Other', allow_relative=True), (None, False))

    def test_preserves_full_parent_path(self):
        for path, shared, expected in (
            (ROOT, "Demo Studio", ROOT),
            (ROOT + "/Output/render.jpg", "Demo Studio", ROOT),
            (ROOT.lower() + "/source", "/DEMO STUDIO/", ROOT.lower()),
            ("/Team/Demo Studio/30001 - Test/Project", "Team/Demo Studio", "/Team/Demo Studio/30001 - Test"),
            ("/30001 - Test", "Demo Studio", "/30001 - Test"),
            ("/30001 - Test/Source/reference", "Demo Studio", "/30001 - Test"),
        ):
            with self.subTest(path=path):
                self.assertEqual(app.get_dropbox_project_root(path, shared), expected)

    def test_rejects_common_folder_and_ambiguous_or_invalid_paths(self):
        for path in ("/Demo Studio", "/Demo Studio Copy/30001", "/Demo Studio/../30001", "/", "/Demo Studio//30001"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                app.get_dropbox_project_root(path, "Demo Studio")


class FolderCreationTests(OfflineTestCase):
    def test_existing_folders_are_reused_case_insensitively(self):
        dbx = existing_project()
        self.assertEqual(app.ensure_dropbox_project_folders(dbx, ROOT.lower()), [])
        self.assertEqual(dbx.created, [])

    def test_only_missing_folder_is_created_at_full_path(self):
        dbx = existing_project()
        del dbx.folders[(ROOT + "/Source").lower()]
        self.assertEqual(app.ensure_dropbox_project_folders(dbx, ROOT), [ROOT + "/Source"])
        self.assertEqual(dbx.created, [ROOT + "/Source"])

    def test_permission_or_network_failure_does_not_trigger_creation(self):
        for error in (api_error(GetMetadataError.path(LookupError.restricted_content)), OSError("offline")):
            with self.subTest(error=type(error).__name__):
                dbx = FakeDropbox([ROOT])
                dbx.read_errors[(ROOT + "/Project").lower()] = error
                with self.assertRaises(type(error)):
                    app.ensure_dropbox_project_folders(dbx, ROOT)
                self.assertEqual(dbx.created, [])

    def test_file_with_folder_name_stops_before_any_creation(self):
        dbx = FakeDropbox([ROOT])
        dbx.folders[(ROOT + "/Project").lower()] = SimpleNamespace(name="Project")
        with self.assertRaises(ValueError):
            app.ensure_dropbox_project_folders(dbx, ROOT)
        self.assertEqual(dbx.created, [])

    def test_concurrent_folder_creation_is_reused_without_retry_or_rename(self):
        dbx = existing_project()
        path = ROOT + "/Source"
        del dbx.folders[path.lower()]
        dbx.concurrent_folders.add(path.lower())
        self.assertEqual(app.ensure_dropbox_project_folders(dbx, ROOT), [])
        self.assertEqual(dbx.created, [path])

    def test_create_errors_are_not_silenced(self):
        for write_error in (WriteError.no_write_permission, WriteError.conflict(WriteConflictError.file)):
            with self.subTest(error=str(write_error)):
                dbx = existing_project()
                path = ROOT + "/Source"
                del dbx.folders[path.lower()]
                dbx.create_errors[path.lower()] = api_error(CreateFolderError.path(write_error))
                with self.assertRaises(ApiError):
                    app.ensure_dropbox_project_folders(dbx, ROOT)
                self.assertEqual(dbx.created, [path])


class LinkProjectTests(OfflineTestCase):
    def setUp(self):
        super().setUp()
        self.dbx = existing_project()
        self.window = SimpleNamespace(
            url_input=Mock(), status_indicator=Mock(), table=Mock(),
            worker=SimpleNamespace(is_running=False),
            config={"settings": {"base_local_dir": "C:/offline-only", "dropbox_shared_folder": "Demo Studio"}, "projects": {}},
            is_dropbox_configured=Mock(return_value=True), append_log=Mock(),
            populate_project_table=Mock(), manual_sync_project=Mock(),
        )
        self.window.url_input.text.return_value = "https://www.dropbox.com/work" + quote(ROOT)
        self.window.table.rowCount.return_value = 0
        self.client = self.start_patch("droplink.ui.dropbox.Dropbox", return_value=self.dbx)
        self.save = self.start_patch("droplink.ui.ConfigManager.save_user_config", return_value=True)
        self.makedirs = self.start_patch("droplink.ui.os.makedirs")
        self.matches = self.start_patch("droplink.ui.matching_local_projects", return_value=[])
        self.exists = self.start_patch("droplink.ui.os.path.exists", return_value=False)
        self.listdir = self.start_patch("droplink.ui.os.listdir", side_effect=AssertionError("Unexpected disk read"))
        self.critical = self.start_patch("droplink.ui.QMessageBox.critical")
        self.start_patch("droplink.ui.QMessageBox.warning")
        self.start_patch("droplink.ui.QMessageBox.information")

    def start_patch(self, target, **kwargs):
        patcher = patch(target, **kwargs)
        result = patcher.start()
        self.addCleanup(patcher.stop)
        return result

    def link(self):
        app.MainWindow.link_and_sync_project(self.window)

    def assert_no_link_side_effects(self):
        self.assertEqual(self.dbx.created, [])
        self.makedirs.assert_not_called()
        self.save.assert_not_called()
        self.window.manual_sync_project.assert_not_called()

    def test_existing_cloud_project_is_linked_without_cloud_writes(self):
        self.link()
        self.critical.assert_not_called()
        self.assertEqual(self.dbx.created, [])
        self.assertEqual(self.window.config["projects"][PROJECT]["dropbox_root_path"], ROOT)
        self.save.assert_called_once()
        self.window.manual_sync_project.assert_called_once_with(PROJECT)

    def test_relative_folder_link_requires_confirmation_before_any_writes(self):
        relative = '/' + PROJECT
        self.dbx = FakeDropbox([relative] + [relative + '/' + n for n in STANDARD_FOLDERS])
        self.client.return_value = self.dbx
        question = self.start_patch('droplink.ui.QMessageBox.question', return_value=app.QMessageBox.StandardButton.No)
        self.link()
        question.assert_called_once()
        self.assert_no_link_side_effects()
        question.return_value = app.QMessageBox.StandardButton.Yes
        self.matches.return_value = ['C:/existing-2026-project']
        self.link()
        self.critical.assert_not_called()
        project = self.window.config['projects'][PROJECT]
        self.assertEqual(project['dropbox_root_path'], relative)
        self.assertEqual(project['local_root_path'], 'C:/existing-2026-project')
        self.assertEqual(self.dbx.created, [])

    def test_shared_link_uses_full_canonical_path(self):
        self.window.url_input.text.return_value = "https://www.dropbox.com/scl/fo/example/demo"
        self.link()
        self.critical.assert_not_called()
        self.assertEqual(self.dbx.created, [])
        self.assertEqual(self.window.config["projects"][PROJECT]["dropbox_root_path"], ROOT)

    def test_subfolder_link_still_uses_project_root(self):
        self.window.url_input.text.return_value += "/Source/references"
        self.link()
        self.critical.assert_not_called()
        self.assertEqual(self.dbx.created, [])
        self.assertEqual(self.window.config["projects"][PROJECT]["dropbox_root_path"], ROOT)

    def test_missing_project_does_not_create_replacement(self):
        del self.dbx.folders[ROOT.lower()]
        self.link()
        self.critical.assert_called_once()
        self.assert_no_link_side_effects()
        self.assertEqual(self.window.config["projects"], {})

    def test_metadata_failure_does_not_create_replacement(self):
        self.dbx.read_errors[ROOT.lower()] = OSError("offline")
        self.link()
        self.critical.assert_called_once()
        self.assert_no_link_side_effects()

    def test_folder_check_failure_prevents_save_and_auto_sync(self):
        del self.dbx.folders[(ROOT + "/Output").lower()]
        self.dbx.read_errors[(ROOT + "/Project").lower()] = OSError("offline")
        self.link()
        self.critical.assert_called_once()
        self.assert_no_link_side_effects()

    def test_duplicate_link_preserves_existing_settings(self):
        self.window.config["projects"][PROJECT] = {
            "dropbox_root_path": ROOT.upper(), "local_root_path": "C:/existing-project",
            "folders": {"Output": {"enabled": False, "direction": "download", "last_sync_timestamp": 12345}},
        }
        before = copy.deepcopy(self.window.config)
        self.link()
        self.critical.assert_not_called()
        self.assertEqual(self.window.config, before)
        self.assert_no_link_side_effects()

    def test_same_name_with_different_path_is_not_silently_rebound(self):
        self.window.config["projects"][PROJECT] = {"dropbox_root_path": "/" + PROJECT}
        before = copy.deepcopy(self.window.config)
        self.link()
        self.critical.assert_called_once()
        self.assertEqual(self.window.config, before)
        self.assert_no_link_side_effects()

    def test_linking_during_sync_is_blocked_before_api_calls(self):
        self.window.worker.is_running = True
        self.link()
        self.client.assert_not_called()
        self.assert_no_link_side_effects()

    def test_missing_subfolder_is_created_only_in_existing_project(self):
        del self.dbx.folders[(ROOT + "/Source").lower()]
        self.link()
        self.critical.assert_not_called()
        self.assertEqual(self.dbx.created, [ROOT + "/Source"])
        self.assertEqual(self.window.config["projects"][PROJECT]["dropbox_root_path"], ROOT)

    def test_failed_config_save_does_not_start_sync_or_keep_unsaved_project(self):
        before = copy.deepcopy(self.window.config)
        self.save.return_value = False
        self.link()
        self.critical.assert_called_once()
        self.window.manual_sync_project.assert_not_called()
        self.assertEqual(self.window.config, before)


if __name__ == "__main__":
    unittest.main()
