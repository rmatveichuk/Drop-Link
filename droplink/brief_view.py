"""Native project brief editor. No cloud writes or demo content."""
import html
import re
from pathlib import Path
from urllib.parse import urlsplit
from PyQt6.QtCore import QDate, Qt, QTimer, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QIntValidator, QDoubleValidator
from PyQt6.QtWidgets import (QWidget, QVBoxLayout, QHBoxLayout, QLabel, QLineEdit,
    QPlainTextEdit, QComboBox, QCheckBox, QPushButton, QDateEdit, QScrollArea,
    QApplication, QSizePolicy)
from .brief import BriefStore, project_key, VIEW_STATES, ACTUALITY
from .runtime import resource_path


class BriefEditor(QWidget):
    expandedChanged = pyqtSignal(bool)

    def __init__(self, directory, parent=None):
        super().__init__(parent)
        self.setObjectName('briefPanel')
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.store = BriefStore(directory)
        self.key = None
        self.project = {}
        self.loading = False
        self.expanded = False
        self.controls = {}
        self.labels = {}
        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(450)
        self.save_timer.timeout.connect(self.flush)
        self.setStyleSheet('''
            QWidget#briefCard {background:#22272e;border:1px solid #3b4552;border-radius:6px;}
            QLineEdit,QPlainTextEdit,QComboBox,QDateEdit {background:#191d22;color:#e4e8ee;
                border:1px solid #3b4552;border-radius:4px;padding:5px;font:12px 'Segoe UI';}
            QPushButton {padding:4px 8px;background:#2a3039;border:1px solid #3b4552;}
            QScrollArea {border:none;background:transparent;}
            QWidget#briefContent {background:#22272e;}
            QScrollBar:vertical {background:#22272e;width:10px;margin:0;}
            QScrollBar::handle:vertical {background:#465464;min-height:24px;border-radius:4px;}
            QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0;}
            QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:#22272e;}
            QCheckBox {spacing:7px;min-height:20px;color:#e4e8ee;}
            QCheckBox::indicator {width:18px;height:18px;}
            QCheckBox::indicator:unchecked {background:#191d22;border:1px solid #707d8d;border-radius:4px;}
            QCheckBox::indicator:unchecked:hover {border-color:#40bfee;}
            QCheckBox::indicator:checked {image:url("CHECK_ASSET");border:none;}
            QCheckBox:focus {outline:1px solid #708db5;}
        '''.replace('CHECK_ASSET', resource_path('assets/brief-check.svg').replace('\\', '/')))
        layout = QVBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        header = QHBoxLayout()
        title = QLabel('Техническое задание · Экстерьер')
        title.setStyleSheet('font-size:16px;font-weight:600')
        header.addWidget(title)
        header.addStretch()
        header.addWidget(QLabel('Срок'))
        self.deadline = QDateEdit()
        self.deadline.setCalendarPopup(True)
        self.deadline.setDisplayFormat('dd.MM.yyyy')
        self.deadline.setMinimumDate(QDate(1900, 1, 1))
        self.deadline.setSpecialValueText('Не указан')
        self.deadline.setFixedWidth(130)
        self.deadline.dateChanged.connect(lambda d: self.changed('deadline', '' if d == self.deadline.minimumDate() else d.toString('yyyy-MM-dd')))
        self.controls['deadline'] = self.deadline
        self.labels['deadline'] = 'Срок'
        header.addWidget(self.deadline)
        clear = self.button('×', lambda: self.deadline.setDate(self.deadline.minimumDate()))
        clear.setToolTip('Убрать срок')
        header.addWidget(clear)
        header.addWidget(QLabel('Часы'))
        hours = self.line('hours', 'Выделенные часы', 'Не даны')
        validator = QDoubleValidator(0, 100000, 2, hours)
        validator.setNotation(QDoubleValidator.Notation.StandardNotation)
        hours.setValidator(validator)
        hours.setFixedWidth(80)
        header.addWidget(hours)
        self.expand_button = self.button('↗ Развернуть ТЗ', self.toggle_expanded)
        header.addWidget(self.expand_button)
        layout.addLayout(header)
        self.summary = QLabel('Выберите проект для технического задания')
        self.summary.setWordWrap(True)
        self.summary.setStyleSheet('color:#e5bb7c;font-size:11px')
        layout.addWidget(self.summary)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        content = QWidget()
        content.setObjectName('briefContent')
        content_layout = QVBoxLayout(content)
        content_layout.setContentsMargins(0, 0, 0, 0)
        columns = QHBoxLayout()
        columns.setAlignment(Qt.AlignmentFlag.AlignTop)
        facts, left = self.card('Задача и исходные данные')
        facts.setFixedWidth(350)
        left.addWidget(self.heading('Назначение'))
        left.addWidget(self.line('purpose', 'Назначение', 'Не указано'))
        left.addWidget(self.heading('Ракурсы'))
        views = self.line('views', 'Количество ракурсов', '—')
        views.setValidator(QIntValidator(0, 10000, views))
        views.setFixedWidth(60)
        angles = QHBoxLayout()
        angles.addWidget(QLabel('Ракурсов'))
        angles.addWidget(views)
        angles.addWidget(self.combo('viewStatus', 'Выбор ракурсов', VIEW_STATES), 1)
        left.addLayout(angles)
        self.parts_button, parts_layout, self.parts_body = self.disclosure(left, 'Дневные / вечерние / другие')
        parts = QHBoxLayout()
        for key, label in [('dayViews', 'Дневные'), ('eveningViews', 'Вечерние'), ('otherViews', 'Другие')]:
            box = QVBoxLayout()
            box.addWidget(QLabel(label))
            field = self.line(key, label, '—')
            field.setValidator(QIntValidator(0, 10000, field))
            box.addWidget(field)
            parts.addLayout(box)
        parts_layout.addLayout(parts)
        self.view_warning = QLabel()
        self.view_warning.setWordWrap(True)
        self.view_warning.setStyleSheet('color:#e5bb7c')
        left.addWidget(self.view_warning)
        source_row = QHBoxLayout()
        source_row.addWidget(self.heading('Чертежи / модели'), 1)
        source_row.addWidget(self.button('Source ↗', self.open_source))
        left.addLayout(source_row)
        formats = QHBoxLayout()
        for key, label in [('dwg', 'DWG'), ('pdf', 'PDF'), ('revit', 'Revit'), ('fbx', 'FBX')]:
            formats.addWidget(self.check(key, label))
        left.addLayout(formats)
        self.row(left, 'Актуальность', self.combo('actuality', 'Актуальность', ACTUALITY))
        self.discrepancy_button, discrepancy_layout, self.discrepancy_body = self.disclosure(left, 'Расхождения')
        discrepancy_layout.addWidget(self.text('discrepancy', 'Расхождения', 90))
        left.addWidget(self.heading('Материалы и референсы'))
        for key, label in [('materialsInfo', 'Дали информацию по материалам'), ('refs', 'Дали референсы'), ('screenshots', 'Есть скриншоты с пояснениями')]:
            left.addWidget(self.check(key, label))
        columns.addWidget(facts)
        right = QVBoxLayout()
        description, box = self.card('Рабочее описание')
        box.addWidget(self.text('description', 'Рабочее описание', 160))
        right.addWidget(description)
        links, box = self.card('Ссылки')
        self.link_list = QLabel()
        self.link_list.setWordWrap(True)
        self.link_list.setTextFormat(Qt.TextFormat.RichText)
        self.link_list.setTextInteractionFlags(Qt.TextInteractionFlag.LinksAccessibleByMouse)
        self.link_list.linkActivated.connect(self.open_link)
        box.addWidget(self.link_list)
        _, edit_links, _ = self.disclosure(box, 'Добавить / изменить')
        edit_links.addWidget(self.text('links', 'Ссылки', 80))
        self.controls['links'].setPlaceholderText('Карта — https://…\nРеференсы — https://…')
        right.addWidget(links)
        questions, box = self.card('Вопросы менеджеру')
        box.addWidget(self.text('questions', 'Вопросы менеджеру', 90))
        box.addWidget(self.button('Копировать вопросы', lambda: QApplication.clipboard().setText(self.controls['questions'].toPlainText())))
        right.addWidget(questions, 1)
        columns.addLayout(right, 1)
        content_layout.addLayout(columns)
        _, history_layout, _ = self.disclosure(content_layout, 'История изменений')
        self.history_text = QPlainTextEdit()
        self.history_text.setReadOnly(True)
        self.history_text.setFixedHeight(160)
        history_layout.addWidget(self.history_text)
        content_layout.addStretch()
        self.scroll.setWidget(content)
        layout.addWidget(self.scroll, 1)
        footer = QHBoxLayout()
        self.status = QLabel('Локальный черновик · публикация в Dropbox пока не подключена')
        self.status.setWordWrap(True)
        footer.addWidget(self.status, 1)
        self.retry_button = self.button('Повторить сохранение', self.flush)
        self.retry_button.hide()
        footer.addWidget(self.retry_button)
        layout.addLayout(footer)
        self.select_project(None, {})

    @staticmethod
    def heading(text):
        label = QLabel(text)
        label.setStyleSheet('font-size:14px;font-weight:600;color:#e5ebf4;margin-top:3px')
        return label

    @staticmethod
    def button(text, action):
        button = QPushButton(text)
        button.clicked.connect(action)
        return button

    @staticmethod
    def card(title):
        card = QWidget()
        card.setObjectName('briefCard')
        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(8)
        layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        heading = QLabel(title)
        heading.setStyleSheet('font-weight:600')
        layout.addWidget(heading)
        return card, layout

    @staticmethod
    def row(layout, title, widget):
        row = QHBoxLayout()
        label = QLabel(title)
        label.setFixedWidth(88)
        row.addWidget(label)
        row.addWidget(widget, 1)
        layout.addLayout(row)

    def disclosure(self, layout, title):
        button = QPushButton('+ ' + title)
        button.setCheckable(True)
        button.setStyleSheet('text-align:left;border:none;background:transparent;color:#abbcd0;padding:3px')
        body = QWidget()
        inner = QVBoxLayout(body)
        inner.setContentsMargins(0, 0, 0, 0)
        body.hide()
        button.toggled.connect(body.setVisible)
        layout.addWidget(button)
        layout.addWidget(body)
        return button, inner, body

    def line(self, key, label, placeholder):
        widget = QLineEdit()
        widget.setPlaceholderText(placeholder)
        widget.setAccessibleName(label)
        widget.textEdited.connect(lambda text: self.changed(key, text))
        self.controls[key], self.labels[key] = widget, label
        return widget

    def text(self, key, label, height):
        widget = QPlainTextEdit()
        widget.setAccessibleName(label)
        widget.setFixedHeight(height)
        widget.textChanged.connect(lambda: self.changed(key, widget.toPlainText()))
        self.controls[key], self.labels[key] = widget, label
        return widget

    def combo(self, key, label, options):
        widget = QComboBox()
        widget.addItems(options)
        widget.setMinimumWidth(0)
        widget.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        widget.currentTextChanged.connect(lambda value: self.changed(key, value))
        self.controls[key], self.labels[key] = widget, label
        return widget

    def check(self, key, label):
        widget = QCheckBox(label)
        widget.toggled.connect(lambda value: self.changed(key, value))
        self.controls[key], self.labels[key] = widget, label
        return widget

    def select_project(self, name, project):
        key = project_key(name, project) if name else None
        if key == self.key and key is not None:
            return
        self.flush()
        self.key, self.project = key, project
        self.scroll.setEnabled(bool(key))
        self.deadline.setEnabled(bool(key))
        self.controls['hours'].setEnabled(bool(key))
        if key is None:
            self.scroll.hide()
            self.summary.setText('Выберите проект для технического задания')
            return
        self.scroll.show()
        try:
            data = self.store.load(key)
        except (OSError, ValueError) as error:
            self.scroll.hide()
            self.deadline.setEnabled(False)
            self.controls['hours'].setEnabled(False)
            self.summary.setText('ТЗ не загружено. ' + str(error))
            self.key = None
            return
        self.loading = True
        for field, widget in self.controls.items():
            value = data[field]
            if isinstance(widget, QDateEdit):
                date = QDate.fromString(value, 'yyyy-MM-dd')
                widget.setDate(date if date.isValid() else widget.minimumDate())
                today = QDate.currentDate()
                widget.calendarWidget().setCurrentPage(today.year(), today.month())
            elif isinstance(widget, QPlainTextEdit):
                widget.setPlainText(value)
            elif isinstance(widget, QComboBox):
                widget.setCurrentText(value)
            elif isinstance(widget, QCheckBox):
                widget.setChecked(value)
            else:
                widget.setText(value)
        self.loading = False
        self.refresh()
        self.status.setText('Локальный черновик · ' + (data['updated'] or 'ещё не заполнен'))
        if self.store.dirty:
            self.status.setText('Есть несохранённое ТЗ в памяти. Повторите сохранение перед выходом.')

    def changed(self, field, value):
        if self.loading or not self.key:
            return
        self.store.change(self.key, field, value, self.labels[field])
        self.refresh()
        self.status.setText('Сохраняется локально…')
        self.save_timer.start()

    def flush(self):
        self.save_timer.stop()
        try:
            self.store.flush()
        except (OSError, ValueError):
            self.status.setText('Не удалось сохранить ТЗ. Текст остаётся в памяти; повторите сохранение перед выходом.')
            self.retry_button.show()
            return False
        self.retry_button.hide()
        if self.key and self.key in self.store.cache:
            self.status.setText('Сохранено локально · ' + self.store.cache[self.key]['updated'])
        return True

    def refresh(self):
        d = self.store.cache[self.key]
        missing = []
        if not d['purpose'].strip(): missing.append('назначение')
        if not d['views'] or int(d['views']) == 0: missing.append('количество ракурсов')
        if not any(d[k] for k in ('dwg', 'pdf', 'revit', 'fbx')): missing.append('чертежи / модели')
        if not d['materialsInfo']: missing.append('информация по материалам')
        if not d['refs']: missing.append('референсы')
        pending = []
        if d['viewStatus'] != VIEW_STATES[-1]: pending.append('ракурсы — ' + d['viewStatus'].lower())
        if d['actuality'] != ACTUALITY[1]: pending.append('актуальность: ' + d['actuality'].lower())
        self.summary.setText(' · '.join(filter(None, ['Не отмечено: '+', '.join(missing) if missing else '', 'Уточнить: '+'; '.join(pending) if pending else ''])) or 'Основные сведения отмечены')
        parts = [(self.labels[k], d[k]) for k in ('dayViews', 'eveningViews', 'otherViews') if d[k]]
        self.parts_button.setText('+ ' + (' · '.join(a+': '+b for a, b in parts) or 'Дневные / вечерние / другие'))
        warning = bool(d['views']) and sum(int(v) for _, v in parts) > int(d['views'])
        self.view_warning.setText('Сумма по видам больше общего количества' if warning else '')
        self.view_warning.setVisible(warning)
        show = d['actuality'] != ACTUALITY[1]
        self.discrepancy_button.setVisible(show)
        self.discrepancy_body.setVisible(show and self.discrepancy_button.isChecked())
        self.discrepancy_button.setText('+ Расхождения · ' + ('есть пояснение' if d['discrepancy'].strip() else 'добавить пояснение'))
        for key in ('materialsInfo', 'refs', 'screenshots'):
            self.controls[key].setStyleSheet('')
        links, seen = [], set()
        for line in d['links'].splitlines():
            matches = list(re.finditer(r'https?://[^\s<>\"\']+', line, re.I))
            for match in matches:
                url = match.group()
                try:
                    parsed = urlsplit(url)
                    if not parsed.hostname or url in seen: continue
                except ValueError:
                    continue
                seen.add(url)
                label = line[:match.start()].strip(' —–:|-') if len(matches) == 1 else ''
                links.append('<a style="color:#abc8ff" href="'+html.escape(url, quote=True)+'">'+html.escape(label or parsed.hostname)+' ↗</a>')
        self.link_list.setText(' &nbsp; · &nbsp; '.join(links) or 'Добавьте карту, референсы или другие материалы')
        self.history_text.setPlainText('\n\n'.join(f"{h['at']} · {h['field']}\n{h['before']} → {h['after']}" for h in d['history']))

    def open_link(self, url):
        if getattr(self.window(), "offline_demo", False):
            self.status.setText("Внешние ссылки отключены в демо")
            return
        if QUrl(url).scheme().lower() in ('http', 'https'):
            QDesktopServices.openUrl(QUrl(url))

    def open_source(self):
        if getattr(self.window(), "offline_demo", False):
            self.window().open_local_folder(None)
            return
        root = self.project.get('local_root_path') or self.project.get('local_path')
        if root and (Path(root) / 'Source').is_dir():
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(Path(root) / 'Source')))
        else:
            self.status.setText('Локальная папка Source не найдена')

    def toggle_expanded(self):
        self.expanded = not self.expanded
        self.expand_button.setText('↙ Обычный вид' if self.expanded else '↗ Развернуть ТЗ')
        self.expandedChanged.emit(self.expanded)
