import hashlib
import os
from copy import deepcopy
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from dropbox.files import FileMetadata

from droplink import sync
from tests.support import OfflineTemporaryTest


def data_hash(data):
    blocks = [hashlib.sha256(data[i:i + 4194304]).digest() for i in range(0, len(data), 4194304)]
    return hashlib.sha256(b"".join(blocks)).hexdigest()


class FakeDropbox:
    def __init__(self):
        self.data = {}
        self.revisions = {}
        self.uploads = []
        self.before_upload = None
        self.download_hook = None
        self.list_error = None
        self.closed = False
        self.session_bytes = b""

    def put(self, path, data):
        key = path.lower()
        self.data[key] = data
        self.revisions[key] = self.revisions.get(key, 0) + 1

    def metadata(self, path):
        key = path.lower()
        return FileMetadata(
            name=path.rsplit("/", 1)[1], id="id:offline-test",
            client_modified=datetime(2020, 1, 1), server_modified=datetime(2020, 1, 2),
            rev=f"{self.revisions[key]:09x}", size=len(self.data[key]),
            path_lower=key, path_display=path, content_hash=data_hash(self.data[key]),
        )

    def users_get_current_account(self):
        return SimpleNamespace()

    def files_list_folder(self, path, recursive):
        if self.list_error:
            raise self.list_error
        return SimpleNamespace(entries=[self.metadata(key) for key in self.data if key.startswith(path.lower() + "/")], has_more=False)

    def files_upload(self, data, path, *, mode, autorename, strict_conflict, content_hash, client_modified):
        if self.before_upload:
            hook, self.before_upload = self.before_upload, None
            hook()
        key = path.lower()
        if autorename or not strict_conflict:
            raise AssertionError("Unsafe upload mode")
        if not mode.is_add():
            raise AssertionError("Replacing existing files is forbidden")
        if key in self.data:
            raise OSError("New file conflict")
        if content_hash != data_hash(data):
            raise OSError("Content changed while reading")
        self.uploads.append((path, bytes(data)))
        self.put(path, bytes(data))
        return self.metadata(path)

    def files_upload_session_start(self, data, content_hash):
        assert content_hash == data_hash(data)
        self.session_bytes = data
        return SimpleNamespace(session_id="offline-session")

    def files_upload_session_append_v2(self, data, cursor, content_hash):
        assert content_hash == data_hash(data)
        assert cursor.offset == len(self.session_bytes)
        self.session_bytes += data

    def files_upload_session_finish(self, data, cursor, commit, content_hash):
        assert content_hash == data_hash(data), 'Dropbox validates only bytes uploaded in this finish call'
        assert cursor.offset == len(self.session_bytes)
        self.session_bytes += data
        return self.files_upload(self.session_bytes, commit.path, mode=commit.mode,
                          autorename=commit.autorename, strict_conflict=commit.strict_conflict,
                          content_hash=data_hash(self.session_bytes), client_modified=commit.client_modified)

    def files_download_to_file(self, path, remote_path, rev):
        if rev != self.metadata(remote_path).rev:
            raise OSError("Remote revision changed")
        if self.download_hook:
            self.download_hook(path)
        else:
            Path(path).write_bytes(self.data[remote_path.lower()])

    def close(self):
        self.closed = True


class SyncTests(OfflineTemporaryTest):
    def setUp(self):
        super().setUp()
        self.local = self.directory / "project" / "Output"
        self.local.mkdir(parents=True)
        self.path = self.local / "render.bin"
        self.remote_path = "/test/Output/render.bin"
        self.dbx = FakeDropbox()
        self.worker = sync.SyncWorker()
        self.finished = []
        self.worker.sync_finished.connect(lambda success, message: self.finished.append((success, message, self.worker.is_running)))
        self.config = {"settings": {
            "dropbox_app_key": "offline", "dropbox_app_secret": "offline", "dropbox_refresh_token": "offline",
        }, "projects": {"test": {
            "local_root_path": str(self.local.parent), "dropbox_root_path": "/test",
            "folders": {"Output": {"enabled": True, "direction": "upload", "last_sync_timestamp": 0}},
        }}}
        self.patch("droplink.sync.dropbox.Dropbox", return_value=self.dbx)
        self.save = self.patch("droplink.sync.ConfigManager.update_sync_state", return_value=True)

    def run_sync(self, direction="upload"):
        self.config["projects"]["test"]["folders"]["Output"]["direction"] = direction
        self.worker.run_sync(self.config, list(self.config["projects"]))
        self.assertFalse(self.worker.is_running)
        self.assertFalse(self.finished[-1][2], "Flag must reset before the finished signal")

    def test_hash_known_vectors_and_block_boundary(self):
        for payload, expected in (
            (b"", "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"),
            (b"abc", "4f8b42c22dd3729b519ba6f68d2da7cc5b2d606d05daed5ad5128cc03e6c6358"),
            (b"x" * 4194304, data_hash(b"x" * 4194304)),
            (b"x" * 4194305, data_hash(b"x" * 4194305)),
        ):
            with self.subTest(size=len(payload)):
                self.path.write_bytes(payload)
                self.assertEqual(sync.content_hash(self.path), expected)

    def test_locked_file_is_retried_and_not_reported_as_success(self):
        self.path.write_bytes(b"local")
        before = deepcopy(self.config)
        with patch("droplink.sync.content_hash", side_effect=PermissionError("locked")):
            self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.dbx.uploads, [])
        self.assertEqual(self.save.call_args.args[1], before)
        self.run_sync()
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.dbx.data[self.remote_path.lower()], b"local")
        self.assertEqual(self.config, before, "Worker must not mutate the GUI configuration")

    def test_existing_cloud_file_is_never_overwritten_regardless_of_size_or_age(self):
        self.dbx.put(self.remote_path, b"old")
        for data in (b"new", b"different size"):
            for timestamp in (1000, 2000000000):
                with self.subTest(size=len(data), timestamp=timestamp):
                    self.path.write_bytes(data)
                    os.utime(self.path, (timestamp, timestamp))
                    self.run_sync()
                    self.assertTrue(self.finished[-1][0])
                    self.assertEqual(self.dbx.data[self.remote_path.lower()], b"old")
                    self.assertEqual(self.path.read_bytes(), data)
                    self.assertEqual(self.dbx.uploads, [])

    def test_cloud_edit_is_preserved_across_subsequent_syncs(self):
        self.path.write_bytes(b"same")
        self.dbx.put(self.remote_path, b"same")
        self.run_sync()
        self.config = deepcopy(self.save.call_args.args[1])
        self.dbx.put(self.remote_path, b"coworker edit")
        self.path.write_bytes(b"local edit")
        for _ in range(2):
            self.run_sync()
            self.assertTrue(self.finished[-1][0])
            self.assertEqual(self.dbx.data[self.remote_path.lower()], b"coworker edit")
            self.assertEqual(self.dbx.uploads, [])

    def test_changed_after_upload_does_not_replace_created_cloud_file(self):
        self.path.write_bytes(b"old")
        self.dbx.before_upload = lambda: self.path.write_bytes(b"new content")
        self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.dbx.data[self.remote_path.lower()], b"old")
        self.config = deepcopy(self.save.call_args.args[1])
        os.utime(self.path, (1000, 1000))
        self.run_sync()
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.dbx.data[self.remote_path.lower()], b"old")
        self.assertEqual(self.path.read_bytes(), b"new content")

    def test_file_created_during_upload_is_not_overwritten_or_renamed(self):
        self.path.write_bytes(b"local")
        self.dbx.before_upload = lambda: self.dbx.put(self.remote_path, b"coworker")
        self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.dbx.data, {self.remote_path.lower(): b"coworker"})

    def test_listing_failure_does_not_upload(self):
        self.path.write_bytes(b"local")
        self.dbx.list_error = OSError("no access")
        self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.dbx.uploads, [])

    def test_unexpected_error_resets_worker_and_emits_failure(self):
        self.worker.run_sync({}, ["invalid-project"])
        self.assertFalse(self.worker.is_running)
        self.assertEqual(len(self.finished), 1)
        self.assertFalse(self.finished[-1][0])

    def test_config_write_error_is_reported(self):
        self.path.write_bytes(b"local")
        self.save.return_value = False
        self.run_sync()
        self.assertFalse(self.finished[-1][0])

    def test_identical_contents_do_not_upload_or_download(self):
        self.path.write_bytes(b"same")
        self.dbx.put(self.remote_path, b"same")
        self.run_sync()
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.dbx.uploads, [])
        with patch.object(self.dbx, "files_download_to_file", side_effect=AssertionError("Unnecessary download")):
            self.run_sync("download")
        self.assertTrue(self.finished[-1][0])

    def test_chunked_upload_preserves_data_and_checks_final_hash(self):
        data = b"01234567" * (sync.CHUNK_SIZE // 4 + 1)
        self.path.write_bytes(data)
        self.run_sync()
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.dbx.data[self.remote_path.lower()], data)

    def test_chunked_upload_cannot_replace_a_concurrently_created_file(self):
        self.path.write_bytes(b"x" * (sync.CHUNK_SIZE + 1))
        self.dbx.before_upload = lambda: self.dbx.put(self.remote_path, b"coworker file")
        self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.dbx.data, {self.remote_path.lower(): b"coworker file"})
        self.assertEqual(self.dbx.uploads, [])

    def test_chunked_final_metadata_hash_mismatch_reports_failure_without_replacement(self):
        self.path.write_bytes(b'x' * (sync.CHUNK_SIZE + 17))
        original_finish = self.dbx.files_upload_session_finish
        def finish(*args, **kwargs):
            metadata = original_finish(*args, **kwargs)
            metadata.content_hash = '0' * 64
            return metadata
        self.dbx.files_upload_session_finish = finish
        self.run_sync()
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(len(self.dbx.uploads), 1)
        self.assertEqual(self.dbx.data[self.remote_path.lower()], self.path.read_bytes())

    def test_download_adds_new_file_after_complete_verified_transfer(self):
        self.dbx.put(self.remote_path, b"downloaded")
        self.run_sync("download")
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.path.read_bytes(), b"downloaded")
        self.assertEqual(list(self.local.glob(".droplink-*.part")), [])

    def test_interrupted_download_does_not_publish_partial_file(self):
        untouched = self.local / "keep.bin"
        untouched.write_bytes(b"original")
        self.dbx.put(self.remote_path, b"downloaded")

        def interrupted(path):
            Path(path).write_bytes(b"partial")
            raise OSError("connection lost")

        self.dbx.download_hook = interrupted
        self.run_sync("download")
        self.assertFalse(self.finished[-1][0])
        self.assertFalse(self.path.exists())
        self.assertEqual(untouched.read_bytes(), b"original")
        self.assertEqual(list(self.local.glob(".droplink-*.part")), [])

    def test_bad_download_hash_does_not_publish_corrupt_file(self):
        self.dbx.put(self.remote_path, b"downloaded")
        self.dbx.download_hook = lambda path: Path(path).write_bytes(b"corrupt")
        self.run_sync("download")
        self.assertFalse(self.finished[-1][0])
        self.assertFalse(self.path.exists())

    def test_local_file_created_during_download_is_not_overwritten(self):
        self.dbx.put(self.remote_path, b"downloaded")

        def concurrent_edit(path):
            Path(path).write_bytes(b"downloaded")
            self.path.write_bytes(b"edited locally during transfer")

        self.dbx.download_hook = concurrent_edit
        self.run_sync("download")
        self.assertFalse(self.finished[-1][0])
        self.assertEqual(self.path.read_bytes(), b"edited locally during transfer")

    def test_existing_local_file_is_skipped_even_if_cloud_is_different(self):
        self.path.write_bytes(b"local original")
        self.dbx.put(self.remote_path, b"cloud version")
        with patch.object(self.dbx, "files_download_to_file", side_effect=AssertionError("Existing file download forbidden")) as download:
            self.run_sync("download")
            download.assert_not_called()
        self.assertTrue(self.finished[-1][0])
        self.assertEqual(self.path.read_bytes(), b"local original")

    def test_download_helper_itself_rejects_existing_target(self):
        self.path.write_bytes(b"local original")
        self.dbx.put(self.remote_path, b"cloud version")
        with self.assertRaises(FileExistsError):
            self.worker._download_file(self.dbx, str(self.path), self.dbx.metadata(self.remote_path))
        self.assertEqual(self.path.read_bytes(), b"local original")

    def test_paths_cannot_escape_project_directory(self):
        for path in ("../outside", "/absolute", "C:/outside", "sub/../../outside"):
            with self.subTest(path=path), self.assertRaises(ValueError):
                sync.checked_local_path(str(self.local), path)
