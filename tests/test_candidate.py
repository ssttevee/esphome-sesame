from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import release


class CandidateTest(unittest.TestCase):
    def test_exact_tree_and_no_checkout_changes(self):
        with tempfile.TemporaryDirectory() as temp:
            def git(*args):
                return subprocess.check_output(['git', *args], cwd=temp)
            git('init', '-q', '-b', 'fixture')
            git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid',
                'commit', '-qm', 'initial', '--allow-empty')
            ref = release.candidate(Path(temp))
            self.assertEqual(git('branch', '--show-current'), b'fixture\n')
            self.assertFalse(git('status', '--porcelain'))
            expected = release.payload()
            actual = git('ls-tree', '-r', '--name-only', ref).decode().splitlines()
            self.assertEqual(set(actual), set(map(str, expected)))
            for path, data in expected.items():
                self.assertEqual(git('show', f'{ref}:{path}'), data)
            self.assertEqual(release.candidate(Path(temp)), ref)
            Path(temp, 'dirty').touch()
            with self.assertRaisesRegex(ValueError, 'clean'):
                release.candidate(Path(temp))
