"""Read-only personal ClickUp time report; no estimates or time-entry mutations."""
from . import providers
import re
from datetime import datetime
from urllib.parse import urlencode
from .clickup import ClickUpClient


def month_bounds(year, month):
    """Windows local calendar boundaries, including the offset at each boundary."""
    start = datetime(year, month, 1)
    end = datetime(year + (month == 12), 1 if month == 12 else month + 1, 1)
    return int(start.timestamp() * 1000), int(end.timestamp() * 1000)


def map_project(entry, projects):
    task = entry.get('task') or {}
    location = entry.get('task_location') or {}
    list_name = location.get('list_name') or ''
    text = list_name + ' ' + str(task.get('name') or '')
    matches = []
    for name in projects:
        number = re.match(r'^(\d{4,6})(?!\d)', name)
        if number and re.search(r'(?<!\d)' + re.escape(number.group()) + r'(?!\d)', text):
            matches.append(name)
    if len(matches) == 1:
        return matches[0], True
    if len(matches) > 1:
        return 'Неоднозначная привязка', False
    return ('Не привязан · ' + list_name) if list_name else 'Без привязки к проекту', False


def aggregate(entries, projects, user_id, start_ms, end_ms):
    rows, seen, groups = [], {}, {}
    running = invalid = foreign = 0
    for entry in entries:
        ident = str(entry.get('id') or '')
        if ident and ident in seen:
            if seen[ident] != entry:
                raise ValueError('ClickUp вернул разные версии одной записи времени. Обновите отчёт.')
            continue
        if ident:
            seen[ident] = entry
        owner = (entry.get('user') or {}).get('id')
        if owner is not None and str(owner) != str(user_id):
            foreign += 1
            continue
        try:
            duration = int(entry['duration'])
            if duration < 0:
                running += 1
                continue
            start = int(entry['start'])
            end = int(entry.get('end') or (start + duration))
            if duration < 0 or end <= start:
                invalid += 1
                continue
        except (ValueError, TypeError, KeyError):
            invalid += 1
            continue
        overlap = max(0, min(end, end_ms) - max(start, start_ms))
        if not overlap:
            continue
        # Preserve recorded duration, allocating proportionally if the interval spans a month boundary.
        counted = round(duration * overlap / (end - start))
        name, mapped = map_project(entry, projects)
        row = {'id': ident, 'project': name, 'mapped': mapped,
               'task': (entry.get('task') or {}).get('name') or 'Без задачи',
               'start': max(start, start_ms), 'end': min(end, end_ms), 'duration_ms': counted}
        rows.append(row)
        group = groups.setdefault(name, {'project': name, 'mapped': mapped, 'duration_ms': 0, 'entries': 0})
        group['duration_ms'] += counted
        group['entries'] += 1
    return {'total_ms': sum(r['duration_ms'] for r in rows),
            'unmapped_ms': sum(r['duration_ms'] for r in rows if not r['mapped']),
            'groups': sorted(groups.values(), key=lambda g: (-g['duration_ms'], g['project'])),
            'rows': sorted(rows, key=lambda r: r['start'], reverse=True),
            'running_omitted': running, 'invalid_omitted': invalid, 'foreign_omitted': foreign}


def load_report(settings, projects, year, month):
    if not settings.get('clickup_api_key') or not settings.get('clickup_team_id'):
        raise ValueError('Заполните ключ и Workspace ID ClickUp в настройках.')
    client = (providers.clickup_factory or ClickUpClient)(settings['clickup_api_key'], settings['clickup_team_id'])
    user = client.get_user().get('user') or {}
    if not user.get('id'):
        raise ValueError('ClickUp не вернул ID вашего пользователя.')
    start, end = month_bounds(year, month)
    # No assignee override: the endpoint defaults to the authenticated user.
    params = urlencode({'start_date': start, 'end_date': end - 1, 'include_location_names': 'true'})
    response = client._request('GET', f'/team/{client.team_id}/time_entries?{params}')
    entries = response.get('data')
    if not isinstance(entries, list):
        raise ValueError('Неожиданный ответ ClickUp: список записей времени отсутствует.')
    report = aggregate(entries, projects, user['id'], start, end)
    report.update(year=year, month=month, user=str(user.get('username') or user['id']),
                  timezone='Часовой пояс Windows', start_ms=start, end_ms=end,
                  fetched=datetime.now().strftime('%d.%m.%Y %H:%M'))
    return report


def format_duration(ms):
    minutes = int(ms) // 60000
    return f'{minutes // 60} ч {minutes % 60:02d} мин'
