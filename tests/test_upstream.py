import unittest
from tools.check_upstream import check


class UpstreamTest(unittest.TestCase):
    def test_annotated_and_lightweight(self):
        tags = 'object refs/tags/v1.9.0\ncommit refs/tags/v1.9.0^{}\n'
        self.assertIsNone(check(tags + 'other refs/tags/v2.0.0-rc1', '1.9.0', 'commit'))
        self.assertIsNone(check('commit refs/tags/v1.9.0', '1.9.0', 'commit'))
        self.assertEqual(check(tags + 'new refs/tags/v1.10.0', '1.9.0', 'commit'), '1.10.0')

    def test_missing_or_moved_pin(self):
        for tags in ('', 'different refs/tags/v1.0.0'):
            with self.assertRaisesRegex(ValueError, 'pin'):
                check(tags, '1.0.0', 'commit')
