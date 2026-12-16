from unittest.mock import Mock
from tools.live_mcp_test import BoundClient
from tests.support import OfflineTemporaryTest


class LiveTestBoundaryTests(OfflineTemporaryTest):
    def test_sdk_fence_rejects_other_paths_and_destructive_methods_before_call(self):
        sdk = Mock()
        root = self.directory / 'project'
        root.mkdir()
        client = BoundClient(sdk, {'cloud_root': '/DropLink_TEST_unique', 'local_root': str(root)}, self.directory / 'audit.jsonl')
        for path in ('/', '/Employees/file.txt', '/DropLink_TEST_unique-other/file.txt', '/DropLink_TEST_unique/../other'):
            with self.subTest(path=path), self.assertRaises(PermissionError):
                client.files_get_metadata(path)
        for method in ('files_delete_v2', 'files_move_v2', 'files_copy_v2'):
            with self.assertRaises(PermissionError):
                getattr(client, method)
        with self.assertRaises(PermissionError):
            client.files_download_to_file(str(self.directory / 'outside.txt'), '/DropLink_TEST_unique/file.txt')
        self.assertEqual(sdk.mock_calls, [])
