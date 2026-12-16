"""Personal monthly report dialog; fetches data in its own read-only worker."""
from copy import deepcopy
from datetime import datetime
from PyQt6.QtCore import QThread, pyqtSignal, Qt
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
                            QComboBox, QSpinBox, QTableWidget, QTableWidgetItem, QHeaderView,
                            QAbstractItemView)
from .time_report import load_report, format_duration


class ReportThread(QThread):
    loaded = pyqtSignal(object)
    failed = pyqtSignal(str)
    def __init__(self, settings, projects, year, month, parent):
        super().__init__(parent)
        self.args = deepcopy(settings), deepcopy(projects), year, month

    def run(self):
        try:
            self.loaded.emit(load_report(*self.args))
        except Exception as error:
            from .mcp_host import redact
            self.failed.emit(redact(str(error), self.args[0]))


class TimeReportDialog(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.window, self.thread, self.report = window, None, None
        self.setWindowTitle('Моё время за месяц · ClickUp')
        self.setMinimumSize(820, 580)
        self.resize(1000, 700)
        self.setStyleSheet(window.styleSheet() + 'QDialog { background: #191d22; } QSpinBox { background: #282e36; padding: 5px; }')
        layout = QVBoxLayout(self)
        controls = QHBoxLayout()
        controls.addWidget(QLabel('Моё время · ClickUp'))
        self.month = QComboBox()
        self.month.addItems(['Январь', 'Февраль', 'Март', 'Апрель', 'Май', 'Июнь', 'Июль', 'Август', 'Сентябрь', 'Октябрь', 'Ноябрь', 'Декабрь'])
        self.month.setCurrentIndex(datetime.now().month - 1)
        self.year = QSpinBox()
        self.year.setRange(2000, 2100)
        self.year.setValue(datetime.now().year)
        self.refresh = QPushButton('Загрузить')
        self.refresh.clicked.connect(self.fetch)
        controls.addStretch()
        controls.addWidget(self.month)
        controls.addWidget(self.year)
        controls.addWidget(self.refresh)
        layout.addLayout(controls)
        self.summary = QLabel('Нажмите «Загрузить». Учитываются все годы и неактивные проекты.')
        self.summary.setWordWrap(True)
        layout.addWidget(self.summary)
        self.table = self.make_table(['Проект', 'Моё время', 'Записей'])
        self.table.itemSelectionChanged.connect(self.show_entries)
        layout.addWidget(self.table, 1)
        layout.addWidget(QLabel('Записи выбранного проекта'))
        self.details = self.make_table(['Дата начала', 'Задача', 'Время в месяце'])
        layout.addWidget(self.details, 1)
        note = QLabel('Только чтение. Незавершённый таймер не включён. Время без привязки к проекту остаётся в итогах.\nПривязка к проектам определяется по уникальному номеру в названии списка/задачи ClickUp.')
        note.setWordWrap(True)
        note.setStyleSheet('color: #99a6b8; font-size: 11px;')
        layout.addWidget(note)
        close = QPushButton('Закрыть')
        close.clicked.connect(self.reject)
        layout.addWidget(close, alignment=Qt.AlignmentFlag.AlignRight)
        self.month.currentIndexChanged.connect(self.invalidate)
        self.year.valueChanged.connect(self.invalidate)

    def make_table(self, headers):
        table = QTableWidget(0, len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.verticalHeader().hide()
        table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        return table

    def invalidate(self, *_):
        self.report = None
        self.table.setRowCount(0)
        self.details.setRowCount(0)
        self.summary.setText('Месяц изменён. Нажмите «Загрузить».')

    def fetch(self):
        if self.thread and self.thread.isRunning():
            return
        self.invalidate()
        self.summary.setText('Чтение ваших записей времени из ClickUp…')
        self.refresh.setEnabled(False)
        self.month.setEnabled(False)
        self.year.setEnabled(False)
        self.thread = ReportThread(self.window.config['settings'], self.window.config['projects'], self.year.value(), self.month.currentIndex() + 1, self)
        self.thread.loaded.connect(self.loaded)
        self.thread.failed.connect(lambda message: self.summary.setText('Ошибка: ' + message))
        self.thread.finished.connect(self.finished)
        self.thread.start()

    def finished(self):
        self.refresh.setEnabled(True)
        self.month.setEnabled(True)
        self.year.setEnabled(True)

    def loaded(self, report):
        self.report = report
        self.summary.setText(f"{report['user']} · {format_duration(report['total_ms'])} · {len(report['rows'])} записей\n"
                             f"Без привязки: {format_duration(report['unmapped_ms'])}. {report['timezone']}. Обновлено {report['fetched']}.\n"
                             f"Не включены: работающих таймеров {report['running_omitted']}, некорректных записей {report['invalid_omitted']}.")
        self.table.setRowCount(len(report['groups']))
        for row, group in enumerate(report['groups']):
            for col, value in enumerate((group['project'], format_duration(group['duration_ms']), str(group['entries']))):
                self.table.setItem(row, col, QTableWidgetItem(value))
        if self.table.rowCount():
            self.table.selectRow(0)

    def show_entries(self):
        if not self.report or self.table.currentRow() < 0:
            return
        name = self.table.item(self.table.currentRow(), 0)
        if not name:
            return
        entries = [r for r in self.report['rows'] if r['project'] == name.text()]
        self.details.setRowCount(len(entries))
        self.details.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        self.details.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        for row, entry in enumerate(entries):
            for col, value in enumerate((datetime.fromtimestamp(entry['start'] / 1000).strftime('%d.%m %H:%M'), entry['task'], format_duration(entry['duration_ms']))):
                self.details.setItem(row, col, QTableWidgetItem(value))

    def reject(self):
        if self.thread and self.thread.isRunning():
            self.summary.setText('Дождитесь завершения текущего запроса; данные в ClickUp не изменяются.')
            return
        super().reject()

    def closeEvent(self, event):
        if self.thread and self.thread.isRunning():
            event.ignore()
        else:
            event.accept()
