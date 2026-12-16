import json
import os
from unittest.mock import patch
from PyQt6.QtCore import QDate
from PyQt6.QtWidgets import QApplication
from droplink.brief import BriefStore, project_key
from droplink.brief_view import BriefEditor
from tests.support import OfflineTemporaryTest


class BriefTests(OfflineTemporaryTest):
    @classmethod
    def setUpClass(cls):
        os.environ['QT_QPA_PLATFORM'] = 'offscreen'
        cls.app = QApplication.instance() or QApplication([])

    def editor(self):
        editor = BriefEditor(self.directory / 'briefs')
        self.addCleanup(editor.deleteLater)
        self.addCleanup(editor.save_timer.stop)
        return editor

    def test_switch_reload_calendar_and_hidden_notes(self):
        editor = self.editor()
        a = {'local_root_path': str(self.directory / '2026' / 'A')}
        b = {'local_root_path': str(self.directory / '2025' / 'A')}
        editor.select_project('A', a)
        self.assertEqual(editor.controls['purpose'].text(), '')
        editor.controls['description'].setPlainText('Рабочий текст')
        editor.controls['discrepancy'].setPlainText('Фасад частично устарел')
        editor.controls['actuality'].setCurrentText('Полное соответствие')
        self.assertTrue(editor.discrepancy_body.isHidden())
        editor.deadline.setDate(QDate(2026, 10, 20))
        editor.select_project('A', b)
        self.assertEqual(editor.controls['description'].toPlainText(), '')
        editor.select_project('A renamed', a)
        self.assertEqual(editor.controls['description'].toPlainText(), 'Рабочий текст')
        self.assertEqual(editor.deadline.date(), QDate(2026, 10, 20))
        self.assertEqual(editor.controls['discrepancy'].toPlainText(), 'Фасад частично устарел')
        editor.deadline.setDate(editor.deadline.minimumDate())
        self.assertTrue(editor.flush())
        saved = BriefStore(self.directory / 'briefs').load(project_key('A', a))
        self.assertEqual(saved['deadline'], '')
        self.assertEqual(saved['description'], 'Рабочий текст')
        self.assertTrue(saved['history'])
        self.assertFalse((self.directory / '2026').exists())

    def test_failed_write_preserves_old_file_and_dirty_draft(self):
        store = BriefStore(self.directory / 'briefs')
        key = project_key('A', {})
        store.change(key, 'description', 'old', 'Описание')
        store.flush()
        previous = store.path(key).read_bytes()
        store.change(key, 'description', 'new', 'Описание')
        with patch('droplink.brief.os.replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError): store.flush()
        self.assertEqual(store.path(key).read_bytes(), previous)
        self.assertIn(key, store.dirty)
        store.flush()
        self.assertEqual(BriefStore(store.directory).load(key)['description'], 'new')

    def test_corrupt_file_not_overwritten(self):
        store = BriefStore(self.directory)
        key = project_key('A', {})
        store.path(key).write_text('{broken', encoding='utf-8')
        with self.assertRaises(ValueError): store.load(key)
        store.flush()
        self.assertEqual(store.path(key).read_text(encoding='utf-8'), '{broken')

    def test_links_do_not_execute_markup_or_open_nonweb_urls(self):
        editor = self.editor()
        editor.select_project('A', {})
        editor.controls['links'].setPlainText('<script> — https://example.com\nfile:///C:/file\nhttps://example.com')
        self.assertIn('&lt;script&gt;', editor.link_list.text())
        self.assertEqual(editor.link_list.text().count('<a '), 1)
        with patch('droplink.brief_view.QDesktopServices.openUrl') as opening:
            editor.open_link('file:///C:/file')
            opening.assert_not_called()
            editor.open_link('https://example.com')
            opening.assert_called_once()

    def test_expand_preserves_text_and_selection(self):
        editor = self.editor()
        editor.select_project('A', {})
        editor.controls['description'].setPlainText('Текст')
        editor.toggle_expanded()
        editor.toggle_expanded()
        self.assertEqual(editor.controls['description'].toPlainText(), 'Текст')
        self.assertFalse(editor.expanded)
