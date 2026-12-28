"""Test the release CLI against an isolated checkout of prepared sources."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = Path('components/sesame')
PUBLIC = {'minimal.yaml', 'sesame-bt-proxy.yaml', 'secrets.example.yaml', 'bench.yaml', 'address.py'}
CORE = {entry['output'] for entry in json.loads((ROOT / 'core.lock.json').read_text())['files'].values()}
FILES = CORE | {'__init__.py', 'sesame.cpp', 'sesame.h', 'sesame_core.h', 'psa_crypt.cpp',
                'psa_crypt.h', 'LICENSE.libsesame3bt-core'}
if (ROOT / COMPONENT / 'address.py').exists():
    FILES.add('address.py')


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / 'source'
        self.src = self.repo / COMPONENT
        self.src.mkdir(parents=True)
        for name in PUBLIC | {'core.lock.json', 'prepare_core.py', 'release.py'}:
            shutil.copyfile(ROOT / name, self.repo / name)
        for name in FILES:
            shutil.copyfile(ROOT / COMPONENT / name, self.src / name)
        self.output = self.base / 'bundle'
        self.archive = self.base / 'bundle.zip'

    def package(self, output=None, error=None):
        result = subprocess.run([sys.executable, self.repo / 'release.py', '--output', output or self.output],
                                cwd=self.base, text=True, capture_output=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_standalone_directory(self):
        (self.repo / 'secrets.yaml').write_text('private')
        (self.repo / 'local.yaml').write_text('private')
        for name in ('secrets.yaml', 'debug.cpp', 'upstream_private.h', 'private.py'):
            (self.src / name).write_text('private')
        self.package()
        actual = {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob('*') if p.is_file()}
        expected = {COMPONENT / name: (self.src / name).read_bytes() for name in FILES}
        expected.update({Path(name): (self.repo / name).read_bytes() for name in PUBLIC})
        self.assertEqual(actual.keys(), expected.keys())
        self.assertEqual(actual, expected)

    def reject(self, name):
        self.package(error=name)
        self.assertFalse(self.output.exists())
        self.assertFalse(self.archive.exists())

    def test_component_address_helper(self):
        (self.src / 'address.py').write_bytes(b'# component helper')
        self.package()
        self.assertEqual((self.output / COMPONENT / 'address.py').read_bytes(), b'# component helper')
        with zipfile.ZipFile(self.archive) as archive:
            self.assertEqual(archive.read('components/sesame/address.py'), b'# component helper')

    def test_existing_zip(self):
        self.archive.write_bytes(b'original')
        self.package(error='bundle.zip')
        self.assertEqual(self.archive.read_bytes(), b'original')
        self.assertFalse(self.output.exists())

    def test_existing_directory(self):
        self.output.mkdir()
        self.package(error='bundle')
        self.assertEqual(list(self.output.iterdir()), [])
        self.assertFalse(self.archive.exists())

    def test_source_symlink(self):
        private = self.base / 'private'
        private.write_text('private')
        path = self.src / 'sesame.h'
        path.unlink()
        path.symlink_to(private)
        self.reject('sesame.h')

    def test_missing_digest_cannot_disable_verification(self):
        lock = self.repo / 'core.lock.json'
        data = json.loads(lock.read_text())
        entry = next(iter(data['files'].values()))
        entry['output_sha256'] = None
        lock.write_text(json.dumps(data))
        self.reject(entry['output'])

    def test_lock_path_escape(self):
        lock = self.repo / 'core.lock.json'
        data = json.loads(lock.read_text())
        entry = next(iter(data['files'].values()))
        shutil.copyfile(self.src / entry['output'], self.src.parent / 'outside.h')
        entry['output'] = '../outside.h'
        lock.write_text(json.dumps(data))
        self.reject('outside.h')

    def test_no_local_credentials_in_examples(self):
        for name in PUBLIC:
            with self.subTest(name=name):
                path = self.repo / name
                original = path.read_bytes()
                path.write_bytes(original + b'\n# local password: private\n')
                self.reject(name)
                path.write_bytes(original)

    def test_modified_core(self):
        (self.src / 'upstream_Sesame.h').write_text('modified')
        self.reject('upstream_Sesame.h')

    def test_modified_license(self):
        (self.src / 'LICENSE.libsesame3bt-core').write_text('modified')
        self.reject('LICENSE.libsesame3bt-core')

    def test_reproducible_zip(self):
        self.package()
        self.assertTrue(self.archive.is_file())
        with zipfile.ZipFile(self.archive) as archive:
            expected = PUBLIC | {(COMPONENT / n).as_posix() for n in FILES}
            self.assertEqual(archive.namelist(), sorted(expected))
            for name in archive.namelist():
                self.assertEqual(archive.read(name), (self.repo / name).read_bytes())
        (self.src / 'sesame.cpp').chmod(0o700)
        self.package(self.base / 'other.v1')
        self.assertEqual(self.archive.read_bytes(), (self.base / 'other.v1.zip').read_bytes())

    def test_git_external_component(self):
        self.package()
        origin = self.base / 'origin'
        with zipfile.ZipFile(self.archive) as archive:
            archive.extractall(origin)
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file')

        def git(*args):
            subprocess.run(['git', *args], cwd=origin, env=env, check=True, capture_output=True)

        git('init', '-b', 'fixture')
        git('add', '.')
        git('-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture')
        node = self.base / 'consumer'
        node.mkdir()
        (node / 'node.yaml').write_text(f"""
esphome:
  name: release-test
esp32:
  board: esp32-s3-devkitc-1
  framework:
    type: esp-idf
esp32_ble_tracker:
ble_client:
  - id: door_ble
    mac_address: 'CA:FE:BA:BE:12:34'
external_components:
  - source:
      type: git
      url: '{origin.as_uri()}'
      ref: fixture
    components: [sesame]
sesame:
  - ble_client_id: door_ble
    model: sesame_5_us
    secret: '{'01' * 16}'
    lock:
      name: Fixture Lock
""")
        result = subprocess.run([sys.executable, '-m', 'esphome', 'compile', '--only-generate', 'node.yaml'],
                                cwd=node, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.assertEqual(result.returncode, 0, result.stdout)
        generated = node / '.esphome/build/release-test/src/esphome' / COMPONENT
        for name in FILES:
            if name.endswith(('.cpp', '.h')):
                self.assertTrue((generated / name).is_file(), name)
                self.assertEqual((generated / name).read_bytes(), (self.src / name).read_bytes())
