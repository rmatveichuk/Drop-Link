"""ClickUp API and background tasks."""
from . import providers

import json
import re
import urllib.request

from PyQt6.QtCore import QObject, pyqtSignal, pyqtSlot


def assigned_to(task, user_id):
    """Ignore display names, which are mutable and not unique."""
    if user_id is None or not str(user_id).strip():
        return False
    return any(isinstance(u, dict) and u.get("id") is not None
               and str(u["id"]) == str(user_id) for u in task.get("assignees") or [])


class ClickUpClient:
    def __init__(self, api_key: str, team_id: str):
        self.api_key = api_key.strip()
        self.team_id = str(team_id).strip()
        self.base_url = "https://api.clickup.com/api/v2"

    def _request(self, method: str, endpoint: str, data: dict = None):
        url = f"{self.base_url}{endpoint}"
        req = urllib.request.Request(url, method=method)
        req.add_header("Authorization", self.api_key)
        req.add_header("Content-Type", "application/json")
        payload = json.dumps(data).encode("utf-8") if data else None
        with urllib.request.urlopen(req, data=payload, timeout=10) as resp:
            return json.loads(resp.read().decode("utf-8"))

    def get_user(self):
        return self._request("GET", "/user")

    def get_teams(self):
        return self._request("GET", "/team")

    def get_tasks_for_project(self, project_name: str):
        number = re.search(r'(?<!\d)(\d{4,6})(?!\d)', project_name)
        if number:
            pattern = re.compile(r'(?<!\d)' + number.group(1) + r'(?!\d)')
        else:
            name = project_name.strip()
            if not name:
                return []
            pattern = re.compile(re.escape(name), re.IGNORECASE)
        tasks, seen = [], set()
        page = 0
        while True:
            url = f"/team/{self.team_id}/task?subtasks=true&page={page}"
            res = self._request("GET", url)
            rows = res.get("tasks")
            if not isinstance(rows, list):
                raise ValueError("В ответе ClickUp нет списка задач")
            new_items = 0
            for task in rows:
                if not isinstance(task, dict):
                    raise ValueError("Некорректная задача ClickUp")
                ident = task.get("id")
                if ident is not None and str(ident) in seen:
                    continue
                if ident is not None:
                    seen.add(str(ident))
                new_items += 1
                label = (task.get("list") or {}).get("name") or ""
                if pattern.search(label) or pattern.search(task.get("name") or ""):
                    tasks.append(task)
            if not rows or res.get("last_page") is True:
                break
            if res.get("last_page") is not False and len(rows) < 100:
                break
            if not new_items or not any(t.get("id") is not None for t in rows):
                raise ValueError("ClickUp повторил страницу задач. Обновите список.")
            page += 1
        return tasks

    def get_current_time_entry(self):
        res = self._request("GET", f"/team/{self.team_id}/time_entries/current")
        return res.get("data")

    def start_timer(self, task_id: str):
        return self._request("POST", f"/team/{self.team_id}/time_entries/start", {"tid": task_id})

    def stop_timer(self):
        return self._request("POST", f"/team/{self.team_id}/time_entries/stop")

class ClickUpTaskWorker(QObject):
    tasks_loaded = pyqtSignal(str, list, dict, object)  # project, tasks, timer, user ID
    action_finished = pyqtSignal(bool, str, dict) # success, action_type, data
    error_occurred = pyqtSignal(str, str)

    @pyqtSlot(dict, str)
    def fetch_tasks(self, settings, project_name):
        try:
            api_key = settings.get("clickup_api_key", "").strip()
            team_id = settings.get("clickup_team_id", "").strip()
            if not api_key or not team_id:
                return
            client = (providers.clickup_factory or ClickUpClient)(api_key, team_id)
            viewer = (client.get_user().get("user") or {}).get("id")
            if viewer is None or not str(viewer).strip():
                raise ValueError("ClickUp не вернул ID текущего пользователя")
            tasks = client.get_tasks_for_project(project_name)
            timer = client.get_current_time_entry() or {}
            self.tasks_loaded.emit(project_name, tasks, timer, viewer)
        except Exception as e:
            self.error_occurred.emit(project_name, str(e))

    @pyqtSlot(dict, str)
    def start_timer(self, settings, task_id):
        try:
            api_key = settings.get("clickup_api_key", "").strip()
            team_id = settings.get("clickup_team_id", "").strip()
            client = (providers.clickup_factory or ClickUpClient)(api_key, team_id)
            res = client.start_timer(task_id)
            self.action_finished.emit(True, "start", res)
        except Exception as e:
            self.action_finished.emit(False, "start", {"error": str(e)})

    @pyqtSlot(dict)
    def stop_timer(self, settings):
        try:
            api_key = settings.get("clickup_api_key", "").strip()
            team_id = settings.get("clickup_team_id", "").strip()
            client = (providers.clickup_factory or ClickUpClient)(api_key, team_id)
            res = client.stop_timer()
            self.action_finished.emit(True, "stop", res)
        except Exception as e:
            self.action_finished.emit(False, "stop", {"error": str(e)})
