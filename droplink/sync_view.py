"""A read-only plan and a receipt for the most recent sync run."""
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (
    QAbstractItemView, QDialog, QHBoxLayout, QHeaderView, QLabel,
    QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
)


class ReportDialog(QDialog):
    def __init__(self, parent, report, preview=False):
        super().__init__(parent)
        self.setWindowTitle("Drop Link")
        self.setStyleSheet("QDialog { background: #191d22; color: #e4e8ee; } "
                           "QHeaderView::section { padding: 7px; font-size: 12px; }")
        rows = report["rows"]
        self.resize(895, min(680, 218 + 39 * len(rows)))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 18)
        layout.setSpacing(14)
        title = QLabel("План синхронизации" if preview else "Итоги синхронизации")
        title.setStyleSheet("font-size: 21px; font-weight: 600")
        layout.addWidget(title)
        add = sum(r["add"] for r in rows)
        skip = sum(r["skip_existing"] for r in rows)
        lead = "Будет добавлено" if preview else "Добавлено"
        skip_label = "Уже есть" if preview else "Пропущено"
        summary = QLabel(f"{lead}  {add}      ·      {skip_label}  {skip}")
        summary.setStyleSheet("color: #8cc9ff; font-size: 15px; font-weight: 600")
        layout.addWidget(summary)
        self.table = table = QTableWidget(len(rows), 6)
        table.setHorizontalHeaderLabels(["Проект", "Папка", "Направление", "Добавить" if preview else "Добавлено",
                                         skip_label, "Статус"])
        table.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setSelectionMode(QAbstractItemView.SelectionMode.NoSelection)
        table.verticalHeader().hide()
        table.verticalHeader().setDefaultSectionSize(36)
        header = table.horizontalHeader()
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        header.setMinimumSectionSize(92)
        for i, row in enumerate(rows):
            active = bool(row["enabled"])
            direction = "ПК → Dropbox" if row["direction"] == "upload" else "Dropbox → ПК"
            if not active:
                status = "Отключена"
            elif preview:
                status = "Проверена"
            elif row["errors"]:
                status = "Ошибок " + str(row["errors"])
            else:
                status = "Готово" if row["checked"] else "Нет данных"
            values = (row["project"], row["folder"], direction if active else "—",
                      str(row["add"]) if active else "—", str(row["skip_existing"]) if active else "—", status)
            for j, value in enumerate(values):
                item = QTableWidgetItem(value)
                if j in (3, 4):
                    item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                table.setItem(i, j, item)
        layout.addWidget(table)
        if preview:
            text = "При запуске список проверяется заново. Файлы с занятым именем остаются без изменений."
        elif not report["ok"]:
            text = "Проверка не завершена или часть файлов не перенесена. Подробности в журнале."
        else:
            text = "Пропуск означает, что путь уже занят. Содержимое существующих файлов не сравнивается."
        note = QLabel(text)
        note.setWordWrap(True)
        layout.addWidget(note)
        actions = QHBoxLayout()
        actions.addStretch()
        close = QPushButton("Отмена" if preview else "Закрыть")
        close.setProperty("secondary", True)
        close.clicked.connect(self.reject)
        close.setDefault(True)
        actions.addWidget(close)
        if preview and add:
            run = QPushButton("Синхронизировать")
            run.clicked.connect(self.accept)
            actions.addWidget(run)
        layout.addLayout(actions)
