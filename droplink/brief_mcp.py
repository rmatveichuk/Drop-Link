"""Bounded, version-checked local brief operations. No filesystem path arguments."""
import hashlib
import json
from copy import deepcopy
from datetime import date
from .brief import TEXT_FIELDS, BOOL_FIELDS, VIEW_STATES, ACTUALITY, project_key


def revision(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode('utf-8')).hexdigest()


def brief_snapshot(editor, name, project):
    data = editor.store.load(project_key(name, project))
    return {'project': name, 'revision': revision(data), 'storage': 'local_only',
            'fields': {k: deepcopy(data[k]) for k in (*TEXT_FIELDS, *BOOL_FIELDS, 'viewStatus', 'actuality')},
            'updated': data['updated'], 'history_count': len(data['history'])}


def validate_fields(fields):
    if not fields:
        raise ValueError('Specify at least one brief field')
    for key, value in fields.items():
        if key in BOOL_FIELDS:
            if type(value) is not bool: raise ValueError('Expected boolean: ' + key)
        elif key in (*TEXT_FIELDS, 'viewStatus', 'actuality'):
            if not isinstance(value, str) or len(value) > 20000: raise ValueError('Invalid text: ' + key)
        else:
            raise ValueError('Unknown brief field')
        if key in ('views', 'dayViews', 'eveningViews', 'otherViews') and value:
            if not value.isascii() or not value.isdigit() or int(value) > 10000:
                raise ValueError('Invalid view count')
        if key == 'deadline' and value:
            try:
                parsed = date.fromisoformat(value)
                if parsed.isoformat() != value or parsed.year <= 1900 or parsed.year > 9999:
                    raise ValueError()
            except ValueError:
                raise ValueError('Deadline must be YYYY-MM-DD or empty') from None
        if key == 'hours' and value:
            try:
                number = float(value.replace(',', '.'))
                if not 0 <= number <= 100000: raise ValueError()
            except ValueError:
                raise ValueError('Invalid hours') from None
        if key == 'viewStatus' and value not in VIEW_STATES: raise ValueError('Invalid view status')
        if key == 'actuality' and value not in ACTUALITY: raise ValueError('Invalid actuality')


def update_brief(editor, name, project, expected_revision, fields):
    validate_fields(fields)
    key = project_key(name, project)
    current = editor.store.load(key)
    if revision(current) != expected_revision:
        raise ValueError('Brief revision conflict. Read get_brief again and review changes; do not overwrite blindly.')
    original = deepcopy(current)
    was_dirty = key in editor.store.dirty
    try:
        for field, value in fields.items():
            editor.store.change(key, field, value, editor.labels[field] + ' (MCP)')
        editor.store.flush()
    except Exception:
        editor.store.cache[key] = original
        if was_dirty: editor.store.dirty.add(key)
        else: editor.store.dirty.discard(key)
        raise
    if editor.key == key:
        editor.key = None
        editor.select_project(name, project)
    return brief_snapshot(editor, name, project)
