"""Boundary fixture only. No live test runner or account configuration."""
import json
from pathlib import Path
import dropbox


class BoundClient:
    """Test-only SDK fence, also applied to the app's real sync worker."""
    def __init__(self, sdk, manifest, audit):
        self.sdk, self.manifest, self.audit = sdk, manifest, audit
        self.cursors, self.sessions = set(), set()

    def remote(self, path):
        base = self.manifest['cloud_root'].casefold()
        if not isinstance(path, str) or (path.casefold() != base and not path.casefold().startswith(base + '/')):
            raise PermissionError('Test boundary rejected remote path')
        if any(part in ('', '.', '..') for part in path[1:].split('/')):
            raise PermissionError('Invalid remote path')

    def local(self, path):
        base = Path(self.manifest['local_root']).resolve()
        target = Path(path).resolve()
        if target == base or not target.is_relative_to(base):
            raise PermissionError('Test boundary rejected local path')

    def record(self, operation, path):
        with self.audit.open('a', encoding='utf-8') as stream:
            stream.write(json.dumps({'operation': operation, 'path': path}) + '\n')

    def __getattr__(self, name):
        if name in ('close', 'users_get_current_account'):
            return getattr(self.sdk, name)
        allowed = {'files_get_metadata', 'files_create_folder_v2', 'files_list_folder',
                   'files_list_folder_continue', 'files_upload', 'files_upload_session_start',
                   'files_upload_session_append_v2', 'files_upload_session_finish', 'files_download_to_file'}
        if name not in allowed:
            raise PermissionError('SDK method not allowed in test: ' + name)
        def invoke(*args, **kwargs):
            path = None
            if name == 'files_list_folder_continue':
                if args[0] not in self.cursors:
                    raise PermissionError('Unknown listing cursor')
            elif name == 'files_download_to_file':
                self.local(args[0])
                path = args[1]
            elif name == 'files_upload':
                path = args[1]
                if kwargs.get('mode') != dropbox.files.WriteMode.add or kwargs.get('autorename') is not False or kwargs.get('strict_conflict') is not True:
                    raise PermissionError('Upload must be add-only without autorename')
            elif name == 'files_upload_session_start':
                pass
            elif name in ('files_upload_session_append_v2', 'files_upload_session_finish'):
                if args[1].session_id not in self.sessions:
                    raise PermissionError('Unknown upload session')
                if name.endswith('finish'):
                    commit = args[2]
                    path = commit.path
                    if commit.mode != dropbox.files.WriteMode.add or commit.autorename or not commit.strict_conflict:
                        raise PermissionError('Commit must be add-only')
            else:
                path = args[0]
            if path:
                self.remote(path)
            if name == 'files_create_folder_v2' and kwargs.get('autorename') is not False:
                raise PermissionError('Folder autorename forbidden')
            result = getattr(self.sdk, name)(*args, **kwargs)
            if name.startswith('files_list_folder'):
                self.cursors.add(result.cursor)
                for entry in result.entries:
                    if entry.path_lower:
                        self.remote(entry.path_lower)
            if name == 'files_upload_session_start':
                self.sessions.add(result.session_id)
            if name in ('files_upload', 'files_create_folder_v2', 'files_upload_session_finish', 'files_download_to_file'):
                self.record(name, path)
            return result
        return invoke
