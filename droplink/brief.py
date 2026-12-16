"""Local brief drafts, deliberately independent of project synchronization."""
import hashlib
import json
import os
import tempfile
from copy import deepcopy
from datetime import datetime
from pathlib import Path

TEXT_FIELDS = ('purpose', 'views', 'dayViews', 'eveningViews', 'otherViews',
               'deadline', 'hours', 'description', 'links', 'questions', 'discrepancy')
BOOL_FIELDS = ('dwg', 'pdf', 'revit', 'fbx', 'materialsInfo', 'refs', 'screenshots')
VIEW_STATES = ('Не указаны', 'Подбираем сами', 'На утверждении', 'Утверждены')
ACTUALITY = ('Не уточнена', 'Полное соответствие', 'Частичное соответствие')


def empty_brief():
    return {**dict.fromkeys(TEXT_FIELDS, ''), **dict.fromkeys(BOOL_FIELDS, False),
            'viewStatus': VIEW_STATES[0], 'actuality': ACTUALITY[0],
            'updated': '', 'history': [], 'schema': 1}


def project_key(name, project):
    # Path, not the visible title, keeps renaming a project from changing its draft.
    identity = str(project.get('local_root_path') or project.get('local_path') or name)
    identity = os.path.normcase(os.path.normpath(identity))
    return hashlib.sha256(identity.encode('utf-8')).hexdigest()


class BriefStore:
    def __init__(self, directory):
        self.directory = Path(directory)
        self.cache = {}
        self.dirty = set()

    def path(self, key):
        if len(key) != 64 or any(c not in '0123456789abcdef' for c in key):
            raise ValueError('Некорректный идентификатор ТЗ')
        return self.directory / (key + '.json')

    def load(self, key):
        if key in self.cache:
            return self.cache[key]
        path = self.path(key)
        data = empty_brief()
        if path.exists():
            saved = json.loads(path.read_text(encoding='utf-8'))
            if not isinstance(saved, dict) or saved.get('schema') != 1:
                raise ValueError('Неизвестный формат ТЗ; файл не изменён')
            for field in TEXT_FIELDS:
                if not isinstance(saved.get(field, ''), str):
                    raise ValueError('Некорректное поле ТЗ; файл не изменён')
            for field in ('views', 'dayViews', 'eveningViews', 'otherViews'):
                value = saved.get(field, '')
                if value and (not value.isascii() or not value.isdigit() or int(value) > 10000):
                    raise ValueError('Некорректное количество ракурсов; файл не изменён')
            if not isinstance(saved.get('updated', ''), str):
                raise ValueError('Некорректная дата изменения ТЗ; файл не изменён')
            if any(type(saved.get(k, False)) is not bool for k in BOOL_FIELDS):
                raise ValueError('Некорректные отметки ТЗ; файл не изменён')
            if (saved.get('viewStatus') not in VIEW_STATES or saved.get('actuality') not in ACTUALITY
                    or not isinstance(saved.get('history'), list)
                    or any(not isinstance(h, dict) or not all(isinstance(h.get(k), str)
                           for k in ('at', 'field', 'before', 'after')) for h in saved['history'])):
                raise ValueError('Некорректная история или состояние ТЗ; файл не изменён')
            data.update(saved)
        self.cache[key] = data
        return data

    def change(self, key, field, value, label):
        data = self.load(key)
        if data[field] == value:
            return
        before = str(data[field])
        data[field] = value
        now = datetime.now().astimezone().isoformat(timespec='seconds')
        history = data['history']
        # Continuous typing is a single revision, rather than one revision per letter.
        merge = False
        if history and history[0]['field'] == label:
            try:
                merge = (datetime.fromisoformat(now)-datetime.fromisoformat(history[0]['at'])).total_seconds() < 30
            except ValueError:
                pass
        if merge:
            history[0].update(at=now, after=str(value))
        else:
            history.insert(0, dict(at=now, field=label, before=before, after=str(value)))
        data['updated'] = now
        self.dirty.add(key)

    def flush(self):
        if not self.dirty:
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        for key in list(self.dirty):
            target = self.path(key)
            fd, temporary = tempfile.mkstemp(prefix='.brief-', suffix='.tmp', dir=self.directory)
            try:
                with os.fdopen(fd, 'w', encoding='utf-8') as handle:
                    json.dump(deepcopy(self.cache[key]), handle, ensure_ascii=False, indent=2)
                    handle.flush()
                    os.fsync(handle.fileno())
                os.replace(temporary, target)
                self.dirty.remove(key)
            finally:
                if os.path.exists(temporary):
                    os.unlink(temporary)
