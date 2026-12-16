"""Configuration without embedded credentials; atomic, serialized writes."""

import json
import os
import tempfile
import threading
from copy import deepcopy

from .runtime import app_directory

CONFIG_FILE = app_directory() / "config.json"
STANDARD_FOLDERS = ("Output", "Project", "Source")
DEFAULT_SETTINGS = {
    "base_local_dir": "",
    "dropbox_shared_folder": "",
    "dropbox_app_key": "",
    "dropbox_app_secret": "",
    "dropbox_refresh_token": "",
    "sync_interval_minutes": 5,
    "clickup_api_key": "",
    "clickup_team_id": "",
    "clickup_enabled": True,
}


class ConfigError(ValueError):
    """The existing configuration cannot be safely used."""


def normalize_config(data):
    if not isinstance(data, dict):
        raise ConfigError("Корень config.json должен быть объектом JSON.")
    data = deepcopy(data)
    settings = data.setdefault("settings", {})
    projects = data.setdefault("projects", {})
    if not isinstance(settings, dict) or not isinstance(projects, dict):
        raise ConfigError("Поля settings и projects должны быть объектами JSON.")
    for key, value in DEFAULT_SETTINGS.items():
        settings.setdefault(key, value)
    interval = settings["sync_interval_minutes"]
    if type(interval) is not int or not 1 <= interval <= 35791:
        raise ConfigError("Интервал синхронизации должен быть от 1 до 35791 минут.")
    for key in DEFAULT_SETTINGS:
        if key not in ("sync_interval_minutes", "clickup_enabled") and not isinstance(settings[key], str):
            raise ConfigError(f"Настройка '{key}' должна быть строкой.")
    if not isinstance(settings["clickup_enabled"], bool):
        raise ConfigError("Настройка clickup_enabled должна быть логическим значением.")
    roots = settings.setdefault("local_roots", [])
    if not isinstance(roots, list) or any(not isinstance(root, str) or not root for root in roots):
        raise ConfigError("local_roots должен содержать список путей.")
    if settings["base_local_dir"] and settings["base_local_dir"] not in roots:
        roots.insert(0, settings["base_local_dir"])

    # Preserve legacy project mappings; loading never writes or resets the file.
    migrated = {}
    for name, project in projects.items():
        if not isinstance(project, dict):
            raise ConfigError(f"Некорректные настройки проекта '{name}'.")
        if "local_path" not in project or "local_root_path" in project:
            if name in migrated:
                raise ConfigError(f"Повторный проект в старом конфиге: '{name}'.")
            migrated[name] = project
            continue
        try:
            local_path = project["local_path"]
            cloud_path = project["dropbox_path"]
            folder = os.path.basename(local_path)
            is_subfolder = folder in STANDARD_FOLDERS
            local_root = os.path.dirname(local_path) if is_subfolder else local_path
            cloud_root = cloud_path.rsplit("/", 1)[0] if is_subfolder else cloud_path
            folder = folder if is_subfolder else "Output"
            key = os.path.basename(local_root) or name
            target = migrated.setdefault(key, {
                "local_root_path": local_root,
                "dropbox_root_path": cloud_root,
                "folders": {f: {"enabled": False, "direction": "upload", "last_sync_timestamp": 0.0} for f in STANDARD_FOLDERS},
            })
            if target["local_root_path"] != local_root or target["dropbox_root_path"] != cloud_root:
                raise ConfigError(f"Неоднозначная привязка проекта '{key}'.")
            target["folders"][folder] = {
                "enabled": True,
                "direction": "download" if folder == "Source" else "upload",
                "last_sync_timestamp": project.get("last_sync_timestamp", 0.0),
            }
        except (KeyError, TypeError) as error:
            raise ConfigError(f"Некорректный старый формат проекта '{name}'.") from error
    data["projects"] = migrated
    for name, project in migrated.items():
        project.setdefault("active", True)
        if not isinstance(project["active"], bool):
            raise ConfigError(f"Некорректная активность проекта '{name}'.")
        if any(not isinstance(project.get(key), str) or not project[key]
               for key in ("local_root_path", "dropbox_root_path")):
            raise ConfigError(f"Не заданы пути проекта '{name}'.")
        folders = project.get("folders", {})
        if not isinstance(folders, dict):
            raise ConfigError(f"Некорректный список папок проекта '{name}'.")
        for folder, state in folders.items():
            if isinstance(state, dict) and not isinstance(state.get("enabled", False), bool):
                raise ConfigError(f"Некорректный флаг папки '{name}/{folder}'.")
            if not isinstance(state, dict) or state.get("direction", "upload") not in ("upload", "download"):
                raise ConfigError(f"Некорректная папка '{name}/{folder}'.")
    return data


class ConfigManager:
    _lock = threading.RLock()
    last_error = ""

    @staticmethod
    def load_config():
        with ConfigManager._lock:
            try:
                with open(CONFIG_FILE, "r", encoding="utf-8") as stream:
                    return normalize_config(json.load(stream))
            except FileNotFoundError:
                return normalize_config({})
            except (OSError, ValueError, TypeError) as error:
                raise ConfigError(
                    f"Не удалось прочитать config.json: {error}. "
                    "Файл оставлен без изменений."
                ) from error

    @staticmethod
    def save_config(data):
        temporary = None
        with ConfigManager._lock:
            try:
                data = normalize_config(data)
                directory = os.path.dirname(os.path.abspath(CONFIG_FILE))
                with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=directory,
                                                 prefix=".droplink-config-", suffix=".tmp", delete=False) as stream:
                    temporary = stream.name
                    json.dump(data, stream, indent=2, ensure_ascii=False, allow_nan=False)
                    stream.write("\n")
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, CONFIG_FILE)
                ConfigManager.last_error = ""
                return True
            except (OSError, ValueError, TypeError) as error:
                ConfigManager.last_error = str(error)
                return False
            finally:
                if temporary and os.path.exists(temporary):
                    try:
                        os.unlink(temporary)
                    except OSError:
                        pass

    @staticmethod
    def save_user_config(data):
        """Retain newer worker checkpoints when the GUI saves an older snapshot."""
        with ConfigManager._lock:
            try:
                current = ConfigManager.load_config()
                merged = deepcopy(data)
                for name, project in merged.get("projects", {}).items():
                    previous = current["projects"].get(name)
                    if not previous or any(previous.get(k) != project.get(k) for k in ("local_root_path", "dropbox_root_path")):
                        continue
                    for folder, state in project.get("folders", {}).items():
                        saved = previous.get("folders", {}).get(folder, {})
                        if saved.get("direction") != state.get("direction"):
                            state["last_sync_timestamp"] = 0.0
                            continue
                        for key in ("last_sync_timestamp",):
                            if key in saved:
                                state[key] = deepcopy(saved[key])
                if not ConfigManager.save_config(merged):
                    return False
                data.clear()
                data.update(merged)
                return True
            except ConfigError as error:
                ConfigManager.last_error = str(error)
                return False

    @staticmethod
    def update_sync_state(initial, result):
        """Merge checkpoints only; preserve settings changed in the UI during sync."""
        updates = []
        for name, project in result.get("projects", {}).items():
            before = initial["projects"].get(name, {})
            for folder, state in project.get("folders", {}).items():
                previous = before.get("folders", {}).get(folder, {})
                changes = {key: deepcopy(state[key]) for key in ("last_sync_timestamp",)
                           if key in state and state.get(key) != previous.get(key)}
                if changes:
                    updates.append((name, folder, before, previous, changes))
        if not updates:
            return True
        with ConfigManager._lock:
            try:
                current = ConfigManager.load_config()
            except ConfigError as error:
                ConfigManager.last_error = str(error)
                return False
            changed = False
            for name, folder, before, previous, changes in updates:
                project = current["projects"].get(name)
                if not project or any(project.get(k) != before.get(k) for k in ("local_root_path", "dropbox_root_path")):
                    continue
                state = project.get("folders", {}).get(folder)
                if state is None or any(state.get(k) != previous.get(k) for k in ("enabled", "direction")):
                    continue
                state.update(changes)
                changed = True
            return ConfigManager.save_config(current) if changed else True
