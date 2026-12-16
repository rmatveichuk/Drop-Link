"""Main window and settings dialog."""

import os
import time
import urllib.parse
from copy import deepcopy
from datetime import datetime

import dropbox
from PyQt6.QtCore import QThread, pyqtSignal, pyqtSlot, QTimer, Qt, QSize
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLineEdit, QPushButton, QTextEdit, QLabel, QTableWidget,
    QTableWidgetItem, QHeaderView, QFileDialog, QDialog,
    QFormLayout, QMessageBox, QSystemTrayIcon, QMenu, QStyle,
    QProgressBar, QFrame, QScrollArea, QGridLayout, QCheckBox, QComboBox,
    QTreeWidget, QTreeWidgetItem, QInputDialog
)
from PyQt6.QtGui import QIcon, QFont, QColor, QAction, QPixmap

from .config import ConfigManager, ConfigError
from .runtime import resource_path
from .main_view import set_project_heading
from .sync import SyncWorker
from .clickup import ClickUpClient, ClickUpTaskWorker, assigned_to
from .navigation import project_year, local_roots, matching_local_projects, active_project_names
from .project_paths import parse_multi_project_folder
from .dropbox_paths import get_dropbox_project_root, get_existing_dropbox_folder, ensure_dropbox_project_folders, resolve_existing_project
from .ui_support import (
    NumericTableWidgetItem, PreviewLoader, load_scaled_image,
    get_avatar_pixmap, get_status_icon, get_play_icon, get_stop_icon,
)


class SettingsDialog(QDialog):
    def __init__(self, parent=None, current_settings=None):
        super().__init__(parent)
        self.settings = deepcopy(current_settings or {})
        self.init_ui()

    def init_ui(self):
        self.setWindowTitle("Настройки приложения")
        self.setMinimumWidth(500)
        self.setStyleSheet("""
            QDialog {
                background-color: #202020;
                color: #ffffff;
            }
            QLabel {
                color: #b3b3b3;
                font-size: 12px;
            }
            QLineEdit {
                background-color: #2d2d2d;
                border: 1px solid #3d3d3d;
                border-radius: 6px;
                color: #ffffff;
                padding: 6px;
                font-size: 12px;
            }
            QLineEdit:focus {
                border: 1px solid #3b6ebb;
            }
            QPushButton {
                background-color: #3b6ebb;
                color: #ffffff;
                border: none;
                border-radius: 6px;
                padding: 8px 16px;
                font-weight: bold;
            }
            QPushButton:hover {
                background-color: #4c82d4;
            }
            QPushButton#btnCancel {
                background-color: #2d2d2d;
                border: 1px solid #3d3d3d;
            }
            QPushButton#btnCancel:hover {
                background-color: #3d3d3d;
            }
        """)

        layout = QVBoxLayout()
        form_layout = QFormLayout()

        # Базовая локальная папка
        self.local_dir_edit = QLineEdit(self.settings.get("base_local_dir", ""))
        btn_browse = QPushButton("Обзор...")
        btn_browse.setStyleSheet("padding: 5px; font-weight: normal; background-color: #2d2d2d; border: 1px solid #3d3d3d;")
        btn_browse.clicked.connect(self.browse_local_dir)
        
        local_dir_layout = QHBoxLayout()
        local_dir_layout.addWidget(self.local_dir_edit)
        local_dir_layout.addWidget(btn_browse)
        form_layout.addRow("Локальный корень (base_local_dir):", local_dir_layout)

        self.roots_edit = QTextEdit()
        self.roots_edit.setPlainText("\n".join(local_roots(self.settings)))
        self.roots_edit.setMaximumHeight(90)
        self.roots_edit.setToolTip("По одному полному пути на строку, например E:\\Work\\Demo Studio\\2025 и E:\\Work\\Demo Studio\\2026. Существующие проекты не перемещаются.")
        form_layout.addRow("Корни всех лет (по строкам):", self.roots_edit)

        # Общая папка в Dropbox
        self.shared_folder_edit = QLineEdit(self.settings.get("dropbox_shared_folder", ""))
        form_layout.addRow("Папка в Dropbox (shared_folder):", self.shared_folder_edit)

        # Dropbox App Key
        self.app_key_edit = QLineEdit(self.settings.get("dropbox_app_key", ""))
        form_layout.addRow("Dropbox App Key:", self.app_key_edit)

        # Dropbox App Secret
        self.app_secret_edit = QLineEdit(self.settings.get("dropbox_app_secret", ""))
        self.app_secret_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form_layout.addRow("Dropbox App Secret:", self.app_secret_edit)

        # Dropbox Refresh Token
        self.refresh_token_edit = QLineEdit(self.settings.get("dropbox_refresh_token", ""))
        self.refresh_token_edit.setEchoMode(QLineEdit.EchoMode.Password)
        form_layout.addRow("Dropbox Refresh Token:", self.refresh_token_edit)

        # Интервал синхронизации
        self.interval_edit = QLineEdit(str(self.settings.get("sync_interval_minutes", 5)))
        form_layout.addRow("Интервал синхронизации (мин):", self.interval_edit)

        layout.addLayout(form_layout)

        # Разделитель ClickUp
        divider = QFrame()
        divider.setFrameShape(QFrame.Shape.HLine)
        divider.setStyleSheet("background-color: #3d3d3d; max-height: 1px; margin-top: 10px; margin-bottom: 10px;")
        layout.addWidget(divider)

        clickup_title = QLabel("Настройки ClickUp API & Time Tracker:")
        clickup_title.setStyleSheet("font-size: 13px; font-weight: bold; color: #ffffff;")
        layout.addWidget(clickup_title)

        clickup_form = QFormLayout()
        
        self.clickup_enabled_chk = QCheckBox("Включить интеграцию с ClickUp")
        self.clickup_enabled_chk.setChecked(self.settings.get("clickup_enabled", True))
        clickup_form.addRow("", self.clickup_enabled_chk)

        self.clickup_key_edit = QLineEdit(self.settings.get("clickup_api_key", ""))
        self.clickup_key_edit.setEchoMode(QLineEdit.EchoMode.Password)
        clickup_form.addRow("ClickUp API Key (pk_...):", self.clickup_key_edit)

        self.clickup_team_edit = QLineEdit(self.settings.get("clickup_team_id", "3671149"))
        clickup_form.addRow("ClickUp Team ID:", self.clickup_team_edit)

        btn_test_clickup = QPushButton("Проверить подключение ClickUp")
        btn_test_clickup.setStyleSheet("background-color: #2d2d2d; border: 1px solid #3d3d3d; font-weight: normal;")
        btn_test_clickup.clicked.connect(self.test_clickup_connection)
        clickup_form.addRow("", btn_test_clickup)

        layout.addLayout(clickup_form)

        # Описание как получить токены
        info_label = QLabel(
            "Инструкция по получению Refresh Token находится в комментариях к коду app.py.\n"
            "Вам необходимо создать scoped app в консоли разработчика Dropbox с нужными правами."
        )
        info_label.setStyleSheet("color: #888888; font-size: 10px; margin-top: 10px;")
        layout.addWidget(info_label)

        # Кнопки действия
        btn_layout = QHBoxLayout()
        btn_save = QPushButton("Сохранить")
        btn_save.clicked.connect(self.save_settings)
        btn_cancel = QPushButton("Отмена")
        btn_cancel.setObjectName("btnCancel")
        btn_cancel.clicked.connect(self.reject)
        
        btn_layout.addStretch()
        btn_layout.addWidget(btn_cancel)
        btn_layout.addWidget(btn_save)
        layout.addLayout(btn_layout)

        self.setLayout(layout)

    def test_clickup_connection(self):
        api_key = self.clickup_key_edit.text().strip()
        team_id = self.clickup_team_edit.text().strip()
        if not api_key:
            QMessageBox.warning(self, "Ошибка", "Введите ClickUp API Key.")
            return
        client = ClickUpClient(api_key, team_id)
        try:
            user_data = client.get_user()
            username = user_data.get("user", {}).get("username", "Unknown")
            email = user_data.get("user", {}).get("email", "")
            teams_data = client.get_teams()
            teams_list = [t.get("name") for t in teams_data.get("teams", [])]
            msg = f"Успешное подключение к ClickUp!\n\nПользователь: {username} ({email})\nДоступные команды: {', '.join(teams_list)}"
            QMessageBox.information(self, "ClickUp API Test", msg)
        except Exception as e:
            QMessageBox.critical(self, "Ошибка ClickUp API", f"Не удалось подключиться к ClickUp:\n{e}")

    def browse_local_dir(self):
        dir_path = QFileDialog.getExistingDirectory(self, "Выберите локальную корневую папку", self.local_dir_edit.text())
        if dir_path:
            self.local_dir_edit.setText(dir_path.replace("/", "\\"))

    def save_settings(self):
        roots = [line.strip() for line in self.roots_edit.toPlainText().splitlines() if line.strip()]
        if any(not os.path.isabs(root) for root in roots):
            QMessageBox.warning(self, "Локальные корни", "Укажите полные пути к папкам.")
            return
        self.settings["local_roots"] = roots
        self.settings["base_local_dir"] = self.local_dir_edit.text()
        self.settings["dropbox_shared_folder"] = self.shared_folder_edit.text()
        self.settings["dropbox_app_key"] = self.app_key_edit.text()
        self.settings["dropbox_app_secret"] = self.app_secret_edit.text()
        self.settings["dropbox_refresh_token"] = self.refresh_token_edit.text()
        self.settings["clickup_api_key"] = self.clickup_key_edit.text().strip()
        self.settings["clickup_team_id"] = self.clickup_team_edit.text().strip()
        self.settings["clickup_enabled"] = self.clickup_enabled_chk.isChecked()
        try:
            interval = int(self.interval_edit.text())
            if not 1 <= interval <= 35791:
                raise ValueError
        except ValueError:
            QMessageBox.warning(self, "Интервал", "Укажите интервал от 1 до 35791 минут.")
            return
        self.settings["sync_interval_minutes"] = interval
        self.accept()

class MainWindow(QMainWindow):
    trigger_sync_signal = pyqtSignal(dict, list)
    trigger_clickup_fetch_signal = pyqtSignal(dict, str)
    trigger_clickup_start_timer_signal = pyqtSignal(dict, str)
    trigger_clickup_stop_timer_signal = pyqtSignal(dict)

    def __init__(self, *, auto_sync_enabled=True):
        super().__init__()
        self.auto_sync_enabled = auto_sync_enabled
        self.config = ConfigManager.load_config()
        self._sync_pending = False
        self.last_report = None
        self.preview_thread = None
        self.current_sidebar_project = None
        
        # Загрузчик превью
        self.preview_loader = PreviewLoader()
        self.preview_loader.preview_ready.connect(self.on_preview_ready)
        
        # Настройка фонового потока
        self.sync_thread = QThread()
        self.worker = SyncWorker()
        self.worker.moveToThread(self.sync_thread)
        
        # Соединение сигналов воркера
        self.worker.log_message.connect(self.append_log)
        self.worker.report_ready.connect(self.set_report)
        self.worker.sync_finished.connect(self.on_sync_finished)
        self.worker.project_status_changed.connect(self.update_project_table_status)
        self.worker.progress_changed.connect(self.update_progress)
        self.trigger_sync_signal.connect(self.worker.run_sync)
        
        self.sync_thread.start()

        # Настройка фонового потока ClickUp
        self.clickup_thread = QThread()
        self.clickup_worker = ClickUpTaskWorker()
        self.clickup_worker.moveToThread(self.clickup_thread)

        self.trigger_clickup_fetch_signal.connect(self.clickup_worker.fetch_tasks)
        self.trigger_clickup_start_timer_signal.connect(self.clickup_worker.start_timer)
        self.trigger_clickup_stop_timer_signal.connect(self.clickup_worker.stop_timer)

        self.clickup_worker.tasks_loaded.connect(self.on_clickup_tasks_loaded, Qt.ConnectionType.QueuedConnection)
        self.clickup_worker.action_finished.connect(self.on_clickup_action_finished, Qt.ConnectionType.QueuedConnection)
        self.clickup_worker.error_occurred.connect(self.on_clickup_error, Qt.ConnectionType.QueuedConnection)

        self.clickup_thread.start()

        self.active_timer_task_id = None
        self.active_timer_start_sec = 0
        self.last_timer_task_id = None
        self.last_timer_caption = ''
        self.last_timer_elapsed = 0
        self.timer_action_pending = None
        self.timer_state_uncertain = False

        self.clickup_timer_ticker = QTimer(self)
        self.clickup_timer_ticker.setInterval(1000)
        self.clickup_timer_ticker.timeout.connect(self.update_clickup_live_timer)

        self.init_ui()

        # Таймер автоматической синхронизации
        self.sync_timer = QTimer(self)
        self.sync_timer.timeout.connect(self.auto_sync)
        self.update_timer_interval()

        # Запуск первичной синхронизации при старте
        if self.auto_sync_enabled and self.is_dropbox_configured():
            QTimer.singleShot(1000, self.auto_sync)

        from .mcp_host import McpHost
        from . import config as config_module
        try:
            self.mcp_host = None if getattr(self, "offline_demo", False) else McpHost(self, config_module.CONFIG_FILE)
        except RuntimeError as error:
            self.mcp_host = None
            self.append_log(str(error))

    def init_ui(self):
        from .main_view import build_main_view
        build_main_view(self)
        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        self.init_tray()
        self.populate_project_table()

    def toggle_log(self):
        visible = self.log_view.isHidden()
        self.log_view.setVisible(visible)
        self.log_button.setText("Журнал −" if visible else "Журнал +")

    def open_time_report(self):
        from .time_report_view import TimeReportDialog
        dialog = TimeReportDialog(self)
        dialog.exec()
        dialog.deleteLater()

    def configure_mcp_access(self):
        name = self.current_sidebar_project
        if not self.mcp_host or not name:
            QMessageBox.information(self, "MCP", "Выберите проект. MCP по умолчанию работает только на чтение.")
            return
        project = self.config['projects'][name]
        dialog = QDialog(self)
        dialog.setWindowTitle('Доступ MCP к выбранному проекту')
        layout = QVBoxLayout(dialog)
        label = QLabel(f"{name}\n\nПК: {project['local_root_path']}\nDropbox: {project['dropbox_root_path']}\n\nЧтение доступно по умолчанию. Разрешения записи действуют до закрытия приложения.")
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setWordWrap(True)
        layout.addWidget(label)
        brief_access = QCheckBox('Разрешить редактировать локальное ТЗ (без Dropbox и синхронизации)')
        brief_access.setChecked(self.mcp_host.can_write_brief(name))
        sync_access = QCheckBox('Разрешить менять настройки проекта и добавлять отсутствующие файлы')
        sync_access.setChecked(self.mcp_host.can_write(name))
        layout.addWidget(brief_access)
        layout.addWidget(sync_access)
        buttons = QHBoxLayout()
        cancel, save = QPushButton('Отмена'), QPushButton('Применить')
        cancel.clicked.connect(dialog.reject)
        save.clicked.connect(dialog.accept)
        buttons.addWidget(cancel)
        buttons.addWidget(save)
        layout.addLayout(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            if brief_access.isChecked(): self.mcp_host.grant_brief(name)
            else: self.mcp_host.brief_grants.pop(name, None)
            if sync_access.isChecked(): self.mcp_host.grant(name)
            else: self.mcp_host.grants.pop(name, None)
            self.append_log(f"MCP: разрешения обновлены для проекта '{name}'.")

    def open_add_project_dialog(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Добавить проект")
        dialog.setMinimumWidth(640)
        dialog.setStyleSheet(self.styleSheet())
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Ссылка на существующий проект Dropbox (/work/ или общая ссылка)"))
        url = QLineEdit()
        url.setPlaceholderText("https://www.dropbox.com/…")
        layout.addWidget(url)
        layout.addWidget(QLabel("Корень для новой локальной папки. Существующую ищем во всех годах."))
        roots = QComboBox()
        roots.addItems(local_roots(self.config["settings"], self.config["projects"]))
        layout.addWidget(roots)
        note = QLabel("Сохраняются разбор составного номера, поиск папки и создание отсутствующих Output / Project / Source. После привязки запускается синхронизация проекта.")
        note.setWordWrap(True)
        layout.addWidget(note)
        actions = QHBoxLayout()
        cancel = QPushButton("Отмена")
        cancel.clicked.connect(dialog.reject)
        submit = QPushButton("Связать и синхронизировать")
        def link():
            if not roots.currentText():
                QMessageBox.warning(dialog, "Локальная папка", "Добавьте локальный корень в настройках.")
                return
            self.url_input.setText(url.text())
            self._link_target_root = roots.currentText()
            submit.setEnabled(False)
            try:
                self.link_and_sync_project()
                if not self.url_input.text():
                    dialog.accept()
            finally:
                self._link_target_root = None
                submit.setEnabled(True)
        submit.clicked.connect(link)
        actions.addStretch()
        actions.addWidget(cancel)
        actions.addWidget(submit)
        layout.addLayout(actions)
        dialog.exec()

    def set_current_project_active(self, active):
        name = self.current_sidebar_project
        if not name:
            return
        if not active and self.active_timer_task_id:
            QMessageBox.information(self, "Таймер ClickUp", "Сначала остановите текущий таймер ClickUp.")
            self.active_checkbox.blockSignals(True)
            self.active_checkbox.setChecked(True)
            self.active_checkbox.blockSignals(False)
            return
        candidate = deepcopy(self.config)
        candidate["projects"][name]["active"] = active
        if not ConfigManager.save_user_config(candidate):
            QMessageBox.critical(self, "Ошибка сохранения", ConfigManager.last_error)
            self.load_project_into_sidebar(name)
            return
        self.config = candidate
        self.filter_projects()
        if self._sync_pending or self.worker.is_running:
            self.append_log("Активность изменена для следующих запусков. Текущий запуск завершает ранее выбранные папки.")

    def init_tray(self):
        self.tray_icon = QSystemTrayIcon(self)
        
        icon_path = resource_path("icon.ico")
        if os.path.exists(icon_path):
            self.tray_icon.setIcon(QIcon(icon_path))
        else:
            self.tray_icon.setIcon(self.style().standardIcon(QStyle.StandardPixmap.SP_ComputerIcon))
        
        tray_menu = QMenu()
        restore_action = QAction("Открыть окно", self)
        restore_action.triggered.connect(self.showNormal)
        
        sync_action = QAction("Синхронизировать сейчас", self)
        sync_action.triggered.connect(self.manual_sync_all)
        
        exit_action = QAction("Выход", self)
        exit_action.triggered.connect(self.close_app)
        
        tray_menu.addAction(restore_action)
        tray_menu.addAction(sync_action)
        tray_menu.addSeparator()
        tray_menu.addAction(exit_action)
        
        self.tray_icon.setContextMenu(tray_menu)
        self.tray_icon.show()
        
        self.tray_icon.activated.connect(self.on_tray_activated)

    def on_tray_activated(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            if self.isMinimized():
                self.showNormal()
                self.activateWindow()
            elif not self.isVisible():
                self.showNormal()
                self.activateWindow()
            elif not self.isActiveWindow():
                self.raise_()
                self.activateWindow()
            else:
                self.hide()

    def closeEvent(self, event):
        """Перехват закрытия окна - сворачиваем в трей."""
        if self.tray_icon.isVisible():
            self.hide()
            self.tray_icon.showMessage(
                "Drop Link",
                "Приложение свернуто в трей и продолжает работу.",
                QSystemTrayIcon.MessageIcon.Information,
                3000
            )
            event.ignore()
        else:
            event.accept()

    def close_app(self):
        if not self.brief_editor.flush():
            self.showNormal()
            QMessageBox.warning(self, 'ТЗ не сохранено', 'Не удалось сохранить локальное ТЗ. Освободите место или восстановите доступ к папке приложения и повторите сохранение. Приложение остаётся открытым.')
            return
        if getattr(self, 'mcp_host', None):
            self.mcp_host.close()
        for report_thread in self.findChildren(QThread):
            if report_thread.isRunning():
                report_thread.wait()
        self.tray_icon.hide()
        self.sync_thread.quit()
        self.sync_thread.wait()
        self.clickup_thread.quit()
        self.clickup_thread.wait()
        QApplication.quit()

    def is_dropbox_configured(self):
        settings = self.config["settings"]
        return bool(settings.get("dropbox_app_key") and settings.get("dropbox_app_secret") and settings.get("dropbox_refresh_token"))

    def update_timer_interval(self):
        interval_min = self.config["settings"].get("sync_interval_minutes", 5)
        self.sync_timer.setInterval(interval_min * 60 * 1000)
        if self.auto_sync_enabled:
            self.sync_timer.start()

    def open_settings(self):
        dialog = SettingsDialog(self, self.config["settings"])
        if dialog.exec() == QDialog.DialogCode.Accepted:
            candidate = deepcopy(self.config)
            candidate["settings"] = dialog.settings
            if not ConfigManager.save_user_config(candidate):
                QMessageBox.critical(self, "Ошибка сохранения", ConfigManager.last_error)
                return
            self.config = candidate
            self.update_timer_interval()
            self.append_log("Настройки сохранены. Интервал синхронизации обновлен.")
            if self.current_sidebar_project:
                self.load_clickup_for_project(self.current_sidebar_project)

    def get_project_folders_status_text(self, proj_data):
        folders = proj_data.get("folders", {})
        parts = []
        for f_name in ["Output", "Project", "Source"]:
            f_data = folders.get(f_name, {"enabled": False, "direction": "upload"})
            enabled = f_data.get("enabled", False)
            direction = f_data.get("direction", "upload")
            arrow = "➔" if direction == "upload" else "⬅"
            if enabled:
                parts.append(f"{f_name} {arrow}")
            else:
                parts.append(f"{f_name} {arrow} (Выкл)")
        return " | ".join(parts)

    def populate_project_table(self):
        selected = self.current_sidebar_project
        self.table.blockSignals(True)
        sorting_was_enabled = self.table.isSortingEnabled()
        self.table.setSortingEnabled(False)
        self.table.setRowCount(0)
        for proj_name, proj_data in reversed(list(self.config["projects"].items())):
            row = self.table.rowCount()
            self.table.insertRow(row)
            
            self.table.setItem(row, 0, NumericTableWidgetItem(proj_name))
            
            local_root = proj_data.get("local_root_path", proj_data.get("local_path", ""))
            self.table.setItem(row, 1, QTableWidgetItem(local_root))
            
            status_text = self.get_project_folders_status_text(proj_data)
            self.table.setItem(row, 2, QTableWidgetItem(status_text))
            
        self.table.setSortingEnabled(sorting_was_enabled)
        self.table.blockSignals(False)
        previous_year = self.year_filter.currentData()
        self.year_filter.blockSignals(True)
        self.year_filter.clear()
        self.year_filter.addItem("Все годы", "")
        for year in sorted({project_year(p) for p in self.config["projects"].values()}, reverse=True):
            self.year_filter.addItem(year, year)
        index = self.year_filter.findData(previous_year)
        self.year_filter.setCurrentIndex(max(0, index))
        self.year_filter.blockSignals(False)
        self.filter_projects()
        for row in range(self.table.rowCount()):
            if self.table.item(row, 0).text() == selected:
                self.table.selectRow(row)
                break
        else:
            self.on_table_selection_changed()

    def on_table_selection_changed(self):
        selected_items = self.table.selectedItems()
        if not selected_items:
            self.brief_editor.select_project(None, {})
            self.sidebar_placeholder.setVisible(True)
            self.sidebar_scroll.setVisible(False)
            self.preview_placeholder.setVisible(True)
            self.preview_scroll.setVisible(False)
            self.clickup_placeholder.setText("Выберите проект из таблицы\nдля загрузки задач ClickUp")
            self.clickup_placeholder.setVisible(True)
            self.clickup_tree.setVisible(False)
            self.current_sidebar_project = None
            set_project_heading(self)
            self.active_checkbox.setEnabled(False)
            return
            
        row = selected_items[0].row()
        project_name = self.table.item(row, 0).text()
        self.brief_editor.select_project(project_name, self.config['projects'][project_name])
        self.sidebar_placeholder.setVisible(False)
        self.sidebar_scroll.setVisible(True)
        self.preview_placeholder.setVisible(False)
        self.preview_scroll.setVisible(True)
        self.load_project_into_sidebar(project_name)
        self.load_clickup_for_project(project_name)

    # =====================================================================
    # Методы работы с ClickUp
    # =====================================================================
    def format_time_ms(self, ms: int) -> str:
        if not ms or ms <= 0:
            return "Add time"
        total_sec = ms // 1000
        hours = total_sec // 3600
        mins = (total_sec % 3600) // 60
        if hours > 0:
            return f"{hours}h {mins}m"
        return f"{mins}m"

    def format_stopwatch_sec(self, seconds: int) -> str:
        hours = seconds // 3600
        mins = (seconds % 3600) // 60
        secs = seconds % 60
        if hours > 0:
            return f"{hours}:{mins:02d}:{secs:02d}"
        return f"{mins}:{secs:02d}"

    def refresh_clickup_tasks(self):
        if getattr(self, "current_sidebar_project", None):
            self.load_clickup_for_project(self.current_sidebar_project)

    def load_clickup_for_project(self, project_name):
        self.clickup_user_id = None
        self.raw_clickup_tasks = []
        self.clickup_tree.clear()
        settings = self.config["settings"]
        if not settings.get("clickup_enabled", True):
            self.clickup_placeholder.setText("Интеграция ClickUp отключена в настройках")
            self.clickup_placeholder.setVisible(True)
            self.clickup_tree.setVisible(False)
            return

        api_key = settings.get("clickup_api_key", "").strip()
        team_id = settings.get("clickup_team_id", "").strip()
        if not api_key or not team_id:
            self.clickup_placeholder.setText("Укажите ClickUp API Key в Настройках")
            self.clickup_placeholder.setVisible(True)
            self.clickup_tree.setVisible(False)
            return

        self.clickup_placeholder.setText("Загрузка задач ClickUp...")
        self.clickup_placeholder.setVisible(True)
        self.clickup_tree.setVisible(False)
        self.clickup_title.setText("ClickUp")
        self.clickup_title.setToolTip(project_name)

        self.trigger_clickup_fetch_signal.emit(settings, project_name)

    def on_only_my_tasks_toggled(self, checked):
        if getattr(self, "raw_clickup_tasks", None):
            self.render_clickup_tree_items()

    def is_task_assigned_to_me(self, task_data):
        return assigned_to(task_data, getattr(self, "clickup_user_id", None))

    @pyqtSlot(str, list, dict, object)
    def on_clickup_tasks_loaded(self, project_name, tasks, current_timer_data, viewer_id=None):
        try:
            if self.timer_action_pending:
                return
            if getattr(self, "current_sidebar_project", None) != project_name:
                return

            self.clickup_user_id = viewer_id
            self.raw_clickup_tasks = tasks
            self.raw_clickup_timer = current_timer_data
            self.timer_state_uncertain = False
            self.render_clickup_tree_items()
        except Exception as e:
            self.append_log(f"Ошибка отображения задач ClickUp: {e}")
            import traceback
            traceback.print_exc()

    def render_clickup_tree_items(self):
        project_name = getattr(self, "current_sidebar_project", None)
        tasks = getattr(self, "raw_clickup_tasks", []) or []
        current_timer_data = getattr(self, "raw_clickup_timer", {}) or {}
        only_my = self.chk_only_my_tasks.isChecked()

        self.clickup_tree.clear()

        active_task_id = None
        active_start_time = 0
        if current_timer_data and current_timer_data.get("task"):
            active_task_id = current_timer_data.get("task", {}).get("id")
            start_str = current_timer_data.get("start", 0)
            try:
                active_start_time = int(start_str) // 1000
            except (ValueError, TypeError):
                active_start_time = int(time.time())

        self.active_timer_task_id = active_task_id
        self.active_timer_start_sec = active_start_time
        if active_task_id:
            self.last_timer_task_id = active_task_id
            self.last_timer_caption = current_timer_data.get('task', {}).get('name') or str(active_task_id)
            self.clickup_timer_ticker.start()
        else:
            self.clickup_timer_ticker.stop()
        self.update_header_timer()

        if not tasks:
            self.clickup_placeholder.setText(f"Задачи для '{project_name}' в ClickUp не найдены")
            self.clickup_placeholder.setVisible(True)
            self.clickup_tree.setVisible(False)
            return

        parents = [t for t in tasks if not t.get("parent")]
        subtasks = [t for t in tasks if t.get("parent")]

        if only_my:
            my_subtasks = [st for st in subtasks if self.is_task_assigned_to_me(st)]
            my_subtasks_parent_ids = {st.get("parent") for st in my_subtasks}
            filtered_parents = [p for p in parents if self.is_task_assigned_to_me(p) or p.get("id") in my_subtasks_parent_ids]
            filtered_subtasks = my_subtasks
        else:
            filtered_parents = parents
            filtered_subtasks = subtasks

        if not filtered_parents and not filtered_subtasks:
            self.clickup_placeholder.setText("Нет задач, назначенных на вас\n(снимите галочку 'Только мои')")
            self.clickup_placeholder.setVisible(True)
            self.clickup_tree.setVisible(False)
            return

        self.clickup_placeholder.setVisible(False)
        self.clickup_tree.setVisible(True)

        item_map = {}

        for t in filtered_parents:
            item = self.create_tree_item_for_task(t, active_task_id, active_start_time)
            self.clickup_tree.addTopLevelItem(item)
            self.attach_widgets_to_item(item)
            item_map[t["id"]] = item
            item.setExpanded(True)

        for st in filtered_subtasks:
            parent_id = st.get("parent")
            parent_item = item_map.get(parent_id)
            item = self.create_tree_item_for_task(st, active_task_id, active_start_time)
            if parent_item:
                parent_item.addChild(item)
                self.attach_widgets_to_item(item)
                parent_item.setExpanded(True)
            else:
                self.clickup_tree.addTopLevelItem(item)
                self.attach_widgets_to_item(item)

        if active_task_id:
            self.clickup_timer_ticker.start()
        else:
            self.clickup_timer_ticker.stop()

    def create_tree_item_for_task(self, task_data, active_task_id, active_start_time):
        task_id = task_data.get("id")
        name = task_data.get("name", "Unnamed")
        time_spent = task_data.get("time_spent", 0)
        is_active = (task_id == active_task_id)

        item = QTreeWidgetItem()
        item.setText(0, name)
        item.task_id = task_id
        item.is_active = is_active

        # Status Icon
        status_data = task_data.get("status", {})
        status_name = status_data.get("status", "").upper()
        status_color = status_data.get("color", "#87909e")
        if status_color:
            icon = get_status_icon(status_color)
            item.setIcon(0, icon)
        
        if status_name:
            item.setToolTip(0, f"[{status_name}] {name}")
        else:
            item.setToolTip(0, name)

        # Assignee
        assignees = task_data.get("assignees", [])
        if assignees and isinstance(assignees[0], dict):
            user = assignees[0]
            username = str(user.get("username", "??"))
            initials = str(user.get("initials", username[:2]))
            bg_color = str(user.get("color", "#3b6ebb"))
            pix = get_avatar_pixmap(initials, bg_color, size=20)
            lbl_ass = QLabel()
            lbl_ass.setPixmap(pix)
            lbl_ass.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_ass.setToolTip(f"Assignee: {username}")
            item.lbl_ass = lbl_ass
        else:
            item.lbl_ass = None

        # PM
        pm_user = None
        for cf in task_data.get("custom_fields", []):
            if "Project Manager" in cf.get("name", "") and cf.get("value"):
                vals = cf.get("value")
                if isinstance(vals, list) and len(vals) > 0:
                    first_val = vals[0]
                    if isinstance(first_val, dict):
                        pm_user = first_val
                    else:
                        pm_user = {"username": str(first_val), "initials": "PM", "color": "#9c27b0"}
                elif isinstance(vals, dict):
                    pm_user = vals
                elif isinstance(vals, (int, str)):
                    pm_user = {"username": str(vals), "initials": "PM", "color": "#9c27b0"}
                break

        if pm_user and isinstance(pm_user, dict):
            username = str(pm_user.get("username", "PM"))
            initials = str(pm_user.get("initials", username[:2]))
            bg_color = str(pm_user.get("color", "#9c27b0"))
            pix = get_avatar_pixmap(initials, bg_color, size=20)
            lbl_pm = QLabel()
            lbl_pm.setPixmap(pix)
            lbl_pm.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lbl_pm.setToolTip(f"Project Manager: {username}")
            item.lbl_pm = lbl_pm
        else:
            item.lbl_pm = None

        # Time Widget
        time_widget = QWidget()
        time_layout = QHBoxLayout(time_widget)
        time_layout.setContentsMargins(0, 0, 4, 0)
        time_layout.setSpacing(4)

        time_text = self.format_time_ms(time_spent)
        lbl_time = QLabel(time_text)
        lbl_time.setStyleSheet("font-size: 11px; color: #aaaaaa;")

        btn_action = QPushButton()
        btn_action.setCursor(Qt.CursorShape.PointingHandCursor)
        
        if is_active:
            elapsed = max(0, int(time.time()) - active_start_time)
            stopwatch_str = self.format_stopwatch_sec(elapsed)
            btn_action.setIcon(get_stop_icon(14))
            btn_action.setIconSize(QSize(14, 14))
            btn_action.setText(f" {stopwatch_str}")
            btn_w = 68 if elapsed >= 3600 else 54
            btn_action.setFixedSize(btn_w, 22)
            btn_action.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    color: #ffffff;
                    border: none;
                    font-size: 11px;
                    font-weight: bold;
                    padding: 0px;
                    margin: 0px;
                }
                QPushButton:hover {
                    background-color: rgba(255, 82, 82, 0.18);
                    border-radius: 4px;
                }
            """)
            btn_action.clicked.connect(self.stop_clickup_timer)
            lbl_time.setStyleSheet("font-size: 11px; color: #ff5252; font-weight: bold;")
        else:
            btn_action.setIcon(get_play_icon(16))
            btn_action.setIconSize(QSize(16, 16))
            btn_action.setText("")
            btn_action.setFixedSize(22, 22)
            btn_action.setToolTip("Запустить таймер ClickUp")
            btn_action.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    border: none;
                    padding: 0px;
                    margin: 0px;
                }
                QPushButton:hover {
                    background-color: rgba(255, 255, 255, 0.15);
                    border-radius: 4px;
                }
            """)
            btn_action.clicked.connect(lambda checked, tid=task_id: self.start_clickup_timer(tid))

        time_layout.addWidget(lbl_time)
        time_layout.addStretch()
        time_layout.addWidget(btn_action)

        item.time_widget = time_widget
        item.btn_action = btn_action
        item.lbl_time = lbl_time

        return item

    def attach_widgets_to_item(self, item):
        if getattr(item, "lbl_ass", None):
            self.clickup_tree.setItemWidget(item, 1, item.lbl_ass)
        if getattr(item, "lbl_pm", None):
            self.clickup_tree.setItemWidget(item, 2, item.lbl_pm)
        if getattr(item, "time_widget", None):
            self.clickup_tree.setItemWidget(item, 3, item.time_widget)

    def update_clickup_live_timer(self):
        self.update_header_timer()
        if not self.active_timer_task_id or not self.active_timer_start_sec:
            return
            
        elapsed = max(0, int(time.time()) - self.active_timer_start_sec)
        stopwatch_str = self.format_stopwatch_sec(elapsed)

        def update_item_rec(parent_item):
            count = parent_item.childCount() if parent_item else self.clickup_tree.topLevelItemCount()
            for i in range(count):
                item = parent_item.child(i) if parent_item else self.clickup_tree.topLevelItem(i)
                if getattr(item, "task_id", None) == self.active_timer_task_id:
                    if getattr(item, "is_active", False) and getattr(item, "btn_action", None):
                        btn = item.btn_action
                        btn.setText(f" {stopwatch_str}")
                        btn_w = 68 if elapsed >= 3600 else 54
                        if btn.width() != btn_w:
                            btn.setFixedSize(btn_w, 22)
                    return True
                if update_item_rec(item):
                    return True
            return False

        update_item_rec(None)

    def set_active_timer_ui(self, target_task_id, start_time_sec):
        self.active_timer_task_id = target_task_id
        self.active_timer_start_sec = start_time_sec

        if target_task_id:
            self.clickup_timer_ticker.start()
        else:
            self.clickup_timer_ticker.stop()

        def update_rec(parent_item):
            count = parent_item.childCount() if parent_item else self.clickup_tree.topLevelItemCount()
            for i in range(count):
                item = parent_item.child(i) if parent_item else self.clickup_tree.topLevelItem(i)
                task_id = getattr(item, "task_id", None)
                btn = getattr(item, "btn_action", None)
                lbl = getattr(item, "lbl_time", None)
                
                if btn:
                    if task_id == target_task_id and target_task_id is not None:
                        item.is_active = True
                        btn.setIcon(get_stop_icon(14))
                        btn.setIconSize(QSize(14, 14))
                        btn.setText(" 0:00")
                        btn.setFixedSize(54, 22)
                        btn.setStyleSheet("""
                            QPushButton {
                                background-color: transparent;
                                color: #ffffff;
                                border: none;
                                font-size: 11px;
                                font-weight: bold;
                                padding: 0px;
                                margin: 0px;
                            }
                            QPushButton:hover {
                                background-color: rgba(255, 82, 82, 0.18);
                                border-radius: 4px;
                            }
                        """)
                        try:
                            btn.clicked.disconnect()
                        except (TypeError, RuntimeError):
                            pass
                        btn.clicked.connect(self.stop_clickup_timer)
                        if lbl:
                            lbl.setStyleSheet("font-size: 11px; color: #ff5252; font-weight: bold;")
                    else:
                        item.is_active = False
                        btn.setIcon(get_play_icon(16))
                        btn.setIconSize(QSize(16, 16))
                        btn.setText("")
                        btn.setFixedSize(22, 22)
                        btn.setToolTip("Запустить таймер ClickUp")
                        btn.setStyleSheet("""
                            QPushButton {
                                background-color: transparent;
                                border: none;
                                padding: 0px;
                                margin: 0px;
                            }
                            QPushButton:hover {
                                background-color: rgba(255, 255, 255, 0.15);
                                border-radius: 4px;
                            }
                        """)
                        try:
                            btn.clicked.disconnect()
                        except (TypeError, RuntimeError):
                            pass
                        btn.clicked.connect(lambda checked, tid=task_id: self.start_clickup_timer(tid))
                        if lbl:
                            lbl.setStyleSheet("font-size: 11px; color: #aaaaaa;")
                update_rec(item)

        update_rec(None)
        self.update_header_timer()

    def update_header_timer(self):
        running = bool(self.active_timer_task_id)
        elapsed = max(0, int(time.time()) - self.active_timer_start_sec) if running else self.last_timer_elapsed
        hours, remainder = divmod(elapsed, 3600)
        minutes, seconds = divmod(remainder, 60)
        self.header_timer_time.setText(f'{hours:02}:{minutes:02}:{seconds:02}')
        self.header_timer_action.setIcon(get_stop_icon() if running else get_play_icon())
        configured = self.config['settings'].get('clickup_enabled', False) and bool(self.config['settings'].get('clickup_api_key'))
        self.header_timer_action.setEnabled(bool(configured and (running or self.last_timer_task_id) and not self.timer_action_pending and not self.timer_state_uncertain))
        caption = self.last_timer_caption or 'Сначала запустите задачу в ClickUp'
        hint = ('Остановить: ' if running else 'Продолжить: ') + caption
        if self.timer_action_pending:
            hint = 'Ожидается ответ ClickUp · ' + caption
        elif self.timer_state_uncertain:
            hint = 'Обновите задачи ClickUp для проверки таймера · ' + caption
        self.header_timer.setToolTip(hint)
        self.header_timer_action.setToolTip(hint)

    def toggle_header_timer(self):
        if self.timer_action_pending or self.timer_state_uncertain:
            return
        if self.active_timer_task_id:
            self.stop_clickup_timer()
        elif self.last_timer_task_id:
            self.start_clickup_timer(self.last_timer_task_id)

    def start_clickup_timer(self, task_id):
        if self.timer_action_pending or self.timer_state_uncertain:
            return
        caption = next((t.get('name', task_id) for t in getattr(self, 'raw_clickup_tasks', []) if t.get('id') == task_id), self.last_timer_caption if task_id == self.last_timer_task_id else task_id)
        self.timer_action_pending = ('start', task_id, caption, int(time.time()))
        self.update_header_timer()
        settings = self.config["settings"]
        self.append_log(f"Запуск таймера ClickUp для задачи {task_id}...")
        self.trigger_clickup_start_timer_signal.emit(settings, task_id)

    def stop_clickup_timer(self):
        if self.timer_action_pending or self.timer_state_uncertain or not self.active_timer_task_id:
            return
        self.timer_action_pending = ('stop', self.active_timer_task_id, self.last_timer_caption, self.active_timer_start_sec)
        self.update_header_timer()
        settings = self.config["settings"]
        self.append_log("Остановка таймера ClickUp...")
        self.trigger_clickup_stop_timer_signal.emit(settings)

    @pyqtSlot(bool, str, dict)
    def on_clickup_action_finished(self, success, action_type, data):
        pending = self.timer_action_pending
        self.timer_action_pending = None
        if success:
            if pending:
                self.last_timer_task_id, self.last_timer_caption = pending[1:3]
                if action_type == 'start':
                    try:
                        start = int((data.get('data') or data).get('start', pending[3] * 1000)) // 1000
                    except (TypeError, ValueError):
                        start = pending[3]
                    self.raw_clickup_timer = {'task': {'id': pending[1], 'name': pending[2]}, 'start': start * 1000}
                    self.set_active_timer_ui(pending[1], start)
                else:
                    self.last_timer_elapsed = max(0, int(time.time()) - pending[3])
                    self.raw_clickup_timer = {}
                    self.set_active_timer_ui(None, 0)
            self.append_log(f"ClickUp таймер успешно {'запущен' if action_type == 'start' else 'остановлен'}.")
        else:
            self.timer_state_uncertain = True
            err = data.get("error", "Unknown error")
            self.append_log(f"Ошибка управления таймером ClickUp: {err}")
            QMessageBox.warning(self, "Ошибка ClickUp", f"Не удалось выполнить операцию с таймером:\n{err}")
            if getattr(self, "current_sidebar_project", None):
                self.load_clickup_for_project(self.current_sidebar_project)
        self.update_header_timer()

    @pyqtSlot(str, str)
    def on_clickup_error(self, project_name, err_msg):
        self.append_log(f"Ошибка загрузки данных ClickUp: {err_msg}")
        if self.current_sidebar_project != project_name:
            return
        self.clickup_placeholder.setText(f"Ошибка ClickUp: {err_msg}")
        self.clickup_placeholder.setVisible(True)
        self.clickup_tree.setVisible(False)

    def load_project_into_sidebar(self, project_name):
        self.current_sidebar_project = project_name
        proj_data = self.config["projects"].get(project_name)
        if not proj_data:
            return
            
        set_project_heading(self, project_name)
        self.active_checkbox.blockSignals(True)
        self.active_checkbox.setChecked(proj_data.get("active", True))
        self.active_checkbox.setEnabled(True)
        self.active_checkbox.blockSignals(False)
        self.filter_projects()
        
        local_root = proj_data.get("local_root_path", "")
        dropbox_root = proj_data.get("dropbox_root_path", "")
        
        self.sidebar_path_local.setText(f"<b>ПК:</b> {local_root}")
        self.sidebar_path_cloud.setText(f"<b>Dropbox:</b> {dropbox_root}")
        self.sidebar_path_local.setToolTip(local_root)
        self.sidebar_path_cloud.setToolTip(dropbox_root)
        
        # Блокируем сигналы для предотвращения автосохранения
        self.chk_output.blockSignals(True)
        self.cb_output_dir.blockSignals(True)
        self.chk_project.blockSignals(True)
        self.cb_project_dir.blockSignals(True)
        self.chk_source.blockSignals(True)
        self.cb_source_dir.blockSignals(True)
        
        folders = proj_data.get("folders", {})
        
        # Output
        f_out = folders.get("Output", {"enabled": False, "direction": "upload"})
        self.chk_output.setChecked(f_out.get("enabled", False))
        self.cb_output_dir.setCurrentIndex(0 if f_out.get("direction", "upload") == "upload" else 1)
        
        # Project
        f_proj = folders.get("Project", {"enabled": False, "direction": "upload"})
        self.chk_project.setChecked(f_proj.get("enabled", False))
        self.cb_project_dir.setCurrentIndex(0 if f_proj.get("direction", "upload") == "upload" else 1)
        
        # Source
        f_src = folders.get("Source", {"enabled": False, "direction": "upload"})
        self.chk_source.setChecked(f_src.get("enabled", False))
        self.cb_source_dir.setCurrentIndex(0 if f_src.get("direction", "upload") == "upload" else 1)
        
        self.chk_output.blockSignals(False)
        self.cb_output_dir.blockSignals(False)
        self.chk_project.blockSignals(False)
        self.cb_project_dir.blockSignals(False)
        self.chk_source.blockSignals(False)
        self.cb_source_dir.blockSignals(False)
        
        # Запуск асинхронной загрузки превью
        self.preview_image.setText("Загрузка превью...")
        self.preview_files.setText("Поиск файлов...")
        
        local_output_path = os.path.join(local_root, "Output")
        self.preview_loader.load_preview(project_name, local_output_path)

    def save_sidebar_settings(self):
        if not getattr(self, "current_sidebar_project", None):
            return
            
        proj_name = self.current_sidebar_project
        candidate = deepcopy(self.config)
        proj_data = candidate["projects"].get(proj_name)
        if not proj_data:
            return
            
        folders = proj_data.setdefault("folders", {})
        
        # Output
        folders["Output"] = {
            **folders.get("Output", {}),
            "enabled": self.chk_output.isChecked(),
            "direction": "upload" if self.cb_output_dir.currentIndex() == 0 else "download",
            "last_sync_timestamp": folders.get("Output", {}).get("last_sync_timestamp", 0.0)
        }
        
        # Project
        folders["Project"] = {
            **folders.get("Project", {}),
            "enabled": self.chk_project.isChecked(),
            "direction": "upload" if self.cb_project_dir.currentIndex() == 0 else "download",
            "last_sync_timestamp": folders.get("Project", {}).get("last_sync_timestamp", 0.0)
        }
        
        # Source
        folders["Source"] = {
            **folders.get("Source", {}),
            "enabled": self.chk_source.isChecked(),
            "direction": "upload" if self.cb_source_dir.currentIndex() == 0 else "download",
            "last_sync_timestamp": folders.get("Source", {}).get("last_sync_timestamp", 0.0)
        }
        
        if not ConfigManager.save_user_config(candidate):
            QMessageBox.critical(self, "Ошибка сохранения", ConfigManager.last_error)
            self.load_project_into_sidebar(proj_name)
            return
        self.config = candidate
        if self._sync_pending or self.worker.is_running:
            self.append_log("Настройки папок сохранены для следующего запуска; текущий завершает ранее выбранные папки.")
        
        # Обновляем строку статуса в таблице
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.text() == proj_name:
                status_text = self.get_project_folders_status_text(proj_data)
                self.table.setItem(row, 2, QTableWidgetItem(status_text))
                break

    @pyqtSlot(str, str, list)
    def on_preview_ready(self, project_name, image_path, recent_files):
        if getattr(self, "current_sidebar_project", None) != project_name:
            return
        self._brief_preview_data = (project_name, image_path, recent_files)
            
        # 1. Отображение картинки
        if image_path:
            try:
                qimage = load_scaled_image(image_path, self.preview_image.width(), self.preview_image.height())
                if not qimage.isNull():
                    pixmap = QPixmap.fromImage(qimage)
                    self.preview_image.setPixmap(pixmap)
                else:
                    self.preview_image.setText("Ошибка загрузки изображения")
            except Exception:
                self.preview_image.setText("Ошибка загрузки")
        else:
            self.preview_image.clear()
            self.preview_image.setText("Нет изображений в Output")
            
        # 2. Список последних файлов
        if recent_files:
            details = []
            for fpath, mtime, size in recent_files[:5]:
                name = os.path.basename(fpath)
                stamp = datetime.fromtimestamp(mtime).strftime("%d.%m %H:%M")
                details.append(f"{name}   ·   {size / (1024 * 1024):.2f} МБ   ·   {stamp}")
            self.preview_files.setText(self.preview_files.fontMetrics().elidedText(
                details[0], Qt.TextElideMode.ElideMiddle, 246))
            self.preview_files.setToolTip("\n".join(details))
        else:
            self.preview_files.setToolTip("")
            self.preview_files.setText("Нет файлов в папке Output")

    def sidebar_open_local_clicked(self):
        if not getattr(self, "current_sidebar_project", None):
            return
        proj_data = self.config["projects"].get(self.current_sidebar_project)
        if proj_data:
            local_root = proj_data.get("local_root_path", "")
            self.open_local_folder(local_root)

    def sidebar_open_cloud_clicked(self):
        if not getattr(self, "current_sidebar_project", None):
            return
        proj_data = self.config["projects"].get(self.current_sidebar_project)
        if proj_data:
            dropbox_root = proj_data.get("dropbox_root_path", "")
            self.open_dropbox_folder(dropbox_root)

    def set_report(self, report):
        self.last_report = report
        self.summary_button.setEnabled(True)

    def open_last_report(self):
        from .sync_view import ReportDialog
        if self.last_report is not None:
            dialog = ReportDialog(self, self.last_report)
            dialog.exec()
            dialog.deleteLater()

    def preview_sync(self):
        from .mcp_host import PlanThread, fingerprint
        name = self.current_sidebar_project
        if not name or self._sync_pending or self.worker.is_running:
            return
        project = self.config["projects"][name]
        if not any(s.get("enabled") for s in project.get("folders", {}).values()):
            self.status_indicator.setText("Нет выбранных папок")
            return
        if not self.is_dropbox_configured():
            self.status_indicator.setText("Настройте Dropbox")
            return
        self._sync_pending = True
        self._plan_signature = fingerprint(project), deepcopy(self.config["settings"])
        self.status_indicator.setText("Подготовка плана…")
        thread = PlanThread(name, self.config["settings"], project, self, summary_only=True)
        self.preview_thread = thread
        thread.result.connect(self.show_plan)
        thread.finished.connect(thread.deleteLater)
        thread.start()

    @pyqtSlot(str, bool, object)
    def show_plan(self, name, ok, result):
        from .mcp_host import fingerprint
        from .sync_view import ReportDialog
        start = False
        try:
            if not ok:
                self.status_indicator.setText("Ошибка планирования")
                self.append_log(str(result))
                return
            if name != self.current_sidebar_project or name not in self.config["projects"]:
                self.status_indicator.setText("Проект изменился")
                return
            self.status_indicator.setText("План готов")
            report = {"rows": [dict(row, project=name) for row in result["folders"]]}
            dialog = ReportDialog(self, report, preview=True)
            start = dialog.exec() == QDialog.DialogCode.Accepted
            dialog.deleteLater()
            if start and (name != self.current_sidebar_project or name not in self.config["projects"]
                          or (fingerprint(self.config["projects"][name]), self.config["settings"]) != self._plan_signature):
                start = False
                self.status_indicator.setText("Обновите план")
        finally:
            self._sync_pending = False
            self._plan_signature = None
        if start:
            self.manual_sync_project(name)

    def sidebar_sync_clicked(self):
        if not getattr(self, "current_sidebar_project", None):
            return
        self.manual_sync_project(self.current_sidebar_project)

    def filter_projects(self, *_):
        text = self.search_input.text().strip().casefold()
        activity = self.activity_filter.currentIndex()
        year = self.year_filter.currentData()
        visible = 0
        selected_hidden = False
        for row in range(self.table.rowCount()):
            name = self.table.item(row, 0).text()
            project = self.config["projects"].get(name, {})
            active = project.get("active", True)
            match = (text in name.casefold() and (not year or project_year(project) == year)
                     and (activity == 1 or (active if activity == 0 else not active)))
            self.table.setRowHidden(row, not match)
            visible += int(match)
            selected_hidden |= name == self.current_sidebar_project and not match
            self.table.item(row, 0).setToolTip(
                ("Активный" if active else "Неактивный — только ручная синхронизация")
                + " · " + project_year(project) + "\n" + project.get("local_root_path", ""))
            self.table.item(row, 0).setForeground(QColor("#e4e8ee" if active else "#8491a3"))
        self.projects_count.setText(f"Проекты  {visible} / {self.table.rowCount()}")
        self.selection_hint.setText("Открытый проект скрыт фильтром. Его настройки остаются доступны.")
        self.selection_hint.setVisible(selected_hidden)

    def show_table_context_menu(self, pos):
        item = self.table.itemAt(pos)
        if item is None:
            return
            
        row = item.row()
        project_name = self.table.item(row, 0).text()
        
        proj_data = self.config["projects"].get(project_name)
        if not proj_data:
            return
            
        local_root = proj_data.get("local_root_path", "")
        dropbox_root = proj_data.get("dropbox_root_path", "")
        
        menu = QMenu()
        
        # Опция "Открыть папку на ПК"
        open_local_action = QAction("Открыть папку на ПК", self)
        open_local_action.triggered.connect(lambda: self.open_local_folder(local_root))
        menu.addAction(open_local_action)
        
        # Опция "Открыть в Dropbox"
        open_dbx_action = QAction("Открыть в Dropbox", self)
        open_dbx_action.triggered.connect(lambda: self.open_dropbox_folder(dropbox_root))
        menu.addAction(open_dbx_action)
        
        menu.addSeparator()
        
        # Опция "Синхронизировать сейчас"
        sync_action = QAction("Синхронизировать сейчас", self)
        sync_action.triggered.connect(lambda: self.manual_sync_project(project_name))
        menu.addAction(sync_action)
        
        # Удаляется только привязка в приложении, не файлы проекта.
        delete_action = QAction(f"Убрать проект '{project_name}' из списка", self)
        delete_action.triggered.connect(lambda: self.delete_project(project_name))
        menu.addAction(delete_action)
        
        menu.exec(self.table.mapToGlobal(pos))

    def open_local_folder(self, local_path):
        if not local_path:
            return
        if os.path.exists(local_path):
            os.startfile(local_path)
        else:
            QMessageBox.warning(self, "Ошибка", f"Локальная папка не найдена:\n{local_path}")

    def open_dropbox_folder(self, dropbox_path):
        if not dropbox_path:
            return
            
        settings = self.config["settings"]
        shared_folder = settings.get("dropbox_shared_folder", "").strip("/")
        
        # Строим полный путь внутри аккаунта Dropbox
        full_path = "/" + shared_folder + "/" + dropbox_path.lstrip("/")
        if dropbox_path.lower().startswith(("/" + shared_folder.lower()).rstrip("/")) or dropbox_path.lower().startswith(shared_folder.lower()):
            full_path = dropbox_path
            
        full_path = "/" + full_path.strip("/")
        
        quoted_path = urllib.parse.quote(full_path)
        web_url = f"https://www.dropbox.com/work{quoted_path}"
        
        from PyQt6.QtGui import QDesktopServices
        from PyQt6.QtCore import QUrl
        QDesktopServices.openUrl(QUrl(web_url))

    def delete_project(self, project_name):
        reply = QMessageBox.question(
            self, "Отключение проекта",
            f"Убрать проект '{project_name}' из списка синхронизации? "
            "(Локальные файлы и файлы в облаке удалены не будут).",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            if project_name in self.config["projects"]:
                candidate = deepcopy(self.config)
                del candidate["projects"][project_name]
                if not ConfigManager.save_user_config(candidate):
                    QMessageBox.critical(self, "Ошибка сохранения", ConfigManager.last_error)
                    return
                self.config = candidate
                self.populate_project_table()
                
                if getattr(self, "current_sidebar_project", None) == project_name:
                    self.sidebar_placeholder.setVisible(True)
                    self.sidebar_scroll.setVisible(False)
                    self.preview_placeholder.setVisible(True)
                    self.preview_scroll.setVisible(False)
                    self.current_sidebar_project = None
                    
                self.append_log(f"Проект '{project_name}' успешно удален из списка синхронизации.")

    def link_and_sync_project(self):
        url = self.url_input.text().strip()
        if not url:
            QMessageBox.warning(self, "Ошибка ввода", "Пожалуйста, введите корректную ссылку Dropbox.")
            return

        if not self.is_dropbox_configured():
            QMessageBox.warning(self, "Ошибка настроек", "Пожалуйста, сначала настройте учетные данные Dropbox в окне Настроек.")
            return

        if self.worker.is_running or getattr(self, "_sync_pending", False):
            QMessageBox.information(self, "Синхронизация", "Дождитесь завершения синхронизации перед добавлением проекта.")
            return

        self.status_indicator.setText("Статус: Анализ ссылки...")
        self.append_log(f"Начало анализа ссылки: {url}")
        
        # Получаем данные настроек
        settings = self.config["settings"]
        base_local_dir = getattr(self, "_link_target_root", None) or settings.get("base_local_dir", "")
        shared_folder = settings.get("dropbox_shared_folder", "")
        
        # Разрешаем путь в облаке
        try:
            dbx_client = dropbox.Dropbox(
                oauth2_refresh_token=settings.get("dropbox_refresh_token"),
                app_key=settings.get("dropbox_app_key"),
                app_secret=settings.get("dropbox_app_secret")
            )
            parsed_url = urllib.parse.urlparse(url)
            if parsed_url.scheme not in ("https", "http") or parsed_url.hostname not in ("dropbox.com", "www.dropbox.com"):
                raise ValueError("Укажите ссылку на папку на сайте dropbox.com.")
            url_decoded = urllib.parse.unquote(parsed_url.path)
            
            is_shared_link = any(marker in parsed_url.path for marker in ("/scl/fo/", "/s/", "/sh/"))
            if is_shared_link:
                self.append_log("Обнаружена Shared Link. Запрос метаданных от API...")
                metadata = dbx_client.sharing_get_shared_link_metadata(url=url)
                path_lower = getattr(metadata, 'path_lower', None)
                if not path_lower:
                    raise ValueError(
                        "Dropbox API не вернул физический путь (path_lower). "
                        "Убедитесь, что эта папка добавлена в ваш Dropbox аккаунт."
                    )
                cloud_path = path_lower
            else:
                # Стандартная ссылка /work/
                work_index = url_decoded.find('/work/')
                if work_index == -1:
                    raise ValueError("Не найден сигнатурный путь '/work/' в URL.")
                cloud_path = "/" + url_decoded[work_index + 6:].lstrip('/')
                
            cloud_path = "/" + cloud_path.strip("/")
            
            # Проверяем существующий проект до создания любых папок.
            cloud_project_root = get_dropbox_project_root(cloud_path, shared_folder)
            project_meta, needs_confirmation = resolve_existing_project(
                dbx_client, cloud_project_root, shared_folder, allow_relative=not is_shared_link)
            if project_meta is None:
                raise ValueError(
                    f"Папка проекта '{cloud_project_root}' не найдена в Dropbox. "
                    "Проверьте ссылку и доступ: новая папка проекта автоматически не создаётся."
                )
            if needs_confirmation:
                resolved_path = project_meta.path_display or project_meta.path_lower
                reply = QMessageBox.question(self, "Подтвердите папку Dropbox",
                    f"Путь из ссылки не найден через API:\n{cloud_project_root}\n\n"
                    f"В доступном приложению корне найдена папка:\n{resolved_path}\n\n"
                    "Имя общей папки на сайте может отсутствовать в пути API. "
                    "Использовать эту существующую папку для привязки?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                    QMessageBox.StandardButton.No)
                if reply != QMessageBox.StandardButton.Yes:
                    self.status_indicator.setText("Добавление отменено")
                    return
            cloud_project_root = project_meta.path_display or project_meta.path_lower
            if not cloud_project_root:
                raise ValueError("Dropbox не вернул путь существующей папки проекта.")
            project_folder_name = project_meta.name

            # Повторная ссылка выбирает существующую запись, сохраняя настройки.
            for existing_key, existing_project in self.config["projects"].items():
                existing_root = existing_project.get("dropbox_root_path", "").rstrip("/")
                if existing_root.lower() == cloud_project_root.lower():
                    for row in range(self.table.rowCount()):
                        item = self.table.item(row, 0)
                        if item and item.text() == existing_key:
                            self.table.selectRow(row)
                            break
                    self.url_input.clear()
                    self.status_indicator.setText("Статус: Проект уже добавлен")
                    self.append_log(f"Проект '{existing_key}' уже привязан. Повторное создание не требуется.")
                    return
            
            # Используем нашу умную логику поиска и создания локального пути
            project_number, clean_proj_name = parse_multi_project_folder(project_folder_name)
            self.append_log(f"Выделен номер проекта: {project_number}. Имя папки на ПК: {clean_proj_name}")

            if any(key.lower() == clean_proj_name.lower() for key in self.config["projects"]):
                raise ValueError(
                    f"Проект с именем '{clean_proj_name}' уже привязан к другому пути Dropbox. "
                    "Добавление остановлено, существующая привязка не изменена."
                )
            
            # Поиск существующей папки на ПК по номеру проекта
            matches = matching_local_projects(local_roots(settings, self.config["projects"]), project_number, clean_proj_name)
            matched_dir = matches[0] if len(matches) == 1 else None
            if len(matches) > 1:
                matched_dir, accepted = QInputDialog.getItem(self, "Папка проекта", "Найдено несколько папок. Выберите существующую:", matches, 0, False)
                if not accepted:
                    self.status_indicator.setText("Добавление отменено")
                    return
            if matched_dir:
                self.append_log(f"Найдена существующая локальная папка: {matched_dir}")
                local_project_path = matched_dir
            else:
                # Если папки нет, создаем новую с самым большим номером проекта
                local_project_path = os.path.join(base_local_dir, clean_proj_name)
                self.append_log(f"Локальная папка проекта не найдена. Будет создана: {local_project_path}")
                
            # Сначала проверяем все стандартные папки в облаке. Ошибки доступа
            # и конфликты с файлами останавливают добавление и автосинхронизацию.
            created_paths = ensure_dropbox_project_folders(dbx_client, cloud_project_root)
            for cloud_folder_path in created_paths:
                self.append_log(f"В облаке создана отсутствующая папка: {cloud_folder_path}")
            if not created_paths:
                self.append_log("Стандартные папки уже существуют в Dropbox. Используем их.")

            # Автоматически создаем стандартные папки на ПК (Output, Project, Source)
            for folder in ["Output", "Project", "Source"]:
                os.makedirs(os.path.join(local_project_path, folder), exist_ok=True)
            self.append_log("Стандартная структура папок создана на ПК (Output, Project, Source)")
            
            # Добавляем в конфигурацию проектов в новой структуре
            project_key = clean_proj_name
            
            candidate = deepcopy(self.config)
            candidate["projects"][project_key] = {
                "active": True,
                "local_root_path": local_project_path,
                "dropbox_root_path": cloud_project_root,
                "folders": {
                    "Output": {
                        "enabled": True,
                        "direction": "upload",
                        "last_sync_timestamp": 0.0
                    },
                    "Project": {
                        "enabled": False,
                        "direction": "upload",
                        "last_sync_timestamp": 0.0
                    },
                    "Source": {
                        "enabled": False,
                        "direction": "upload",
                        "last_sync_timestamp": 0.0
                    }
                }
            }
            
            if not ConfigManager.save_user_config(candidate):
                raise OSError("Не удалось сохранить проект: " + ConfigManager.last_error)
            self.config = candidate
            self.populate_project_table()
            self.url_input.clear()
            
            # Автоматически выделяем добавленный проект в таблице
            for row in range(self.table.rowCount()):
                item = self.table.item(row, 0)
                if item and item.text() == project_key:
                    self.table.selectRow(row)
                    break
            
            # Запускаем синхронизацию этого нового проекта
            self.manual_sync_project(project_key)
            self.append_log(f"Проект '{project_key}' успешно привязан с настройками по умолчанию.")
            
        except Exception as e:
            self.append_log(f"Ошибка привязки проекта: {e}")
            QMessageBox.critical(self, "Ошибка добавления", f"Не удалось привязать проект:\n{e}")
            self.status_indicator.setText("Статус: Ошибка")

    def auto_sync(self):
        """Автоматический запуск синхронизации по таймеру (синхронизирует активные проекты всех лет)."""
        if self.worker.is_running or self._sync_pending:
            return
        names = active_project_names(self.config)
        if not names:
            self.status_indicator.setText("Нет активных проектов")
            return
        self.status_indicator.setText("Статус: Синхронизация...")
        self._sync_pending = True
        self.trigger_sync_signal.emit(deepcopy(self.config), names)

    def manual_sync_all(self):
        """Мгновенная ручная синхронизация всех проектов."""
        if self.worker.is_running or self._sync_pending:
            QMessageBox.information(self, "Инфо", "Синхронизация уже запущена фоновым процессом.")
            return
        self.append_log("Ручной запуск синхронизации активных проектов всех лет...")
        names = active_project_names(self.config)
        if not names:
            self.status_indicator.setText("Нет активных проектов")
            return
        self.status_indicator.setText("Статус: Синхронизация...")
        self._sync_pending = True
        self.trigger_sync_signal.emit(deepcopy(self.config), names)

    def manual_sync_project(self, project_name):
        """Мгновенный запуск синхронизации конкретного проекта."""
        if self.worker.is_running or self._sync_pending:
            return
        if project_name not in self.config["projects"]:
            return
        self.append_log(f"Запуск синхронизации для проекта '{project_name}'...")
        self.status_indicator.setText("Статус: Синхронизация...")
        self._sync_pending = True
        self.trigger_sync_signal.emit(deepcopy(self.config), [project_name])

    @pyqtSlot(str)
    def append_log(self, text):
        timestamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        self.log_view.append(f"[{timestamp}] {text}")

    @pyqtSlot(bool, str)
    def on_sync_finished(self, success, message):
        self._sync_pending = False
        self.status_indicator.setText(message if success else "Ошибка · откройте журнал")
        self.status_indicator.setToolTip(message)
        color = "#9bce94" if success else "#ffad91"
        self.status_indicator.setStyleSheet(f"color: {color};")
        # Обновляем локальный конфиг, так как воркер мог его обновить на диске
        try:
            self.config = ConfigManager.load_config()
        except ConfigError as error:
            self.sync_timer.stop()
            self.status_indicator.setText("Статус: Ошибка конфигурации")
            self.append_log(str(error))
        self.progress_bar.setVisible(False)
        self.progress_label.setVisible(False)
        # Обновляем превью для текущего выбранного проекта в боковой панели
        if self.current_sidebar_project:
            self.load_project_into_sidebar(self.current_sidebar_project)

    @pyqtSlot(int, int, str)
    def update_progress(self, current, total, text):
        self.progress_label.setText(text)
        self.progress_bar.setMaximum(total)
        self.progress_bar.setValue(current)
        if not self.progress_bar.isVisible():
            self.progress_bar.setVisible(True)
            self.progress_label.setVisible(True)

    @pyqtSlot(str, str)
    def update_project_table_status(self, name, status):
        # Обновляем статус с учетом индикаторов папок
        for row in range(self.table.rowCount()):
            item = self.table.item(row, 0)
            if item and item.text() == name:
                proj_data = self.config["projects"].get(name)
                if proj_data:
                    base_text = self.get_project_folders_status_text(proj_data)
                    new_text = f"[{status}] {base_text}"
                    status_item = QTableWidgetItem(new_text)
                    
                    if "Синхронизировано" in status or "Готово" in status:
                        status_item.setForeground(QColor("#00ff00"))
                    elif "Синхронизация" in status or "Проверка" in status:
                        status_item.setForeground(QColor("#3b6ebb"))
                    elif "Ошибка" in status:
                        status_item.setForeground(QColor("#ff0000"))
                        
                    self.table.setItem(row, 2, status_item)
                break
