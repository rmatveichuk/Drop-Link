import unittest
from unittest.mock import patch
from urllib.parse import urlparse, parse_qs
from droplink.time_report import aggregate, map_project, month_bounds, load_report


class TimeReportTests(unittest.TestCase):
    def entry(self, ident='one', **changes):
        return dict({'id': ident, 'start': '1000', 'end': '5000', 'duration': '4000',
                     'user': {'id': 7}, 'task': {'name': 'Lobby'},
                     'task_location': {'list_name': '20001 - Courtyard'}}, **changes)

    def test_own_entries_only_dedup_and_unmapped_time_kept(self):
        own = self.entry()
        entries = [own, own, self.entry('foreign', user={'id': 8}),
                   self.entry('unmapped', task=None, task_location=None)]
        report = aggregate(entries, {'20001 - Courtyard': {}}, 7, 0, 10000)
        self.assertEqual(report['total_ms'], 8000)
        self.assertEqual(report['unmapped_ms'], 4000)
        self.assertEqual(report['foreign_omitted'], 1)
        self.assertEqual(len(report['rows']), 2)

    def test_cross_month_clipping_and_duration_allocation(self):
        entry = self.entry(start='1000', end='5000', duration='2000')
        report = aggregate([entry], {}, 7, 3000, 6000)
        self.assertEqual(report['total_ms'], 1000)
        self.assertEqual(report['rows'][0]['start'], 3000)
        self.assertEqual(aggregate([entry], {}, 7, 5000, 9000)['total_ms'], 0)

    def test_running_invalid_and_conflicting_duplicate(self):
        report = aggregate([self.entry('running', duration='-1000'), self.entry('invalid', start='bad')], {}, 7, 0, 10000)
        self.assertEqual(report['total_ms'], 0)
        self.assertEqual(report['running_omitted'], 1)
        self.assertEqual(report['invalid_omitted'], 1)
        with self.assertRaises(ValueError):
            aggregate([self.entry(), self.entry(duration='2000')], {}, 7, 0, 10000)

    def test_inactive_projects_and_exact_project_number(self):
        projects = {'20001 - Old': {'active': False}, '200010 - Other': {}}
        self.assertEqual(map_project(self.entry(), projects), ('20001 - Old', True))
        projects['20001 - Another year'] = {}
        self.assertFalse(map_project(self.entry(), projects)[1])

    def test_december_boundaries(self):
        start, end = month_bounds(2026, 12)
        next_start, _ = month_bounds(2027, 1)
        self.assertEqual(end, next_start)
        self.assertGreater(end, start)

    def test_api_uses_get_and_authenticated_user_without_team_override(self):
        calls = []
        start, end = month_bounds(2026, 9)
        class FakeClient:
            team_id = 'team'
            def __init__(self, *_): pass
            def get_user(self): return {'user': {'id': 7, 'username': 'Test'}}
            def _request(self, method, endpoint):
                calls.append((method, endpoint))
                return {'data': []}
        with patch('droplink.time_report.ClickUpClient', FakeClient):
            report = load_report({'clickup_api_key': 'test', 'clickup_team_id': 'team'}, {}, 2026, 9)
        self.assertEqual(report['total_ms'], 0)
        self.assertEqual(calls[0][0], 'GET')
        query = parse_qs(urlparse(calls[0][1]).query)
        self.assertNotIn('assignee', query)
        self.assertEqual(query['start_date'], [str(start)])
        self.assertEqual(query['end_date'], [str(end - 1)])
