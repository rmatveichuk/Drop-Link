from droplink.navigation import local_roots, matching_local_projects, project_year
from droplink.config import normalize_config, ConfigError
from tests.support import OfflineTemporaryTest


class NavigationTests(OfflineTemporaryTest):
    def test_old_year_folder_is_reused_and_prefix_collision_excluded(self):
        old, new = self.directory / '2025', self.directory / '2026'
        old.mkdir()
        new.mkdir()
        match = old / '12345 - Existing'
        match.mkdir()
        (new / '123456 - Other').mkdir()
        self.assertEqual(matching_local_projects([str(old), str(new)], '12345', '12345 - New'), [str(match)])
        self.assertEqual(project_year({'local_root_path': str(match)}), '2025')

    def test_ambiguous_matches_are_all_returned_and_unavailable_root_blocks(self):
        roots = [self.directory / year for year in ('2025', '2026')]
        for root in roots:
            (root / '12345 - Test').mkdir(parents=True)
        self.assertEqual(len(matching_local_projects([str(r) for r in roots], '12345', '')), 2)
        with self.assertRaises(ValueError):
            matching_local_projects([str(roots[0]), str(self.directory / 'missing')], '12345', '')

    def test_legacy_config_migration_preserves_paths_and_validates_flags(self):
        data = {'settings': {'base_local_dir': 'E:\\Work\\2026'}, 'projects': {'A': {
            'local_root_path': 'E:\\Work\\2025\\A', 'dropbox_root_path': '/Team/A', 'folders': {}}}}
        migrated = normalize_config(data)
        self.assertTrue(migrated['projects']['A']['active'])
        self.assertEqual(migrated['projects']['A']['local_root_path'], data['projects']['A']['local_root_path'])
        self.assertEqual(local_roots(migrated['settings'], migrated['projects']), ['E:\\Work\\2026', 'E:\\Work\\2025'])
        data['projects']['A']['active'] = 'false'
        with self.assertRaises(ConfigError):
            normalize_config(data)
