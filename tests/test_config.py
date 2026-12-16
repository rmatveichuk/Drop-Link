import json
from copy import deepcopy

from droplink.config import ConfigError, ConfigManager, normalize_config
from tests.support import OfflineTemporaryTest


class ConfigTests(OfflineTemporaryTest):
    def setUp(self):
        super().setUp()
        self.path = self.directory / "config.json"
        self.patch("droplink.config.CONFIG_FILE", new=self.path)

    def test_defaults_and_example_contain_no_credentials(self):
        settings = ConfigManager.load_config()["settings"]
        for key in ("clickup_api_key", "dropbox_app_key", "dropbox_app_secret", "dropbox_refresh_token"):
            self.assertEqual(settings[key], "")
        self.assertFalse(self.path.exists())

    def test_roundtrip_preserves_credentials_and_unknown_settings(self):
        data = normalize_config({"settings": {"clickup_api_key": "offline-placeholder", "extra": "keep"}, "custom": 42})
        self.assertTrue(ConfigManager.save_config(data))
        self.assertEqual(ConfigManager.load_config(), data)

    def test_corrupt_file_is_never_reset(self):
        self.path.write_text('{"settings":', encoding="utf-8")
        original = self.path.read_bytes()
        with self.assertRaises(ConfigError):
            ConfigManager.load_config()
        self.assertEqual(self.path.read_bytes(), original)

    def test_failed_replace_leaves_original_file_intact(self):
        self.assertTrue(ConfigManager.save_config(normalize_config({})))
        original = self.path.read_bytes()
        self.patch("droplink.config.os.replace", side_effect=PermissionError("locked"))
        self.assertFalse(ConfigManager.save_config(normalize_config({"settings": {"clickup_team_id": "new"}})))
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(list(self.directory.glob("*.tmp")), [])

    def test_invalid_config_is_not_written(self):
        self.assertTrue(ConfigManager.save_config(normalize_config({})))
        original = self.path.read_bytes()
        self.assertFalse(ConfigManager.save_config({"settings": {"sync_interval_minutes": 0}}))
        self.assertEqual(self.path.read_bytes(), original)

    def fixture(self):
        return normalize_config({"projects": {"test": {
            "local_root_path": str(self.directory / "project"), "dropbox_root_path": "/test",
            "folders": {"Output": {"enabled": True, "direction": "upload", "last_sync_timestamp": 0}},
        }}})

    def test_sync_merges_checkpoints_without_overwriting_ui_settings(self):
        initial = self.fixture()
        result = deepcopy(initial)
        result["projects"]["test"]["folders"]["Output"]["last_sync_timestamp"] = 100
        current = deepcopy(initial)
        current["settings"]["sync_interval_minutes"] = 12
        current["settings"]["clickup_api_key"] = "changed-in-ui"
        self.assertTrue(ConfigManager.save_config(current))
        self.assertTrue(ConfigManager.update_sync_state(initial, result))
        saved = ConfigManager.load_config()
        self.assertEqual(saved["settings"], current["settings"])
        self.assertEqual(saved["projects"]["test"]["folders"]["Output"]["last_sync_timestamp"], 100)

    def test_sync_does_not_resurrect_deleted_project_or_update_changed_direction(self):
        initial = self.fixture()
        result = deepcopy(initial)
        result["projects"]["test"]["folders"]["Output"]["last_sync_timestamp"] = 100
        for deleted in (False, True):
            with self.subTest(deleted=deleted):
                current = deepcopy(initial)
                if deleted:
                    current["projects"] = {}
                else:
                    current["projects"]["test"]["folders"]["Output"]["direction"] = "download"
                self.assertTrue(ConfigManager.save_config(current))
                self.assertTrue(ConfigManager.update_sync_state(initial, result))
                self.assertEqual(ConfigManager.load_config(), current)

    def test_legacy_load_migrates_in_memory_only(self):
        data = {"settings": {}, "projects": {"old": {
            "local_path": str(self.directory / "project" / "Source"),
            "dropbox_path": "/project/Source", "last_sync_timestamp": 12,
        }}}
        self.path.write_text(json.dumps(data), encoding="utf-8")
        original = self.path.read_bytes()
        loaded = ConfigManager.load_config()
        self.assertEqual(loaded["projects"]["project"]["folders"]["Source"]["direction"], "download")
        self.assertEqual(self.path.read_bytes(), original)

    def test_user_save_retains_worker_checkpoint_written_after_ui_snapshot(self):
        stale_ui = self.fixture()
        fresh = deepcopy(stale_ui)
        fresh["projects"]["test"]["folders"]["Output"]["last_sync_timestamp"] = 999
        self.assertTrue(ConfigManager.save_config(fresh))
        stale_ui["settings"]["sync_interval_minutes"] = 20
        self.assertTrue(ConfigManager.save_user_config(stale_ui))
        saved = ConfigManager.load_config()
        self.assertEqual(saved["settings"]["sync_interval_minutes"], 20)
        self.assertEqual(saved["projects"]["test"]["folders"]["Output"]["last_sync_timestamp"], 999)
        self.assertEqual(stale_ui, saved)

    def test_user_save_does_not_overwrite_corrupt_config(self):
        self.path.write_text("broken", encoding="utf-8")
        self.assertFalse(ConfigManager.save_user_config(self.fixture()))
        self.assertEqual(self.path.read_text(encoding="utf-8"), "broken")
