"""Offline CLI checks in disposable clones, never in the maintainer's checkout."""
import json
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


def git(repo, *args):
    return subprocess.check_output(['git', '-C', repo, *args], text=True).strip()


class UpdateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / 'repo'
        git(ROOT, 'clone', '-q', '--no-hardlinks', '.', self.repo)
        self.core = self.repo / 'vendor/core'
        git(self.repo, '-c', 'protocol.file.allow=always', '-c',
            f'submodule.vendor/core.url={ROOT}/vendor/core', 'submodule', 'update', '-q', '--init', 'vendor/core')
        git(self.repo, 'submodule', 'init', '-q', 'vendor/core')
        for path in ('tools/update_core.py', 'prepare_core.py'):
            (self.repo / path).parent.mkdir(exist_ok=True)
            shutil.copy(ROOT / path, self.repo / path)
        self.lock = self.repo / 'core.lock.json'
        self.original = self.lock.read_bytes()
        self.pin = json.loads(self.original)

    def update(self, *args):
        return subprocess.run([sys.executable, 'tools/update_core.py', *args], cwd=self.repo,
                              text=True, capture_output=True)

    def unchanged(self):
        self.assertEqual(self.lock.read_bytes(), self.original)
        self.assertEqual(git(self.core, 'rev-parse', 'HEAD'), self.pin['revision'])
        self.assertEqual(git(self.repo, 'rev-parse', ':vendor/core'), self.pin['revision'])
        self.assertFalse(list((self.repo / 'components/sesame').glob('upstream_*')))

    def test_current_preview_reproduces_lock(self):
        result = self.update('v' + self.pin['version'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.pin['revision'], result.stdout)
        self.assertIn('No changes', result.stdout)
        self.unchanged()
