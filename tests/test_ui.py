import os
from copy import deepcopy
from unittest.mock import Mock, patch

from PyQt6.QtWidgets import QApplication
from PyQt6.QtGui import QFontDatabase, QFont

from droplink.config import normalize_config, ConfigManager
from droplink.ui import MainWindow, SettingsDialog
from tests.support import OfflineTemporaryTest


class UiTests(OfflineTemporaryTest):
    def make_window(self):
        self.patch("droplink.config.CONFIG_FILE", new=self.directory / "config.json")
        projects = {}
        for name, year, active in (("10001 - A", "2025", True), ("10002 - B", "2026", True), ("10003 - C", "2026", False)):
            projects[name] = {"local_root_path": str(self.directory / year / name),
                              "dropbox_root_path": "/Demo/" + name, "active": active,
                              "folders": {"Output": {"enabled": name.endswith("A"), "direction": "upload"},
                                          "Source": {"enabled": name.endswith("B"), "direction": "download"}}}
        config = normalize_config({"projects": projects})
        self.assertTrue(ConfigManager.save_config(config))
        self.patch("droplink.ui.MainWindow.init_tray", new=lambda window: setattr(window, "tray_icon", Mock()))
        self.patch("droplink.ui.PreviewLoader.load_preview")
        window = MainWindow()
        window.sync_timer.stop()
        window.trigger_sync_signal.disconnect(window.worker.run_sync)
        self.requests = []
        window.trigger_sync_signal.connect(lambda cfg, names: self.requests.append((cfg, names)))
        def cleanup():
            window.sync_timer.stop()
            window.clickup_timer_ticker.stop()
            window.sync_thread.quit()
            window.clickup_thread.quit()
            window.sync_thread.wait(3000)
            window.clickup_thread.wait(3000)
            window.deleteLater()
            self.application.processEvents()
        self.addCleanup(cleanup)
        return window

    def select(self, window, name):
        for row in range(window.table.rowCount()):
            if window.table.item(row, 0).text() == name:
                window.table.selectRow(row)
                return
        self.fail("Missing project")

    def test_switching_filtering_and_reloading_does_not_change_folder_flags(self):
        w = self.make_window()
        before = deepcopy(w.config)
        for name in ("10001 - A", "10002 - B", "10001 - A"):
            self.select(w, name)
        self.assertTrue(w.chk_output.isChecked())
        self.assertFalse(w.chk_source.isChecked())
        w.search_input.setText("B")
        w.year_filter.setCurrentIndex(w.year_filter.findData("2026"))
        self.assertEqual(w.current_sidebar_project, "10001 - A")
        self.assertEqual(w.config, before)
        self.assertEqual(ConfigManager.load_config(), before)
        self.assertEqual(self.requests, [])

    def test_auto_and_group_use_all_active_years_manual_can_use_inactive(self):
        w = self.make_window()
        w.search_input.setText("B")
        w.year_filter.setCurrentIndex(w.year_filter.findData("2026"))
        for method in (w.auto_sync, w.manual_sync_all):
            w._sync_pending = False
            method()
            self.assertEqual(self.requests[-1][1], ["10001 - A", "10002 - B"])
        w._sync_pending = False
        w.manual_sync_project("10003 - C")
        self.assertEqual(self.requests[-1][1], ["10003 - C"])
        for project in w.config['projects'].values():
            project['active'] = False
        count = len(self.requests)
        w._sync_pending = False
        w.auto_sync()
        w.manual_sync_all()
        self.assertEqual(len(self.requests), count)
        self.assertFalse(w._sync_pending)

    def test_saving_controls_and_activity_persists_without_changing_queued_snapshot(self):
        w = self.make_window()
        self.select(w, "10001 - A")
        w.manual_sync_project("10001 - A")
        w.chk_output.setChecked(False)
        w.chk_source.setChecked(True)
        w.cb_source_dir.setCurrentIndex(1)
        w.active_checkbox.setChecked(False)
        saved = ConfigManager.load_config()['projects']['10001 - A']
        self.assertFalse(saved['active'])
        self.assertFalse(saved['folders']['Output']['enabled'])
        self.assertEqual(saved['folders']['Source']['direction'], 'download')
        self.assertTrue(self.requests[-1][0]['projects']['10001 - A']['folders']['Output']['enabled'])
        self.assertIn('следующего запуска', w.log_view.toPlainText())

    def test_failed_save_restores_controls_and_sparse_output_stays_disabled(self):
        w = self.make_window()
        self.select(w, "10002 - B")
        self.patch('droplink.ui.ConfigManager.save_user_config', return_value=False)
        self.patch('droplink.ui.QMessageBox.critical')
        w.chk_output.setChecked(True)
        self.assertFalse(w.chk_output.isChecked())
        w.config['projects']['10001 - A']['folders'] = {}
        self.select(w, "10001 - A")
        self.assertFalse(w.chk_output.isChecked())

    def test_workspace_geometry_and_screenshot(self):
        from droplink.main_view import set_project_heading
        w = self.make_window()
        self.select(w, "10001 - A")
        w.show()
        for width in (1920, 1520, 1280):
            set_project_heading(w, "20001 - " + "Длинное название проекта " * 12 + "(Адрес и подробности " + "корпус " * 15 + ")")
            w.resize(width, 900)
            self.application.processEvents()
            self.assertEqual(w.width(), width)
            self.assertLess(w.sidebar_title.mapTo(w, w.sidebar_title.rect().topRight()).x(), w.active_checkbox.mapTo(w, w.active_checkbox.rect().topLeft()).x())
            self.assertLess(w.btn_open_cloud.mapTo(w, w.btn_open_cloud.rect().topRight()).x(), w.width())
            self.assertLessEqual(w.clickup_sidebar.mapTo(w, w.clickup_sidebar.rect().topRight()).x(), w.width())
            self.assertGreaterEqual(w.clickup_sidebar.width(), 360)
            self.assertEqual(w.sidebar.height(), 250)
        output = os.environ.get('DROPLINK_QA_SCREENSHOT')
        if output:
            set_project_heading(w, "20001 - Courtyard (North Wing, Example Street)")
            w.resize(1520, 900)
            self.application.processEvents()
            self.assertTrue(w.grab().save(output))
        set_project_heading(w)
        self.assertFalse(w.project_subtitle.isVisible())

    def test_time_report_dialog_loads_and_clears_old_month(self):
        import time
        from droplink.time_report_view import TimeReportDialog
        w = self.make_window()
        fixture = {'user': 'Проверка', 'total_ms': 3600000, 'unmapped_ms': 0,
                   'timezone': 'Часовой пояс Windows', 'fetched': '27.09.2026 12:00',
                   'running_omitted': 0, 'invalid_omitted': 0,
                   'groups': [{'project': '10001 - A', 'duration_ms': 3600000, 'entries': 1}],
                   'rows': [{'project': '10001 - A', 'task': 'Тестовая задача', 'start': 1790490000000, 'duration_ms': 3600000}]}
        self.patch('droplink.time_report_view.load_report', return_value=fixture)
        dialog = TimeReportDialog(w)
        try:
            dialog.show()
            dialog.fetch()
            deadline = time.monotonic() + 3
            while dialog.report is None and time.monotonic() < deadline:
                self.application.processEvents()
                time.sleep(.005)
            self.assertEqual(dialog.table.rowCount(), 1)
            self.assertEqual(dialog.details.rowCount(), 1)
            dialog.thread.wait(1000)
            self.application.processEvents()
            output = os.environ.get('DROPLINK_QA_SCREENSHOT')
            if output:
                from pathlib import Path
                self.assertTrue(dialog.grab().save(str(Path(output).with_name('pyqt-time-report.png'))))
            dialog.month.setCurrentIndex((dialog.month.currentIndex() + 1) % 12)
            self.assertIsNone(dialog.report)
            self.assertEqual(dialog.table.rowCount(), 0)
        finally:
            if dialog.thread:
                dialog.thread.wait(2000)
            dialog.deleteLater()

    def test_header_timer_keeps_task_on_project_switch_and_blocks_duplicate_actions(self):
        import time
        w = self.make_window()
        w.config['settings']['clickup_api_key'] = 'offline-placeholder'
        w.trigger_clickup_start_timer_signal.disconnect()
        w.trigger_clickup_stop_timer_signal.disconnect()
        starts, stops = [], []
        w.trigger_clickup_start_timer_signal.connect(lambda settings, task: starts.append(task))
        w.trigger_clickup_stop_timer_signal.connect(lambda settings: stops.append(True))
        w.start_clickup_timer('last-task')
        w.start_clickup_timer('other-task')
        self.assertEqual(starts, ['last-task'])
        self.assertIsNone(w.active_timer_task_id)
        w.on_clickup_action_finished(True, 'start', {'data': {'start': str(int(time.time() - 60) * 1000)}})
        self.assertEqual(w.active_timer_task_id, 'last-task')
        self.select(w, '10002 - B')
        self.assertEqual(w.last_timer_task_id, 'last-task')
        w.toggle_header_timer()
        w.toggle_header_timer()
        self.assertEqual(stops, [True])
        w.on_clickup_action_finished(True, 'stop', {})
        self.assertGreaterEqual(w.last_timer_elapsed, 60)
        w.toggle_header_timer()
        self.assertEqual(starts, ['last-task', 'last-task'])
        self.patch('droplink.ui.QMessageBox.warning')
        self.patch('droplink.ui.MainWindow.load_clickup_for_project')
        w.on_clickup_action_finished(False, 'start', {'error': 'offline failure'})
        w.toggle_header_timer()
        self.assertEqual(len(starts), 2)
        self.assertFalse(w.header_timer_action.isEnabled())

    def test_global_timer_updates_when_selected_project_has_no_tasks(self):
        import time
        w = self.make_window()
        self.select(w, '10001 - A')
        w.on_clickup_tasks_loaded('10001 - A', [], {'task': {'id': 'elsewhere', 'name': 'Other project task'}, 'start': int(time.time() - 90) * 1000})
        self.assertTrue(w.clickup_timer_ticker.isActive())
        self.assertEqual(w.last_timer_task_id, 'elsewhere')
        self.assertIn('Other project task', w.header_timer.toolTip())
        w.table.clearSelection()
        self.assertTrue(w.clickup_timer_ticker.isActive())

    @classmethod
    def setUpClass(cls):
        cls.environment = patch.dict(os.environ, {"QT_QPA_PLATFORM": "offscreen"})
        cls.environment.start()
        cls.application = QApplication.instance() or QApplication([])
        for font in ('segoeui.ttf', 'segoeuib.ttf'):
            QFontDatabase.addApplicationFont(os.path.join(os.environ.get('WINDIR', 'C:/Windows'), 'Fonts', font))
        cls.application.setFont(QFont('Segoe UI', 10))

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()

    def test_window_starts_with_empty_config_without_api_calls(self):
        self.patch("droplink.ui.ConfigManager.load_config", return_value=normalize_config({}))
        self.patch("droplink.ui.MainWindow.init_tray", new=lambda window: setattr(window, "tray_icon", Mock()))
        dropbox = self.patch("droplink.ui.dropbox.Dropbox", side_effect=AssertionError("Unexpected API call"))
        clickup = self.patch("droplink.clickup.urllib.request.urlopen", side_effect=AssertionError("Unexpected API call"))
        window = MainWindow()
        try:
            self.assertEqual(window.table.rowCount(), 0)
            self.assertFalse(window.is_dropbox_configured())
            self.assertFalse(window._sync_pending)
            self.application.processEvents()
            dropbox.assert_not_called()
            clickup.assert_not_called()
        finally:
            window.sync_timer.stop()
            window.clickup_timer_ticker.stop()
            window.sync_thread.quit()
            window.clickup_thread.quit()
            self.assertTrue(window.sync_thread.wait(3000))
            self.assertTrue(window.clickup_thread.wait(3000))
            window.deleteLater()
            self.application.processEvents()

    def test_settings_dialog_does_not_mutate_live_config_on_cancel(self):
        settings = normalize_config({})["settings"]
        original = deepcopy(settings)
        dialog = SettingsDialog(current_settings=settings)
        try:
            dialog.clickup_key_edit.setText("offline-placeholder")
            dialog.reject()
            self.assertEqual(settings, original)
        finally:
            dialog.deleteLater()

    def test_invalid_timer_interval_is_not_accepted(self):
        dialog = SettingsDialog(current_settings=normalize_config({})["settings"])
        warning = self.patch("droplink.ui.QMessageBox.warning")
        try:
            dialog.interval_edit.setText("0")
            dialog.save_settings()
            warning.assert_called_once()
            self.assertEqual(dialog.result(), 0)
        finally:
            dialog.deleteLater()
