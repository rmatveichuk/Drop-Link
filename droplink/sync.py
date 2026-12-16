"""Add missing files only: never replace, rename or delete existing project files."""
from . import providers

import hashlib
import os
import tempfile
import time
from copy import deepcopy
from datetime import datetime, timezone

import dropbox
from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot

from .config import ConfigManager, STANDARD_FOLDERS
from .project_paths import is_ignored_file

CHUNK_SIZE = 4 * 1024 * 1024


def file_signature(path):
    stat = os.stat(path)
    return stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns, stat.st_ino


def content_hash(path):
    """Dropbox's SHA-256 of 4 MiB block hashes (including the empty-file case)."""
    overall = hashlib.sha256()
    with open(path, "rb") as stream:
        while block := stream.read(CHUNK_SIZE):
            overall.update(hashlib.sha256(block).digest())
    return overall.hexdigest()


def bytes_content_hash(data):
    """Dropbox hash for the bytes in one upload request, not the whole session."""
    overall = hashlib.sha256()
    for offset in range(0, len(data), 4 * 1024 * 1024):
        overall.update(hashlib.sha256(data[offset:offset + 4 * 1024 * 1024]).digest())
    return overall.hexdigest()


def checked_local_path(root, relative):
    if not relative or any(part in ("", ".", "..") for part in relative.replace("\\", "/").split("/")):
        raise ValueError(f"Некорректный относительный путь: '{relative}'.")
    root = os.path.realpath(root)
    target = os.path.realpath(os.path.join(root, relative.replace("/", os.sep)))
    if os.path.commonpath([root, target]) != root or target == root:
        raise ValueError(f"Путь выходит за пределы папки проекта: '{relative}'.")
    return target


def sync_rows(config, names):
    return [{"project": name, "folder": folder,
             "direction": state.get("direction", "upload"),
             "enabled": bool(state.get("enabled")), "add": 0,
             "skip_existing": 0, "errors": 0, "checked": False}
            for name in dict.fromkeys(names) if name in config.get("projects", {})
            for folder in STANDARD_FOLDERS
            for state in [config["projects"][name].get("folders", {}).get(folder) or {}]]


class SyncWorker(QObject):
    report_ready = pyqtSignal(object)
    log_message = pyqtSignal(str)
    sync_finished = pyqtSignal(bool, str)
    project_status_changed = pyqtSignal(str, str)
    progress_changed = pyqtSignal(int, int, str)

    def __init__(self):
        super().__init__()
        self.is_running = False

    @pyqtSlot(dict, list)
    def run_sync(self, config, projects_to_sync):
        if self.is_running:
            self.log_message.emit("Синхронизация уже запущена. Повторный запрос пропущен.")
            return
        self.is_running = True
        self.report = []
        success, message = False, "Ошибка синхронизации"
        dbx = None
        try:
            if not projects_to_sync:
                success, message = True, "Нет выбранных проектов"
                return
            self.report = sync_rows(config, projects_to_sync)
            if not self.report:
                raise ValueError("Проект отсутствует в настройках")
            if not any(row["enabled"] for row in self.report):
                success, message = True, "Нет выбранных папок"
                return
            initial = deepcopy(config)
            result = deepcopy(initial)
            settings = result["settings"]
            if not all(settings.get(key) for key in ("dropbox_app_key", "dropbox_app_secret", "dropbox_refresh_token")):
                raise ValueError("Не настроены ключи авторизации Dropbox.")
            dbx = (providers.dropbox_factory or dropbox.Dropbox)(
                oauth2_refresh_token=settings["dropbox_refresh_token"],
                app_key=settings["dropbox_app_key"], app_secret=settings["dropbox_app_secret"],
            )
            dbx.users_get_current_account()
            self.log_message.emit("====== Старт синхронизации ======")
            success = self._sync_projects(dbx, result, projects_to_sync)
            if not ConfigManager.update_sync_state(initial, result):
                raise OSError("Не удалось сохранить состояние синхронизации: " + ConfigManager.last_error)
            added = sum(r["add"] for r in self.report)
            skipped = sum(r["skip_existing"] for r in self.report)
            message = (f"Добавлено {added} · пропущено {skipped}" if success
                       else "Есть ошибки, проверьте журнал")
            self.log_message.emit(message)
        except Exception as error:
            success = False
            message = str(error)
            self.log_message.emit(f"Ошибка синхронизации: {error}")
        finally:
            if dbx is not None:
                try:
                    dbx.close()
                except Exception:
                    pass
            self.is_running = False
            self.log_message.emit("====== Синхронизация завершена ======")
            self.report_ready.emit({"rows": self.report, "ok": success, "message": message})
            self.sync_finished.emit(success, message)

    def _sync_projects(self, dbx, config, projects_to_sync):
        projects = config["projects"]
        self.report = sync_rows(config, projects_to_sync)
        by_key = {(row["project"], row["folder"]): row for row in self.report}
        all_success = True
        for name in projects_to_sync:
            if name not in projects:
                continue
            project = projects[name]
            if not any(by_key[name, f]["enabled"] for f in STANDARD_FOLDERS):
                self.project_status_changed.emit(name, "Нет выбранных папок")
                continue
            self.project_status_changed.emit(name, "Проверка...")
            project_success = True
            for folder in STANDARD_FOLDERS:
                state = project.get("folders", {}).get(folder)
                if not state or not state.get("enabled", False):
                    continue
                try:
                    row = by_key[name, folder]
                    self._current_row = row
                    local_root = project.get("local_root_path", "")
                    cloud_root = project.get("dropbox_root_path", "")
                    if not local_root or not os.path.isabs(local_root) or not cloud_root.startswith("/") or cloud_root == "/":
                        raise ValueError("Не задан корректный корневой путь проекта.")
                    local_path = checked_local_path(local_root, folder)
                    cloud_path = cloud_root.rstrip("/") + "/" + folder
                    started_at = time.time()
                    cloud_files = self._list_files(dbx, cloud_path)
                    direction = state.get("direction", "upload")
                    if direction == "upload":
                        self.project_status_changed.emit(name, f"{folder}: Загрузка...")
                        folder_success = self._upload_folder(dbx, local_path, cloud_path, cloud_files)
                    elif direction == "download":
                        self.project_status_changed.emit(name, f"{folder}: Скачивание...")
                        os.makedirs(local_path, exist_ok=True)
                        folder_success = self._download_folder(dbx, local_path, cloud_path, cloud_files)
                    else:
                        raise ValueError(f"Неизвестное направление синхронизации: {direction}")
                    row["checked"] = True
                    if folder_success:
                        state["last_sync_timestamp"] = started_at
                    else:
                        project_success = False
                except Exception as error:
                    row["errors"] += 1
                    self.log_message.emit(f"Ошибка '{name}/{folder}': {error}")
                    project_success = False
            self.project_status_changed.emit(name, "Готово (только новые)" if project_success else "Ошибка")
            all_success = all_success and project_success
        return all_success

    def _count(self, field):
        row = getattr(self, "_current_row", None)
        if row is not None:
            row[field] += 1

    @staticmethod
    def _list_files(dbx, path):
        files = {}
        response = dbx.files_list_folder(path, recursive=True)
        while True:
            for entry in response.entries:
                if isinstance(entry, dropbox.files.FileMetadata) and not is_ignored_file(entry.name):
                    if not entry.path_lower or not entry.path_lower.startswith(path.lower() + "/"):
                        raise ValueError("Dropbox вернул файл за пределами выбранной папки.")
                    files[entry.path_lower] = entry
            if not response.has_more:
                return files
            response = dbx.files_list_folder_continue(response.cursor)

    def _upload_folder(self, dbx, local_path, cloud_path, cloud_files):
        if not os.path.isdir(local_path):
            raise FileNotFoundError(f"Локальная папка отсутствует: {local_path}")
        candidates = []

        def walk_error(error):
            raise error

        for root, _, files in os.walk(local_path, onerror=walk_error):
            for name in files:
                if is_ignored_file(name):
                    continue
                relative = os.path.relpath(os.path.join(root, name), local_path).replace("\\", "/")
                path = checked_local_path(local_path, relative)
                remote_path = cloud_path + "/" + relative
                candidates.append((path, remote_path, cloud_files.get(remote_path.lower())))
        success = True
        skipped = 0
        for index, (path, remote_path, remote) in enumerate(candidates):
            try:
                if remote is not None:
                    skipped += 1
                    self._count("skip_existing")
                    continue
                signature = file_signature(path)
                local_hash = content_hash(path)
                if file_signature(path) != signature:
                    raise OSError("Файл изменился во время проверки; будет повторён в следующем цикле.")
                self.log_message.emit(f"Загрузка: {os.path.basename(path)}")
                self.upload_file_chunked(dbx, path, remote_path, index, len(candidates), local_hash)
                self._count("add")
                if file_signature(path) != signature:
                    raise OSError("Локальный файл изменился во время загрузки. Созданный облачный файл автоматически не заменяется.")
            except Exception as error:
                success = False
                self._count("errors")
                self.log_message.emit(f"Ошибка загрузки '{path}': {error}")
        if skipped:
            self.log_message.emit(f"Уже существуют в Dropbox, оставлены без изменений: {skipped}.")
        return success

    def upload_file_chunked(self, dbx, local_path, cloud_path, index, total, expected_hash):
        stat = os.stat(local_path)
        modified = datetime.fromtimestamp(stat.st_mtime, timezone.utc).replace(tzinfo=None)
        commit_args = dict(mode=dropbox.files.WriteMode.add, autorename=False, strict_conflict=True, client_modified=modified)

        def progress(count):
            ratio = min(count / stat.st_size, 1.0) if stat.st_size else 1.0
            percent = int((index + ratio) / max(total, 1) * 100)
            self.progress_changed.emit(percent, 100, f"Загрузка {index + 1} из {total}")

        with open(local_path, "rb") as stream:
            if stat.st_size <= CHUNK_SIZE:
                result = dbx.files_upload(stream.read(), cloud_path, content_hash=expected_hash, **commit_args)
                if result.content_hash != expected_hash:
                    raise OSError("Контрольная сумма загруженного файла не совпала.")
                progress(stat.st_size)
                return result
            first = stream.read(CHUNK_SIZE)
            session = dbx.files_upload_session_start(first, content_hash=bytes_content_hash(first))
            cursor = dropbox.files.UploadSessionCursor(session_id=session.session_id, offset=len(first))
            commit = dropbox.files.CommitInfo(path=cloud_path, **commit_args)
            progress(cursor.offset)
            while cursor.offset < stat.st_size:
                block = stream.read(min(CHUNK_SIZE, stat.st_size - cursor.offset))
                if not block:
                    raise OSError("Размер файла изменился во время загрузки.")
                final_offset = cursor.offset + len(block)
                if final_offset == stat.st_size:
                    result = dbx.files_upload_session_finish(block, cursor, commit, content_hash=bytes_content_hash(block))
                    if result.content_hash != expected_hash:
                        raise OSError("Контрольная сумма загруженного файла не совпала. Автоматическая замена или удаление запрещены.")
                else:
                    dbx.files_upload_session_append_v2(block, cursor, content_hash=bytes_content_hash(block))
                cursor.offset = final_offset
                progress(final_offset)
            return result

    def _download_folder(self, dbx, local_path, cloud_path, cloud_files):
        success = True
        skipped = 0
        for index, remote in enumerate(cloud_files.values()):
            try:
                display_path = remote.path_display or remote.path_lower
                relative = display_path[len(cloud_path):].lstrip("/")
                path = checked_local_path(local_path, relative)
                if os.path.lexists(path):
                    skipped += 1
                    self._count("skip_existing")
                    continue
                self.log_message.emit(f"Скачивание: {relative}")
                self._download_file(dbx, path, remote)
                self._count("add")
                self.progress_changed.emit(index + 1, len(cloud_files), f"Скачивание {index + 1} из {len(cloud_files)}")
            except Exception as error:
                success = False
                self._count("errors")
                self.log_message.emit(f"Ошибка скачивания '{remote.name}': {error}")
        if skipped:
            self.log_message.emit(f"Уже существуют на ПК, оставлены без изменений: {skipped}.")
        return success

    @staticmethod
    def _download_file(dbx, path, remote):
        if os.path.lexists(path):
            raise FileExistsError("Файл уже существует на ПК; замена запрещена.")
        if not remote.rev or not remote.content_hash:
            raise ValueError("Dropbox не вернул версию или контрольную сумму файла.")
        parent = os.path.dirname(path)
        os.makedirs(parent, exist_ok=True)
        descriptor, temporary = tempfile.mkstemp(prefix=".droplink-", suffix=".part", dir=parent)
        os.close(descriptor)
        try:
            dbx.files_download_to_file(temporary, remote.path_lower, rev=remote.rev)
            if content_hash(temporary) != remote.content_hash:
                raise OSError("Контрольная сумма скачанного файла не совпадает.")
            modified = remote.server_modified.replace(tzinfo=timezone.utc).timestamp()
            os.utime(temporary, (modified, modified))
            # On Windows rename is atomic and fails if the destination exists.
            # Elsewhere link provides the same no-replace guarantee.
            if os.name == "nt":
                os.rename(temporary, path)
            else:
                os.link(temporary, path)
        finally:
            if os.path.exists(temporary):
                os.unlink(temporary)
