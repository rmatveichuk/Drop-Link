"""Exercise the offline entry point against the real workers and project brief editor."""
import os
import time
from pathlib import Path
from unittest.mock import patch

from PyQt6.QtCore import QTimer
from PyQt6.QtGui import QFont, QFontDatabase
from PyQt6.QtWidgets import QApplication
from droplink import config, providers
from droplink.demo import DemoWindow, PROJECTS
from droplink.sync_view import ReportDialog
from droplink.time_report_view import TimeReportDialog
from tests.support import OfflineTemporaryTest


class DemoTests(OfflineTemporaryTest):
    @classmethod
    def setUpClass(cls):
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        cls.app = QApplication.instance() or QApplication([])
        for font in ('segoeui.ttf', 'segoeuib.ttf', 'seguisym.ttf'):
            QFontDatabase.addApplicationFont(str(Path(os.getenv('WINDIR', 'C:/Windows')) / 'Fonts' / font))
        cls.app.setFont(QFont('Segoe UI', 10))

    def setUp(self):
        super().setUp()
        for obj, name in ((config, 'CONFIG_FILE'), (providers, 'dropbox_factory'), (providers, 'clickup_factory')):
            self.addCleanup(setattr, obj, name, getattr(obj, name))
        self.guard = patch('dropbox.Dropbox', side_effect=AssertionError('Live provider invoked'))
        self.guard.start()
        self.addCleanup(self.guard.stop)
        self.win = DemoWindow(self.directory)
        self.addCleanup(self.stop_window)
        self.win.resize(1600, 900)
        self.win.show()
        self.wait(lambda: self.win.clickup_tree.topLevelItemCount() == 3 and
                  getattr(self.win, '_brief_preview_data', None) and
                  self.win.preview_image.pixmap() and not self.win.preview_image.pixmap().isNull())

    def stop_window(self):
        self.win.close_app()
        self.win.deleteLater()
        self.app.processEvents()

    def wait(self, ready):
        limit = time.monotonic() + 7
        while time.monotonic() < limit:
            self.app.processEvents()
            if ready():
                return
            time.sleep(.01)
        self.fail('Timed out waiting for the offline UI')

    def shot(self, widget, name):
        self.app.processEvents()
        folder = os.getenv('DROPLINK_DEMO_SHOTS')
        if folder:
            dest = Path(folder).resolve()
            self.assertEqual(dest, Path(__file__).resolve().parents[1] / 'docs')
            self.assertTrue(widget.grab().save(str(dest / (name + '.png'))))

    def test_plan_and_two_runs(self):
        w = self.win
        self.assertFalse(w.sync_timer.isActive())
        self.assertIsNone(w.mcp_host)
        self.assertEqual(w.current_sidebar_project, PROJECTS[0])
        self.assertEqual(config.CONFIG_FILE.parent, self.directory)
        self.shot(w, 'workspace')
        original = dict(w.cloud.files)
        local = self.directory / '2026' / PROJECTS[0]
        seen = []

        def confirm_plan():
            dialog = self.app.activeModalWidget()
            if not isinstance(dialog, ReportDialog):
                if time.monotonic() < deadline:
                    QTimer.singleShot(20, confirm_plan)
                return
            seen.append(dialog.table.rowCount())
            self.shot(dialog, 'plan')
            dialog.accept()

        deadline = time.monotonic() + 5
        QTimer.singleShot(30, confirm_plan)
        w.btn_preview_sync.click()
        self.wait(lambda: not w._sync_pending)
        self.assertEqual(seen, [3])
        self.assertTrue(w.last_report['ok'])
        for i, (adds, skips) in enumerate(((2, 2), (0, 4))):
            if i:
                w.btn_sync_project.click()
                self.wait(lambda: not w._sync_pending)
            rows = w.last_report['rows']
            self.assertEqual(sum(x['add'] for x in rows), adds)
            self.assertEqual(sum(x['skip_existing'] for x in rows), skips)
            dlg = ReportDialog(w, w.last_report)
            dlg.show()
            self.shot(dlg, 'repeat' if i else 'result')
            dlg.close()
            dlg.deleteLater()
        self.assertEqual((local / 'Source/materials.txt').read_bytes(), b'Keep this copy')
        self.assertTrue((local / 'Source/lighting.txt').exists())
        self.assertTrue(all(w.cloud.files[k] == v for k, v in original.items()))
        self.assertEqual(len(w.cloud.files), len(original) + 1)
        self.assertFalse(any('/project/' in k for k in w.cloud.files))
        self.shot(w, 'complete')

    def test_brief_timer_and_report(self):
        w = self.win
        w.brief_editor.toggle_expanded()
        self.shot(w, 'brief')
        w.brief_editor.toggle_expanded()
        w.start_clickup_timer('0-0')
        self.wait(lambda: w.active_timer_task_id == '0-0')
        self.shot(w, 'timer')
        w.stop_clickup_timer()
        self.wait(lambda: not w.active_timer_task_id and not w.timer_action_pending)
        dlg = TimeReportDialog(w)
        dlg.show()
        dlg.fetch()
        self.wait(lambda: dlg.thread is not None and not dlg.thread.isRunning() and dlg.table.rowCount() == 3)
        self.shot(dlg, 'time-report')
        dlg.close()
        dlg.deleteLater()
        self.assertEqual(len(w.demo_tasks.entries), 1)

    def test_disabled_folders(self):
        w = self.win
        w.chk_output.setChecked(False)
        w.chk_source.setChecked(False)
        w.btn_preview_sync.click()
        self.assertFalse(w._sync_pending)
        self.assertIn('Нет выбранных папок', w.status_indicator.text())
