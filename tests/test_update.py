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
        result = self.update(self.pin['revision'])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(self.pin['revision'], result.stdout)
        self.assertIn('No changes', result.stdout)
        self.unchanged()

    def new_release(self):
        manifest = self.core / 'library.json'
        manifest.write_text(json.dumps(dict(json.loads(manifest.read_text()), version='99.0.0')))
        with (self.core / next(iter(self.pin['files']))).open('a') as source:
            source.write('\n// test release\n')
        git(self.core, '-c', 'user.name=Test', '-c', 'user.email=test@example.org',
            '-c', 'commit.gpgSign=false', 'commit', '-qam', 'Test release')
        target = git(self.core, 'rev-parse', 'HEAD')
        git(self.core, 'tag', '--no-sign', 'v99.0.0', target)
        git(self.core, 'checkout', '-q', '--detach', self.pin['revision'])
        return target

    def test_conflict_names_patch_and_keeps_old_pin(self):
        target = self.new_release()
        path = next(iter(self.pin['files']))
        patch = self.repo / 'patches/99-conflict.patch'
        patch.write_text(f'--- a/{path}\n+++ b/{path}\n@@ -1 +1 @@\n-no such line\n+replacement\n')
        result = self.update(target, '--apply')
        self.assertNotEqual(result.returncode, 0)
        self.unchanged()
        self.assertIn(patch.name, result.stderr)
        self.assertIn(path, result.stderr)

    def test_dirty_submodule_is_not_moved(self):
        target = self.new_release()
        scratch = self.core / 'local-notes'
        scratch.write_text('keep me')
        result = self.update(target, '--apply')
        self.assertNotEqual(result.returncode, 0)
        self.assertIn('vendor/core', result.stderr)
        self.assertEqual(scratch.read_text(), 'keep me')
        self.unchanged()

    def test_only_apply_moves_pin_and_both_sets_of_hashes(self):
        target = self.new_release()
        preview = self.update('v99.0.0')
        self.assertEqual(preview.returncode, 0, preview.stderr)
        self.assertIn(target, preview.stdout)
        self.unchanged()
        result = self.update(target, '--apply')
        self.assertEqual(result.returncode, 0, result.stderr)
        lock = json.loads(self.lock.read_bytes())
        self.assertEqual(lock['version'], '99.0.0')
        self.assertEqual(lock['revision'], target)
        self.assertEqual(git(self.core, 'rev-parse', 'HEAD'), target)
        self.assertEqual(git(self.repo, 'rev-parse', ':vendor/core'), self.pin['revision'])
        for args in ([], ['--check']):
            subprocess.run([sys.executable, 'prepare_core.py', *args], cwd=self.repo,
                           check=True, stdout=subprocess.PIPE)


if __name__ == '__main__':
    unittest.main()
