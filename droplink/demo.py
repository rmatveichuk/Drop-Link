"""A separate offline entry point using temporary project files and in-memory services."""
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlsplit
import os
import socket
import sys
import tempfile
import time

from dropbox.files import FileMetadata
from PyQt6.QtCore import QTimer, Qt
from PyQt6.QtGui import QFont, QImage, QPainter
from PyQt6.QtSvg import QSvgRenderer
from PyQt6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

from . import config, providers
from .brief import BriefStore, project_key
from .config import ConfigManager, normalize_config
from .runtime import resource_path
from .sync import bytes_content_hash
from .ui import MainWindow

PROJECTS = ("30003 - Courtyard House", "30002 - North Loft", "30001 - Garden Studio")
VIEWER = {"id": 91, "username": "Alex", "initials": "AL", "color": "#3579b0"}


class DemoCloud:
    """Mimic only the SDK calls used by the small built-in fixtures."""
    def __init__(self):
        self.files = {}

    def put(self, path, content):
        self.files[path.lower()] = (path, content)

    def users_get_current_account(self):
        return SimpleNamespace()

    def close(self):
        pass

    def metadata(self, path):
        display, data = self.files[path.lower()]
        value = bytes_content_hash(data)
        return FileMetadata(name=display.rsplit("/", 1)[-1], id="id:demo",
                            client_modified=datetime(2026, 1, 2), server_modified=datetime(2026, 1, 2),
                            rev=value[:12], size=len(data), path_display=display,
                            path_lower=display.lower(), content_hash=value)

    def files_list_folder(self, path, recursive):
        prefix = path.lower() + "/"
        items = [self.metadata(k) for k in self.files if k.startswith(prefix)]
        return SimpleNamespace(entries=items, has_more=False)

    def files_upload(self, data, path, *, mode, autorename, strict_conflict, content_hash, **kwargs):
        if not mode.is_add() or autorename or not strict_conflict or path.lower() in self.files:
            raise FileExistsError("Путь занят")
        if bytes_content_hash(data) != content_hash:
            raise OSError("Содержимое изменилось")
        self.put(path, bytes(data))
        return self.metadata(path)

    def files_download_to_file(self, path, remote_path, rev):
        if self.metadata(remote_path).rev != rev:
            raise OSError("Изменилась версия файла")
        Path(path).write_bytes(self.files[remote_path.lower()][1])


class DemoTasks:
    team_id = "demo"

    def __init__(self):
        self.active = {}
        self.entries = []
        self.tasks = {}
        for n, project in enumerate(PROJECTS):
            rows = []
            for i, (caption, hours) in enumerate((("Главный ракурс", 3), ("Проверка материалов", 2),
                                                  ("Вечерний свет", 1), ("Подготовка чертежей", 1))):
                owner = VIEWER if i < 3 else dict(id=17, username="Sam", initials="SA")
                rows.append({"id": f"{n}-{i}", "name": caption, "list": {"name": project},
                             "assignees": [owner], "time_spent": hours * 3600000,
                             "status": {"status": "В работе", "color": ["#5ca5ff", "#6fd0a6", "#dbb370", "#aaa"][i]}})
            self.tasks[project] = rows

    def get_user(self):
        return {"user": VIEWER}

    def get_tasks_for_project(self, name):
        return self.tasks[name]

    def get_current_time_entry(self):
        return self.active

    def start_timer(self, task_id):
        task = next(t for rows in self.tasks.values() for t in rows if t["id"] == task_id)
        self.active = {"task": task, "start": int(time.time() * 1000)}
        return {"data": self.active}

    def stop_timer(self):
        if self.active:
            started = self.active["start"]
            duration = max(1, int(time.time() * 1000) - started)
            task = self.active["task"]
            self.entries.append(self._entry(task, started, duration, "timer-" + str(started)))
            task["time_spent"] += duration
            self.active = {}
        return {"data": {}}

    @staticmethod
    def _entry(task, start, duration, ident):
        return {"id": ident, "user": VIEWER, "start": start, "end": start + duration, "duration": duration,
                "task_location": {"list_name": task["list"]["name"]}, "task": {"name": task["name"]}}

    def _request(self, method, endpoint):
        parsed = urlsplit(endpoint)
        if method != "GET" or not parsed.path.endswith("/time_entries"):
            raise ValueError("Только тестовый отчёт")
        start = int(parse_qs(parsed.query)["start_date"][0])
        entries = list(self.entries)
        for i, tasks in enumerate(self.tasks.values()):
            for j, task in enumerate(tasks[:3]):
                ts = start + ((i * 24) + 9 + j * 3) * 3600000
                entries.append(self._entry(task, ts, (3 - j) * 3600000, "fixture-" + task["id"]))
        return {"data": entries}


def build_fixtures(root):
    cloud, tasks = DemoCloud(), DemoTasks()
    settings = {k: "offline" for k in ("dropbox_app_key", "dropbox_app_secret", "dropbox_refresh_token",
                                      "clickup_api_key", "clickup_team_id")}
    projects = {}
    store = BriefStore(root / "briefs")
    image = QImage(960, 540, QImage.Format.Format_RGB32)
    image.fill(Qt.GlobalColor.white)
    painter = QPainter(image)
    svg = QSvgRenderer(resource_path("assets/courtyard.svg"))
    svg.render(painter)
    painter.end()
    if not svg.isValid():
        raise ValueError("Sample artwork missing")
    for i, title in enumerate(PROJECTS):
        local = root / "2026" / title
        remote = "/Demo/" + title
        folders = {folder: {"enabled": folder != "Project", "direction": "download" if folder == "Source" else "upload"}
                   for folder in ("Output", "Project", "Source")}
        for folder in folders:
            (local / folder).mkdir(parents=True)
        projects[title] = {"active": True, "local_root_path": str(local), "dropbox_root_path": remote,
                           "folders": folders}
        (local / "Project" / "private-draft.txt").write_text("Local working draft", encoding="utf-8")
        (local / "Output" / "notes.txt").write_text("Updated notes", encoding="utf-8")
        cloud.put(remote + "/Output/notes.txt", b"Previously delivered notes")
        (local / "Source" / "materials.txt").write_text("Keep this copy", encoding="utf-8")
        cloud.put(remote + "/Source/materials.txt", b"Another revision")
        cloud.put(remote + "/Source/lighting.txt", b"Use a warm evening sky")
        if not image.save(str(local / "Output" / "courtyard.png")):
            raise OSError("Could not create sample file")
        key = project_key(title, projects[title])
        for field, value in {"purpose": "Презентация проекта", "views": str(3+i), "dwg": True, "pdf": True,
                             "viewStatus": "Утверждены", "actuality": "Полное соответствие",
                             "description": "Подготовить серию визуализаций для " + title.split(" - ")[1] +
                                            ".\n\nДневной вид со двора, входная группа и вечерний ракурс. "
                                            "В материалах фасада сохранить тёплый оттенок дерева.",
                             "materialsInfo": True, "refs": True, "hours": "16",
                             "questions": "Какой вариант подсветки оставить у входа?"}.items():
            store.change(key, field, value, field)
    store.flush()
    config.CONFIG_FILE = root / "config.json"
    if not ConfigManager.save_config(normalize_config({"settings": settings, "projects": projects})):
        raise OSError("Unable to initialize temporary demo")
    providers.dropbox_factory = lambda **kw: cloud
    providers.clickup_factory = lambda *args: tasks
    return cloud, tasks


class DemoWindow(MainWindow):
    offline_demo = True

    def __init__(self, root):
        self.cloud, self.demo_tasks = build_fixtures(root)
        super().__init__(auto_sync_enabled=False)
        self.setWindowTitle("Drop Link  /  Offline demo")
        self.add_project_button.hide()
        self.table.setContextMenuPolicy(Qt.ContextMenuPolicy.NoContextMenu)
        self.btn_open_local.setText("На ПК")
        self.btn_open_cloud.setText("В облаке")
        self.status_indicator.setText("Демо · без подключения")
        for n in range(self.table.rowCount()):
            if self.table.item(n, 0).text() == PROJECTS[0]:
                self.table.selectRow(n)
                break

    def init_tray(self):
        self.tray_icon = QSystemTrayIcon(self)

    def closeEvent(self, event):
        self.close_app()
        event.accept()

    def start_guide(self):
        QMessageBox.information(self, "Drop Link · демо",
            "1. Выбери Courtyard House и нажми «План».\n"
            "2. Запусти синхронизацию. Новый файл появится на ПК и ещё один в облаке.\n"
            "3. Открой «Итоги». Два файла добавлены, два пропущены.\n"
            "4. Повтори запуск. Теперь добавлено 0 и пропущено 4.\n\n"
            "Также доступны задания, таймер, отчёт и редактор ТЗ. Все данные вымышлены. "
            "Демо сбрасывается при закрытии.")

    def load_project_into_sidebar(self, project_name):
        super().load_project_into_sidebar(project_name)
        self.sidebar_path_local.setText("ПК  /  Demo  /  " + project_name)
        self.sidebar_path_local.setToolTip("Временная папка демо")
        self.sidebar_path_cloud.setText("Dropbox  /  Demo  /  " + project_name)

    def open_local_folder(self, *_):
        self.sidebar_open_local_clicked()

    def sidebar_open_local_clicked(self):
        if self.current_sidebar_project:
            root = Path(self.config["projects"][self.current_sidebar_project]["local_root_path"])
            paths = sorted(f.relative_to(root).as_posix() for f in root.rglob("*") if f.is_file())
            QMessageBox.information(self, "Демо · на ПК", "\n".join(paths))

    def sidebar_open_cloud_clicked(self):
        if self.current_sidebar_project:
            prefix = "/Demo/" + self.current_sidebar_project + "/"
            paths = sorted(p[len(prefix):] for p, _ in self.cloud.files.values() if p.startswith(prefix))
            QMessageBox.information(self, "Демо · в облаке", "\n".join(paths))

    def open_time_report(self):
        from .time_report_view import TimeReportDialog
        dialog = TimeReportDialog(self)
        dialog.fetch()
        dialog.exec()
        dialog.deleteLater()


def offline(*args, **kwargs):
    raise OSError("Network disabled in Drop Link demo")


def main():
    smoke = "--smoke-test" in sys.argv
    if smoke:
        os.environ["QT_QPA_PLATFORM"] = "offscreen"
    socket.create_connection = socket.socket.connect = socket.socket.connect_ex = offline
    app = QApplication([sys.argv[0]])
    app.setFont(QFont("Segoe UI", 10))
    with tempfile.TemporaryDirectory(prefix="droplink-demo-") as work:
        window = DemoWindow(Path(work))
        window.show()
        if smoke:
            QTimer.singleShot(650, window.close_app)
        return app.exec()
