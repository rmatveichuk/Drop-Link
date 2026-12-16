"""Current-user local RPC host. All mutations require a GUI-granted exact scope."""
from . import providers
import json
import os
import time
import uuid
import hashlib
from copy import deepcopy
from PyQt6.QtCore import QObject, QThread, pyqtSignal, QTimer
from PyQt6.QtNetwork import QLocalServer
import dropbox
from .config import ConfigManager, STANDARD_FOLDERS
from .mcp_bridge import server_name
from .mcp_protocol import MAX_MESSAGE, validate_call
from .navigation import project_year
from .project_paths import is_ignored_file
from .sync import SyncWorker, checked_local_path
from .ui_support import get_latest_output_image_and_files


def scope(project):
    local = project.get('local_root_path', '')
    cloud = project.get('dropbox_root_path', '')
    if not os.path.isabs(local) or not cloud.startswith('/') or cloud == '/':
        raise ValueError('Invalid project roots')
    if any(p in ('', '.', '..') for p in cloud[1:].split('/')) or '\\' in cloud:
        raise ValueError('Invalid cloud root')
    resolved = os.path.normcase(os.path.realpath(local))
    for folder in STANDARD_FOLDERS:
        checked_local_path(local, folder)
    return resolved, cloud.casefold().rstrip('/')


def fingerprint(project):
    payload = {key: project.get(key) for key in ('local_root_path', 'dropbox_root_path', 'active')}
    payload['folders'] = {f: {k: project.get('folders', {}).get(f, {}).get(k) for k in ('enabled', 'direction')}
                          for f in STANDARD_FOLDERS}
    return hashlib.sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()


def redact(text, settings):
    for key, value in settings.items():
        if any(part in key for part in ('key', 'secret', 'token')) and isinstance(value, str) and value:
            text = text.replace(value, '[REDACTED]')
    return text[:3000]


def project_view(name, project):
    return {'project': name, 'local_root_path': project['local_root_path'],
            'dropbox_root_path': project['dropbox_root_path'], 'active': project.get('active', True),
            'year': project_year(project),
            'folders': {f: {'enabled': project.get('folders', {}).get(f, {}).get('enabled', False),
                            'direction': project.get('folders', {}).get(f, {}).get('direction', 'upload')}
                        for f in STANDARD_FOLDERS}}


def plan_project(settings, project, *, summary_only=False):
    scope(project)
    result = {'folders': [], 'add': 0, 'skip_existing': 0,
              'note': 'Read-only inventory. Files may change; execution rechecks conflicts and never overwrites.'}
    dbx = None
    try:
        for folder in STANDARD_FOLDERS:
            state = project.get('folders', {}).get(folder, {})
            row = {'folder': folder, 'enabled': state.get('enabled', False), 'direction': state.get('direction', 'upload'), 'files': []}
            row.update(add=0, skip_existing=0)
            result['folders'].append(row)
            if not row['enabled']:
                row['reason'] = 'disabled; not scanned'
                continue
            if dbx is None:
                dbx = (providers.dropbox_factory or dropbox.Dropbox)(oauth2_refresh_token=settings['dropbox_refresh_token'],
                                      app_key=settings['dropbox_app_key'], app_secret=settings['dropbox_app_secret'], timeout=20)
            cloud = project['dropbox_root_path'].rstrip('/') + '/' + folder
            local = checked_local_path(project['local_root_path'], folder)
            remote = SyncWorker._list_files(dbx, cloud)
            candidates = []
            if row['direction'] == 'upload':
                if not os.path.isdir(local):
                    raise FileNotFoundError('Local folder missing: ' + local)
                def fail(error):
                    raise error
                for root, _, files in os.walk(local, onerror=fail):
                    for name in files:
                        if is_ignored_file(name):
                            continue
                        relative = os.path.relpath(os.path.join(root, name), local).replace('\\', '/')
                        checked_local_path(local, relative)
                        candidates.append((relative, (cloud + '/' + relative).lower() in remote))
            else:
                for meta in remote.values():
                    relative = (meta.path_display or meta.path_lower)[len(cloud):].lstrip('/')
                    candidates.append((relative, os.path.lexists(checked_local_path(local, relative))))
            if not summary_only and len(candidates) > 5000:
                raise ValueError('Plan exceeds 5000 files per folder; use the application directly.')
            for relative, exists in candidates:
                action = 'skip_existing' if exists else 'add'
                result[action] += 1
                row[action] += 1
                if not summary_only:
                    row['files'].append({'relative_path': relative, 'action': action})
        return result
    finally:
        if dbx:
            dbx.close()


class PlanThread(QThread):
    result = pyqtSignal(str, bool, object)
    def __init__(self, job_id, settings, project, parent, *, summary_only=False):
        super().__init__(parent)
        self.summary_only = summary_only
        self.job_id, self.settings, self.project = job_id, deepcopy(settings), deepcopy(project)

    def run(self):
        try:
            self.result.emit(self.job_id, True, plan_project(self.settings, self.project, summary_only=self.summary_only))
        except Exception as exc:
            self.result.emit(self.job_id, False, redact(str(exc), self.settings))


class McpHost(QObject):
    def __init__(self, window, config_path):
        super().__init__(window)
        self.window = window
        self.grants, self.jobs, self.requests = {}, {}, {}
        self.brief_grants = {}
        self.running_job = None
        self.plan_thread = None
        self.server = QLocalServer(self)
        self.server.setSocketOptions(QLocalServer.SocketOption.UserAccessOption)
        self.name = server_name(config_path)
        # Never unlink somebody else's live server.
        if not self.server.listen(self.name):
            raise RuntimeError('MCP pipe already in use or unavailable')
        self.server.newConnection.connect(self.accept)
        window.worker.sync_finished.connect(self.sync_finished)
        window.worker.log_message.connect(self.record_log)

    def record_log(self, message):
        if self.running_job:
            logs = self.jobs[self.running_job].setdefault('log', [])
            logs.append(redact(message, self.window.config['settings']))
            del logs[:-100]

    def grant(self, project):
        self.grants[project] = scope(self.project(project))

    def can_write(self, name):
        return name in self.grants and self.grants[name] == scope(self.project(name))

    def grant_brief(self, name):
        self.brief_grants[name] = scope(self.project(name))

    def can_write_brief(self, name):
        return name in self.brief_grants and self.brief_grants[name] == scope(self.project(name))

    def project(self, name):
        project = self.window.config['projects'].get(name)
        if project is None:
            raise ValueError('Unknown linked project')
        return project

    def busy(self):
        return self.window._sync_pending or self.window.worker.is_running or bool(self.running_job)

    def accept(self):
        while self.server.hasPendingConnections():
            sock = self.server.nextPendingConnection()
            sock.setReadBufferSize(MAX_MESSAGE + 1)
            timer = QTimer(sock)
            timer.setSingleShot(True)
            timer.timeout.connect(sock.abort)
            timer.start(10000)
            sock.readyRead.connect(lambda s=sock: self.read(s))
            sock.disconnected.connect(sock.deleteLater)

    def read(self, sock):
        if sock.bytesAvailable() > MAX_MESSAGE:
            sock.abort()
            return
        if not sock.canReadLine():
            return
        try:
            request = json.loads(bytes(sock.readLine()))
            value = self.call(request['tool'], request.get('arguments', {}))
            response = {'result': value}
        except Exception as exc:
            response = {'error': redact(str(exc), self.window.config['settings'])}
        sock.write((json.dumps(response, ensure_ascii=False) + '\n').encode('utf-8'))
        sock.flush()
        sock.disconnectFromServer()

    def new_job(self, kind, name):
        # Bounded memory; do not evict an in-flight job.
        if len(self.jobs) >= 100:
            finished = next((k for k, v in self.jobs.items() if v['status'] != 'running'), None)
            if finished:
                del self.jobs[finished]
        ident = uuid.uuid4().hex
        self.jobs[ident] = {'job_id': ident, 'kind': kind, 'project': name, 'status': 'running', 'created': time.time()}
        return ident

    def call(self, name, args):
        validate_call(name, args)
        w = self.window
        if name == 'list_projects':
            return [dict(project_view(n, p), mcp_write_allowed=self.can_write(n), brief_write_allowed=self.can_write_brief(n)) for n, p in w.config['projects'].items()]
        if name == 'get_state':
            return {'selected_project': w.current_sidebar_project, 'busy': self.busy(),
                    'status': redact(w.status_indicator.text(), w.config['settings']),
                    'write_projects': [n for n in self.grants if n in w.config['projects'] and self.can_write(n)],
                    'policy': 'read-only unless granted; add-only sync; no deletion tools'}
        if name == 'get_job':
            if args['job_id'] not in self.jobs:
                raise ValueError('Job not found; do not retry writes automatically')
            return deepcopy(self.jobs[args['job_id']])
        project_name = args['project']
        project = self.project(project_name)
        scope(project)
        if name in ('get_brief', 'get_brief_history', 'update_brief'):
            from .brief_mcp import brief_snapshot, update_brief, revision
            from .brief import project_key
            editor = w.brief_editor
            if name == 'get_brief':
                return dict(brief_snapshot(editor, project_name, project), brief_write_allowed=self.can_write_brief(project_name))
            if name == 'get_brief_history':
                data = editor.store.load(project_key(project_name, project))
                offset = args.get('offset', 0)
                return {'project': project_name, 'revision': revision(data), 'total': len(data['history']),
                        'offset': offset, 'entries': deepcopy(data['history'][offset:offset+10])}
            if not self.can_write_brief(project_name):
                raise PermissionError('Brief write forbidden. Grant local brief editing for this exact project in the GUI.')
            return update_brief(editor, project_name, project, args['expected_revision'],
                                {k: v for k, v in args.items() if k not in ('project', 'expected_revision')})
        if name == 'get_project':
            return dict(project_view(project_name, project), mcp_write_allowed=self.can_write(project_name))
        if name == 'get_preview':
            path = checked_local_path(project['local_root_path'], 'Output')
            image, recent = get_latest_output_image_and_files(path)
            if image:
                checked_local_path(path, os.path.relpath(image, path))
            return {'image_path': image, 'recent_files': [{'path': p, 'mtime': t, 'size': s} for p, t, s in recent]}
        if name in ('sync_project', 'set_project_settings') and not self.can_write(project_name):
            raise PermissionError('MCP write forbidden. Grant this exact project in the application first.')
        if name == 'sync_project' and args['request_id'] in self.requests:
            previous_args, job_id = self.requests[args['request_id']]
            if args != previous_args:
                raise ValueError('request_id already used for a different request')
            return {'job_id': job_id, 'duplicate': True}
        if self.busy():
            raise RuntimeError('Application queue busy. No operation was started.')
        if name == 'set_project_settings':
            if 'folder' not in args and any(k in args for k in ('enabled', 'direction')):
                raise ValueError('folder required for enabled/direction')
            if not any(k in args for k in ('active', 'enabled', 'direction')):
                raise ValueError('No changes specified')
            if args.get('active') is False and w.active_timer_task_id:
                raise ValueError('Stop ClickUp timer first')
            candidate = deepcopy(w.config)
            target = candidate['projects'][project_name]
            if 'active' in args:
                target['active'] = args['active']
            if 'folder' in args:
                target_state = target.setdefault('folders', {}).setdefault(args['folder'], {'enabled': False, 'direction': 'upload'})
                for key in ('enabled', 'direction'):
                    if key in args:
                        target_state[key] = args[key]
            if not ConfigManager.save_user_config(candidate):
                raise RuntimeError('Unable to save project settings')
            w.config = candidate
            w.filter_projects()
            if w.current_sidebar_project == project_name:
                w.load_project_into_sidebar(project_name)
            return project_view(project_name, target)
        if name == 'plan_sync':
            ident = self.new_job('plan', project_name)
            self.jobs[ident]['fingerprint'] = fingerprint(project)
            self.running_job = ident
            w._sync_pending = True
            self.plan_thread = PlanThread(ident, w.config['settings'], project, self)
            self.plan_thread.result.connect(self.plan_finished)
            self.plan_thread.finished.connect(self.plan_thread.deleteLater)
            self.plan_thread.start()
            return {'job_id': ident}
        if name == 'sync_project':
            plan = self.jobs.get(args['plan_id'], {})
            if (plan.get('kind') != 'plan' or plan.get('status') != 'complete'
                    or plan.get('project') != project_name or plan.get('fingerprint') != fingerprint(project)
                    or time.time() - plan.get('created', 0) > 300):
                raise ValueError('Completed current plan required (valid for 5 minutes)')
            if len(self.requests) >= 1000:
                raise RuntimeError('Request history full; restart app before further writes')
            ident = self.new_job('sync', project_name)
            self.requests[args['request_id']] = (deepcopy(args), ident)
            self.running_job = ident
            w.manual_sync_project(project_name)
            return {'job_id': ident, 'duplicate': False}
        raise ValueError('Unsupported tool')

    def plan_finished(self, ident, success, result):
        self.jobs[ident].update(status='complete' if success else 'failed', result=result)
        self.running_job = None
        self.window._sync_pending = False

    def sync_finished(self, success, message):
        if self.running_job and self.jobs[self.running_job]['kind'] == 'sync':
            self.jobs[self.running_job].update(status='complete' if success else 'failed',
                result={'success': success, 'message': redact(message, self.window.config['settings'])})
            self.running_job = None

    def close(self):
        self.server.close()
        if self.plan_thread is not None:
            try:
                self.plan_thread.wait()
            except RuntimeError:
                pass
