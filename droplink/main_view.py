"""Compact desktop workspace. Business actions remain in MainWindow."""
from PyQt6.QtCore import Qt, QSize
from PyQt6.QtGui import QIcon, QPainter
import re
from .runtime import resource_path
from .interface_icons import interface_icon
from .ui_support import get_play_icon, get_stop_icon
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QLineEdit,
    QTableWidget, QHeaderView, QAbstractItemView, QCheckBox, QComboBox,
    QGridLayout, QTreeWidget, QTextEdit, QProgressBar, QFrame, QSizePolicy, QMenu,
)

STYLE = """
QMainWindow, QDialog, QMessageBox, QWidget#centralWidget { background: #191d22; }
QWidget { color: #e4e8ee; font-family: 'Segoe UI'; font-size: 12px; }
QWidget#navigator, QWidget#sidebarPanel, QWidget#previewPanel, QWidget#clickupPanel,
QWidget#briefPanel { background: #22272e; border: 1px solid #323a45; border-radius: 7px; }
QLabel { background: transparent; border: none; }
QPushButton { background: #416fd6; border: 1px solid #4b78dc; border-radius: 6px;
 padding: 8px 12px; font-size: 13px; }
QPushButton:hover { background: #527ee2; }
QPushButton:disabled { color: #77808e; background: #2b3038; border-color: #363e48; }
QPushButton[secondary="true"] { background: #2a3039; border-color: #3b4552; }
QLineEdit { background: #282e36; border: 1px solid #3b4552; border-radius: 6px;
 padding: 8px; font-size: 13px; }
QComboBox { background: #282e36; border: 1px solid #3b4552; border-radius: 4px; padding: 4px; }
QComboBox QAbstractItemView { background: #282e36; selection-background-color: #345083; }
QTableWidget, QTreeWidget { background: #20252c; border: none; gridline-color: #313944; }
QTableWidget::item { padding: 6px; border-bottom: 1px solid #303843; }
QTableWidget::item:selected, QTreeWidget::item:selected { background: #304674; color: white; }
QTreeWidget { font-size: 11px; }
QHeaderView::section { background: #262c34; color: #9ba6b5; border: none; padding: 4px; font-size: 10px; }
QTextEdit { background: #161a20; border: 1px solid #343d49; font: 12px 'Consolas'; }
QProgressBar { border: 1px solid #3b4552; text-align: center; max-height: 16px; }
QProgressBar::chunk { background: #416fd6; }
QToolTip { background: #282e36; color: white; border: 1px solid #526078; }
QMenu { background: #22272e; border: 1px solid #3b4552; padding: 5px; }
QMenu::item { padding: 8px 24px; }
QMenu::item:selected { background: #304674; }
QFrame#headerTimer { background: #262c34; border: 1px solid #434d5b; border-radius: 9px; }
QPushButton#settingsMenu { background: transparent; border: none; padding: 8px 18px 8px 10px; }
QPushButton[headerLink="true"] { background: transparent; border: none; padding: 4px 8px; color: #b7c3d4; }
QPushButton[headerLink="true"]:hover { color: #ffffff; }
"""


class HeadingLabel(QLabel):
    """Keep one line without letting long project names push actions offscreen."""
    def __init__(self, text=""):
        super().__init__(text)
        self.setTextFormat(Qt.TextFormat.PlainText)
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.setMinimumWidth(0)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setPen(self.palette().windowText().color())
        text = self.fontMetrics().elidedText(self.text(), Qt.TextElideMode.ElideRight, self.contentsRect().width())
        painter.drawText(self.contentsRect(), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter, text)


def set_project_heading(w, name=None):
    title, detail = name or "Выберите проект", ""
    if name:
        # Only move an explicit trailing parenthetical detail, never infer an address.
        match = re.fullmatch(r"(.+?)\s+\(([^()]+)\)", name)
        if match:
            title, detail = match.groups()
        title = re.sub(r"^(\d{4,6})\s*[-–—]\s*", r"\1 — ", title)
    w.sidebar_title.setText(title)
    w.sidebar_title.setToolTip(name or "")
    w.project_subtitle.setText(detail)
    w.project_subtitle.setToolTip(detail)
    w.project_subtitle.setVisible(bool(detail))


def button(text, action, secondary=False):
    widget = QPushButton(text)
    widget.setProperty("secondary", secondary)
    widget.clicked.connect(action)
    return widget


def panel(name):
    widget = QWidget()
    widget.setObjectName(name)
    layout = QVBoxLayout(widget)
    layout.setContentsMargins(12, 10, 12, 10)
    layout.setSpacing(8)
    return widget, layout


def build_main_view(w):
    w.setWindowTitle("Drop Link")
    w.setMinimumSize(1280, 720)
    w.resize(1520, 900)
    w.setStyleSheet(STYLE)
    central = QWidget()
    central.setObjectName("centralWidget")
    outer = QVBoxLayout(central)
    outer.setContentsMargins(14, 12, 14, 12)
    outer.setSpacing(12)
    header = QHBoxLayout()
    mark = QLabel()
    mark.setPixmap(QIcon(resource_path('icon.ico')).pixmap(28, 28))
    header.addWidget(mark)
    title = QLabel("Drop Link   /   DEMO" if getattr(w, "offline_demo", False) else "Drop Link")
    title.setStyleSheet("font-size: 20px; font-weight: 600;")
    header.addWidget(title)
    header.addStretch()
    note = QLabel("Только новые файлы")
    note.setToolTip("Существующие файлы не заменяются и не удаляются")
    header.addWidget(note)
    w.status_indicator = QLabel("Готово")
    w.status_indicator.setStyleSheet("color: #9bce94;")
    w.status_indicator.setTextFormat(Qt.TextFormat.PlainText)
    w.status_indicator.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
    w.status_indicator.setMaximumWidth(340)
    header.addWidget(w.status_indicator, 3)
    w.header_timer = QFrame()
    w.header_timer.setObjectName('headerTimer')
    w.header_timer.setFixedHeight(38)
    timer_layout = QHBoxLayout(w.header_timer)
    timer_layout.setContentsMargins(10, 4, 6, 4)
    timer_layout.setSpacing(8)
    clock = QLabel()
    clock.setPixmap(interface_icon('clock').pixmap(22, 22))
    timer_layout.addWidget(clock)
    w.header_timer_time = QLabel('00:00:00')
    w.header_timer_time.setStyleSheet('font-size: 16px; font-weight: 600;')
    w.header_timer_time.setMinimumWidth(76)
    timer_layout.addWidget(w.header_timer_time)
    w.header_timer_action = button('', w.toggle_header_timer, True)
    w.header_timer_action.setIcon(get_play_icon())
    w.header_timer_action.setFixedSize(28, 28)
    w.header_timer_action.setStyleSheet('padding: 4px; border: none; background: transparent;')
    w.header_timer_action.setEnabled(False)
    timer_layout.addWidget(w.header_timer_action)
    w.header_timer.setToolTip('Запустите задачу в ClickUp — здесь появится её таймер')
    header.addWidget(w.header_timer)
    for text, callback in (("Моё время", w.open_time_report), ("Доступ MCP", w.configure_mcp_access)):
        if getattr(w, "offline_demo", False) and text == "Доступ MCP":
            continue
        link = button(text, callback)
        link.setProperty('headerLink', True)
        link.setCursor(Qt.CursorShape.PointingHandCursor)
        link.setFixedHeight(30)
        header.addWidget(link)
    w.settings_menu_button = QPushButton('Настройки')
    w.settings_menu_button.setObjectName('settingsMenu')
    w.settings_menu_button.setFixedHeight(38)
    w.settings_menu_button.setIcon(interface_icon('settings'))
    w.settings_menu_button.setIconSize(QSize(24, 24))
    menu = QMenu(w.settings_menu_button)
    menu.addAction('Настройки приложения', w.open_settings)
    w.settings_menu_button.setMenu(menu)
    if getattr(w, "offline_demo", False):
        w.settings_menu_button.hide()
        guide = button("Как проверить", w.start_guide, True)
        header.addWidget(guide)
    else:
        header.addWidget(w.settings_menu_button)
    outer.addLayout(header)
    body = QHBoxLayout()
    body.setSpacing(12)
    nav, nav_layout = panel("navigator")
    nav.setFixedWidth(280)
    w.projects_count = QLabel("Проекты")
    w.projects_count.setStyleSheet("font-size: 16px; font-weight: 600;")
    nav_layout.addWidget(w.projects_count)
    w.search_input = QLineEdit()
    w.search_input.setPlaceholderText("Поиск по номеру или названию")
    nav_layout.addWidget(w.search_input)
    filters = QHBoxLayout()
    w.activity_filter = QComboBox()
    w.activity_filter.addItems(["Активные", "Все", "Неактивные"])
    w.year_filter = QComboBox()
    w.year_filter.addItem("Все годы", "")
    filters.addWidget(w.activity_filter)
    filters.addWidget(w.year_filter)
    nav_layout.addLayout(filters)
    w.table = QTableWidget(0, 3)
    w.table.setHorizontalHeaderLabels(["Проект", "Путь", "Статус"])
    w.table.setColumnHidden(1, True)
    w.table.setColumnHidden(2, True)
    w.table.horizontalHeader().hide()
    w.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    w.table.verticalHeader().hide()
    w.table.verticalHeader().setDefaultSectionSize(38)
    w.table.setShowGrid(False)
    w.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
    w.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
    w.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
    w.table.setSortingEnabled(True)
    w.table.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
    w.table.customContextMenuRequested.connect(w.show_table_context_menu)
    w.table.itemSelectionChanged.connect(w.on_table_selection_changed)
    nav_layout.addWidget(w.table, 1)
    w.add_project_button = button("+  Добавить проект", w.open_add_project_dialog, True)
    nav_layout.addWidget(w.add_project_button)
    body.addWidget(nav)
    workspace = QVBoxLayout()
    workspace.setSpacing(12)
    project_header = QHBoxLayout()
    project_header.setSpacing(12)
    heading = QWidget()
    heading.setMinimumWidth(0)
    heading_layout = QVBoxLayout(heading)
    heading_layout.setContentsMargins(0, 0, 0, 0)
    heading_layout.setSpacing(2)
    w.sidebar_title = HeadingLabel("Выберите проект")
    w.sidebar_title.setStyleSheet("font-size: 28px; font-weight: 600;")
    w.sidebar_title.setFixedHeight(38)
    w.project_subtitle = HeadingLabel()
    w.project_subtitle.setStyleSheet("font-size: 13px; color: #a7b1be;")
    w.project_subtitle.setFixedHeight(20)
    w.project_subtitle.hide()
    heading_layout.addWidget(w.sidebar_title)
    heading_layout.addWidget(w.project_subtitle)
    heading.setFixedHeight(60)
    project_header.addWidget(heading, 1)
    w.active_checkbox = QCheckBox("Активный")
    w.active_checkbox.setEnabled(False)
    w.active_checkbox.toggled.connect(w.set_current_project_active)
    project_header.addWidget(w.active_checkbox)
    w.btn_open_local = button("Папка на ПК", w.sidebar_open_local_clicked, True)
    w.btn_open_cloud = button("Dropbox", w.sidebar_open_cloud_clicked, True)
    project_header.addWidget(w.btn_open_local)
    project_header.addWidget(w.btn_open_cloud)
    workspace.addLayout(project_header)
    w.selection_hint = QLabel("")
    w.selection_hint.setStyleSheet("color: #d7b56d; font-size: 11px;")
    w.selection_hint.hide()
    workspace.addWidget(w.selection_hint)
    cards = QHBoxLayout()
    cards.setAlignment(Qt.AlignmentFlag.AlignLeft)
    cards.setSpacing(10)
    w.sidebar, sync_layout = panel("sidebarPanel")
    w.sidebar.setFixedWidth(275)
    w.sidebar.setFixedHeight(250)
    w.sidebar_placeholder = QLabel("Выберите проект для настройки")
    sync_layout.addWidget(w.sidebar_placeholder)
    w.sidebar_scroll = QWidget()
    details = QVBoxLayout(w.sidebar_scroll)
    details.setContentsMargins(0, 0, 0, 0)
    details.setSpacing(6)
    label = QLabel("Синхронизация папок")
    label.setStyleSheet("font-weight: 600;")
    details.addWidget(label)
    w.sidebar_path_local = QLabel()
    w.sidebar_path_cloud = QLabel()
    for path in (w.sidebar_path_local, w.sidebar_path_cloud):
        path.setStyleSheet("font-size: 11px; color: #9da9b9;")
        path.setMaximumHeight(16)
        details.addWidget(path)
    grid = QGridLayout()
    for row, folder in enumerate(("Output", "Project", "Source")):
        check = QCheckBox(folder)
        combo = QComboBox()
        combo.addItems(["ПК → Облако", "Облако → ПК"])
        setattr(w, "chk_" + folder.lower(), check)
        setattr(w, "cb_" + folder.lower() + "_dir", combo)
        check.toggled.connect(w.save_sidebar_settings)
        combo.currentIndexChanged.connect(w.save_sidebar_settings)
        grid.addWidget(check, row, 0)
        grid.addWidget(combo, row, 1)
    details.addLayout(grid)
    w.btn_sync_project = button("Синхронизировать проект", w.sidebar_sync_clicked)
    sync_actions = QHBoxLayout()
    w.btn_preview_sync = button("План", w.preview_sync, True)
    w.btn_preview_sync.setToolTip("Показать, какие папки будут проверены и сколько файлов можно добавить")
    w.btn_sync_project.setText("Синхронизировать")
    sync_actions.addWidget(w.btn_preview_sync)
    sync_actions.addWidget(w.btn_sync_project, 1)
    details.addLayout(sync_actions)
    details.addStretch()
    sync_layout.addWidget(w.sidebar_scroll)
    w.sidebar_scroll.hide()
    cards.addWidget(w.sidebar)
    w.preview_sidebar, preview = panel("previewPanel")
    w.preview_sidebar.setFixedWidth(275)
    w.preview_sidebar.setFixedHeight(250)
    preview.addWidget(QLabel("Последняя работа · Output"))
    w.preview_placeholder = QLabel("Выберите проект для предпросмотра")
    w.preview_placeholder.setWordWrap(True)
    preview.addWidget(w.preview_placeholder)
    w.preview_scroll = QWidget()
    image_layout = QVBoxLayout(w.preview_scroll)
    image_layout.setContentsMargins(0, 0, 0, 0)
    image_layout.setSpacing(5)
    w.preview_image = QLabel("Нет изображения")
    w.preview_image.setFixedSize(249, 140)
    w.preview_image.setAlignment(Qt.AlignmentFlag.AlignCenter)
    w.preview_image.setStyleSheet("background: #15191e; color: #8c98aa;")
    image_layout.addWidget(w.preview_image)
    w.preview_files = QLabel()
    w.preview_files.setStyleSheet("font-size: 11px; color: #a7b1be;")
    w.preview_files.setFixedSize(249, 28)
    w.preview_files.setTextFormat(Qt.TextFormat.PlainText)
    image_layout.addWidget(w.preview_files)
    preview.addWidget(w.preview_scroll)
    w.preview_scroll.hide()
    cards.addWidget(w.preview_sidebar)
    w.clickup_sidebar, clickup = panel("clickupPanel")
    w.clickup_sidebar.setMinimumWidth(360)
    w.clickup_sidebar.setFixedHeight(250)
    clickup_header = QHBoxLayout()
    w.clickup_title = QLabel("ClickUp")
    w.clickup_title.setStyleSheet("font-size: 13px; font-weight: 600;")
    w.chk_only_my_tasks = QCheckBox("Только мои")
    w.chk_only_my_tasks.setChecked(True)
    w.chk_only_my_tasks.toggled.connect(w.on_only_my_tasks_toggled)
    w.btn_refresh_clickup = button("Обн.", w.refresh_clickup_tasks, True)
    w.btn_refresh_clickup.setFixedWidth(40)
    w.btn_refresh_clickup.setStyleSheet("padding: 4px;")
    clickup_header.addWidget(w.clickup_title, 1)
    clickup_header.addWidget(w.chk_only_my_tasks)
    clickup_header.addWidget(w.btn_refresh_clickup)
    clickup.addLayout(clickup_header)
    w.clickup_placeholder = QLabel("Выберите проект для загрузки задач")
    w.clickup_placeholder.setWordWrap(True)
    clickup.addWidget(w.clickup_placeholder)
    w.clickup_tree = QTreeWidget()
    w.clickup_tree.setColumnCount(4)
    w.clickup_tree.setHeaderLabels(["Задача", "Исп.", "PM", "Время / Таймер"])
    w.clickup_tree.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
    for column, width in ((1, 44), (2, 30), (3, 140)):
        w.clickup_tree.header().setSectionResizeMode(column, QHeaderView.ResizeMode.Fixed)
        w.clickup_tree.setColumnWidth(column, width)
    clickup.addWidget(w.clickup_tree, 1)
    w.clickup_tree.hide()
    cards.addWidget(w.clickup_sidebar, 1)
    workspace.addLayout(cards)
    from .brief_view import BriefEditor
    from . import config as config_module
    w.brief_editor = BriefEditor(config_module.CONFIG_FILE.parent / 'briefs', w)
    def expand_brief(expanded):
        w.sidebar.setVisible(not expanded)
        w.clickup_sidebar.setVisible(not expanded)
        w.preview_sidebar.setFixedHeight(100 if expanded else 250)
        w.preview_image.setFixedSize(100 if expanded else 249, 45 if expanded else 140)
        if getattr(w, '_brief_preview_data', None):
            w.on_preview_ready(*w._brief_preview_data)
        w.preview_files.setVisible(not expanded)
    w.brief_editor.expandedChanged.connect(expand_brief)
    workspace.addWidget(w.brief_editor, 1)
    w.progress_container = QWidget()
    w.progress_layout = QVBoxLayout(w.progress_container)
    w.progress_layout.setContentsMargins(0, 0, 0, 0)
    w.progress_label = QLabel()
    w.progress_bar = QProgressBar()
    w.progress_layout.addWidget(w.progress_label)
    w.progress_layout.addWidget(w.progress_bar)
    w.progress_label.hide()
    w.progress_bar.hide()
    workspace.addWidget(w.progress_container)
    footer = QHBoxLayout()
    w.log_button = button("Журнал +", w.toggle_log, True)
    footer.addWidget(w.log_button)
    w.summary_button = button("Итоги", w.open_last_report, True)
    w.summary_button.setEnabled(False)
    w.summary_button.setToolTip("Итоги последней синхронизации по папкам")
    footer.addWidget(w.summary_button)
    footer.addStretch()
    footer.addWidget(button("Синхронизировать активные", w.manual_sync_all))
    workspace.addLayout(footer)
    w.log_view = QTextEdit()
    w.log_view.setReadOnly(True)
    w.log_view.document().setMaximumBlockCount(2000)
    w.log_view.setFixedHeight(150)
    w.log_view.hide()
    workspace.addWidget(w.log_view)
    body.addLayout(workspace, 1)
    outer.addLayout(body, 1)
    w.setCentralWidget(central)
    for action in (w.btn_open_local, w.btn_open_cloud):
        action.ensurePolished()
        action.setFixedWidth(round(action.sizeHint().width() * 1.5))
        action.setIcon(interface_icon('folder' if action is w.btn_open_local else 'dropbox'))
        action.setIconSize(QSize(22, 22))
    w.url_input = QLineEdit(w)
    w.url_input.hide()
    w.search_input.textChanged.connect(w.filter_projects)
    w.activity_filter.currentIndexChanged.connect(w.filter_projects)
    w.year_filter.currentIndexChanged.connect(w.filter_projects)
