import json
import os
import queue
import subprocess
import sys
import threading
import time
from unittest.mock import patch
from PyQt6.QtWidgets import QApplication
from droplink.mcp_protocol import Protocol
from droplink.mcp_host import scope
from tests.support import OfflineTemporaryTest
from tests import test_ui as ui_tests


class McpTests(OfflineTemporaryTest):
    make_window = ui_tests.UiTests.make_window
    select = ui_tests.UiTests.select

    @classmethod
    def setUpClass(cls):
        cls.environment = patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'})
        cls.environment.start()
        cls.application = QApplication.instance() or QApplication([])

    @classmethod
    def tearDownClass(cls):
        cls.environment.stop()

    def wait_job(self, host, ident):
        deadline = time.monotonic() + 3
        while time.monotonic() < deadline:
            self.application.processEvents()
            if host.jobs[ident]['status'] != 'running':
                return host.jobs[ident]
            time.sleep(.005)
        self.fail('Plan timeout')

    def test_writes_denied_by_default_and_grant_bound_to_exact_paths(self):
        w = self.make_window()
        host = w.mcp_host
        with self.assertRaises(PermissionError):
            host.call('set_project_settings', {'project': '10001 - A', 'active': False})
        host.grant('10001 - A')
        self.assertTrue(host.can_write('10001 - A'))
        with self.assertRaises(PermissionError):
            host.call('set_project_settings', {'project': '10002 - B', 'active': False})
        w.config['projects']['10001 - A']['dropbox_root_path'] = '/SomeoneElse'
        self.assertFalse(host.can_write('10001 - A'))
        with self.assertRaises(PermissionError):
            host.call('set_project_settings', {'project': '10001 - A', 'active': False})
        self.assertEqual(self.requests, [])

    def test_brief_grant_is_separate_and_conflicts_protect_manual_edits(self):
        w = self.make_window()
        host = w.mcp_host
        name = '10001 - A'
        self.select(w, name)
        first = host.call('get_brief', {'project': name})
        args = {'project': name, 'expected_revision': first['revision'], 'description': 'От агента'}
        host.grant(name)
        with self.assertRaises(PermissionError): host.call('update_brief', args)
        host.grants.clear()
        host.grant_brief(name)
        self.assertFalse(host.can_write(name))
        w.brief_editor.controls['description'].setPlainText('Ручная правка')
        with self.assertRaisesRegex(ValueError, 'conflict'): host.call('update_brief', args)
        args['expected_revision'] = host.call('get_brief', {'project': name})['revision']
        result = host.call('update_brief', args)
        self.assertEqual(result['fields']['description'], 'От агента')
        self.assertEqual(w.brief_editor.controls['description'].toPlainText(), 'От агента')
        history = host.call('get_brief_history', {'project': name})
        self.assertIn('(MCP)', history['entries'][0]['field'])
        self.assertEqual(history['entries'][0]['before'], 'Ручная правка')
        with self.assertRaises(ValueError): host.call('update_brief', args)
        other = host.call('get_brief', {'project': '10002 - B'})
        with self.assertRaises(PermissionError):
            host.call('update_brief', {**args, 'project': '10002 - B', 'expected_revision': other['revision']})
        self.assertEqual(self.requests, [])

    def test_brief_invalid_patch_and_failed_save_do_not_partially_apply(self):
        w = self.make_window()
        host = w.mcp_host
        name = '10001 - A'
        host.grant_brief(name)
        first = host.call('get_brief', {'project': name})
        base = {'project': name, 'expected_revision': first['revision'], 'description': 'test'}
        for patch_args in ({'deadline': '2026-02-30'}, {'views': '-2'}, {'path': 'C:/'}, {'hours': 'NaN'}):
            with self.assertRaises(ValueError): host.call('update_brief', {**base, **patch_args})
        self.assertEqual(host.call('get_brief', {'project': name})['revision'], first['revision'])
        with patch('droplink.brief.os.replace', side_effect=PermissionError):
            with self.assertRaises(PermissionError): host.call('update_brief', base)
        self.assertEqual(host.call('get_brief', {'project': name})['revision'], first['revision'])
        w.config['projects'][name]['dropbox_root_path'] = '/Other'
        self.assertFalse(host.can_write_brief(name))

    def test_schema_forbids_arbitrary_paths_code_deletion_and_wrong_flags(self):
        w = self.make_window()
        for name, args in [('delete_project', {'project': '10001 - A'}),
                           ('set_project_settings', {'project': '10001 - A', 'local_root_path': 'C:/'}),
                           ('set_project_settings', {'project': '10001 - A', 'active': 'false'}),
                           ('set_project_settings', {'project': '10001 - A', 'folder': '../AI', 'enabled': True})]:
            with self.subTest(name=name, args=args), self.assertRaises(ValueError):
                w.mcp_host.call(name, args)

    def test_plan_is_readonly_and_sync_is_single_project_idempotent(self):
        w = self.make_window()
        host = w.mcp_host
        self.patch('droplink.mcp_host.plan_project', return_value={'add': 1, 'skip_existing': 0})
        ident = host.call('plan_sync', {'project': '10001 - A'})['job_id']
        self.assertEqual(self.wait_job(host, ident)['status'], 'complete')
        self.assertEqual(self.requests, [])
        host.grant('10001 - A')
        args = {'project': '10001 - A', 'plan_id': ident, 'request_id': 'unique-request-1'}
        first = host.call('sync_project', args)
        second = host.call('sync_project', args)
        self.assertEqual(first['job_id'], second['job_id'])
        self.assertTrue(second['duplicate'])
        self.assertEqual(len(self.requests), 1)
        self.assertEqual(self.requests[0][1], ['10001 - A'])
        with self.assertRaises(ValueError):
            host.call('sync_project', dict(args, plan_id='different'))
        w.worker.sync_finished.emit(True, 'done')
        self.assertEqual(host.jobs[first['job_id']]['status'], 'complete')

    def test_settings_change_invalidates_plan_and_errors_redact_credentials(self):
        w = self.make_window()
        host = w.mcp_host
        self.patch('droplink.mcp_host.plan_project', return_value={'add': 0})
        ident = host.call('plan_sync', {'project': '10001 - A'})['job_id']
        self.wait_job(host, ident)
        host.grant('10001 - A')
        host.call('set_project_settings', {'project': '10001 - A', 'folder': 'Output', 'enabled': False})
        with self.assertRaises(ValueError):
            host.call('sync_project', {'project': '10001 - A', 'plan_id': ident, 'request_id': 'unique-request-2'})
        w.config['settings']['dropbox_app_secret'] = 'secret-test-only'
        for tool in ('get_state', 'list_projects'):
            self.assertNotIn('secret-test-only', json.dumps(host.call(tool, {})))

    def test_stdio_handshake_and_pipe_roundtrip(self):
        w = self.make_window()
        process = subprocess.Popen([sys.executable, '-B', 'mcp_server.py', str(self.directory / 'config.json')],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   text=True, encoding='utf-8', creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        responses = queue.Queue()
        reader = threading.Thread(target=lambda: [responses.put(line) for line in process.stdout], daemon=True)
        reader.start()
        def call(ident, method, params=None):
            process.stdin.write(json.dumps({'jsonrpc': '2.0', 'id': ident, 'method': method, 'params': params or {}}) + '\n')
            process.stdin.flush()
            deadline = time.monotonic() + 6
            while time.monotonic() < deadline:
                self.application.processEvents()
                try:
                    return json.loads(responses.get(timeout=.01))
                except queue.Empty:
                    pass
            self.fail('MCP response timeout')
        try:
            self.assertEqual(call(1, 'initialize')['result']['serverInfo']['name'], 'droplink')
            self.assertEqual(len(call(2, 'tools/list')['result']['tools']), 11)
            response = call(3, 'tools/call', {'name': 'list_projects'})
            projects = json.loads(response['result']['content'][0]['text'])
            self.assertEqual(len(projects), 3)
            self.assertTrue(all(not p['mcp_write_allowed'] for p in projects))
            result = call(4, 'tools/call', {'name': 'set_project_settings', 'arguments': {'project': '10001 - A', 'active': False}})
            self.assertTrue(result['result']['isError'])
        finally:
            process.stdin.close()
            process.wait(timeout=5)
            process.stdout.close()
            process.stderr.close()

    def test_protocol_initialization_and_invalid_requests(self):
        protocol = Protocol(lambda *_: {})
        self.assertEqual(protocol.handle({'jsonrpc': '2.0', 'id': 1, 'method': 'tools/list'})['error']['code'], -32002)
        self.assertIsNone(protocol.handle({'jsonrpc': '2.0', 'method': 'notifications/initialized'}))
        self.assertEqual(protocol.handle([])['error']['code'], -32600)
        with self.assertRaises(ValueError):
            scope({'local_root_path': str(self.directory), 'dropbox_root_path': '/'})
