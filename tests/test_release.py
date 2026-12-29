"""Test the release CLI against an isolated checkout of prepared sources."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
COMPONENT = Path('components/sesame')
PUBLIC = {'minimal.yaml', 'sesame-bt-proxy.yaml', 'secrets.example.yaml', 'bench.yaml', 'address.py'}
PUBLIC.update({'packages/sesame.yaml', 'packages/base.yaml', 'packages/lock.yaml', 'packages/rssi.yaml'})
CORE = {entry['output'] for entry in json.loads((ROOT / 'core.lock.json').read_text())['files'].values()}
FILES = CORE | {'__init__.py', 'sesame.cpp', 'sesame.h', 'sesame_core.h', 'psa_crypt.cpp',
                'psa_crypt.h', 'LICENSE.libsesame3bt-core'}
if (ROOT / COMPONENT / 'address.py').exists():
    FILES.add('address.py')
FILES.add('override.py')
ADAPTER = {'prepare_core.py', 'core.lock.json', 'patches/01-standard-includes.patch',
           'patches/02-client-only.patch', 'patches/03-os3-only.patch'}


class ReleaseTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.repo = self.base / 'source'
        self.src = self.repo / COMPONENT
        self.src.mkdir(parents=True)
        for name in PUBLIC | ADAPTER | {'release.py'}:
            (self.repo / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, self.repo / name)
        for name in FILES:
            shutil.copyfile(ROOT / COMPONENT / name, self.src / name)
        self.output = self.base / 'bundle'

    def package(self, error=None):
        result = subprocess.run([sys.executable, self.repo / 'release.py', '--output', self.output],
                                cwd=self.base, text=True, capture_output=True)
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, result.stderr)
        else:
            self.assertEqual(result.returncode, 0, result.stderr)

    def test_standalone_directory(self):
        docs = {'README.md', 'SECURITY.md', 'LICENSE'}
        for name in docs | {'private.md'}:
            (self.repo / name).write_text(name)
        (self.repo / 'secrets.yaml').write_text('private')
        (self.repo / 'local.yaml').write_text('private')
        for name in ('secrets.yaml', 'debug.cpp', 'upstream_private.h', 'private.py'):
            (self.src / name).write_text('private')
        self.package()
        actual = {p.relative_to(self.output): p.read_bytes() for p in self.output.rglob('*') if p.is_file()}
        expected = {COMPONENT / name: (self.src / name).read_bytes() for name in FILES}
        expected.update({Path(name): (self.repo / name).read_bytes() for name in PUBLIC | docs | ADAPTER})
        self.assertEqual(set(self.base.iterdir()), {self.repo, self.output})
        self.assertEqual(actual.keys(), expected.keys())
        for path, data in expected.items():
            self.assertEqual(actual[path], data, str(path))

    def reject(self, name):
        self.package(error=name)
        self.assertFalse(self.output.exists())

    def test_component_address_helper(self):
        (self.src / 'address.py').write_bytes(b'# component helper')
        self.package()
        self.assertEqual((self.output / COMPONENT / 'address.py').read_bytes(), b'# component helper')

    def test_existing_directory(self):
        self.output.mkdir()
        self.package(error='bundle')
        self.assertEqual(list(self.output.iterdir()), [])

    def test_source_symlink(self):
        private = self.base / 'private'
        private.write_text('private')
        path = self.src / 'sesame.h'
        path.unlink()
        path.symlink_to(private)
        self.reject('sesame.h')

    def test_dangling_document_symlink(self):
        (self.repo / 'LICENSE').symlink_to('missing')
        self.reject('LICENSE')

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

    def test_git_package(self):
        main = self.check_git_package('''  sesame_model: sesame_5_pro
  sesame_command_tag: Custom
  sesame_name: Front Door
  sesame_mac: !secret sesame_mac
  sesame_secret: !secret sesame_secret
packages:
  sesame: github://ssttevee/esphome-sesame/packages/sesame.yaml@${sesame_version}
''', ['Front Door'])
        self.assertTrue('sesame_lock->set_history_tag("Custom")' in main)
        self.check_device(main, 'sesame', 'Front Door')

    def check_device(self, main, prefix, name):
        self.assertTrue(f'{prefix}_device->set_device_id(' in main)
        self.assertTrue(f'{prefix}_device->set_name("{name}")' in main)
        self.assertTrue(f'{prefix}_ble_client->register_ble_node({prefix}_lock)' in main)
        for key in ('lock', 'battery_pct', 'battery_voltage', 'battery_critical', 'connection_sensor'):
            self.assertTrue(f'{prefix}_{key}->set_device_({prefix}_device)' in main, key)
            if key != 'lock':
                self.assertTrue(f'{prefix}_lock->set_{key}({prefix}_{key})' in main, key)

    def test_core_override(self):
        pin = json.loads((ROOT / 'core.lock.json').read_text())
        self.check_git_package(f"  sesame_core_version: {pin['revision']}\n" + self.two_locks, ['Top', 'Bottom'])
        self.assertIn(f"experimental libsesame3bt-core {pin['version']} @ {pin['revision']}", self.log)
        self.assertEqual(self.log.count('experimental libsesame3bt-core'), 1)
        # The external component and the upstream ref are both cached now.
        self.env['GIT_CONFIG_VALUE_1'] = 'https://example.invalid/'
        self.regenerate()
        self.assertIn('experimental libsesame3bt-core', self.log)
        yaml = self.node / 'node.yaml'
        yaml.write_text(yaml.read_text().replace(pin['revision'], 'v999.0.0'))
        self.regenerate(error='Cannot prepare Sesame core v999.0.0')
        yaml.write_text(yaml.read_text().replace('v999.0.0', 'bundled'))
        self.regenerate()
        self.assertNotIn('experimental libsesame3bt-core', self.log)
        for name in CORE:
            self.assertEqual((self.generated / name).read_bytes(), (self.src / name).read_bytes())

    def test_new_lock_from_override(self):
        # A disposable annotated tag with a model not present in the bundle.
        self.upstream = self.base / 'future'
        subprocess.run(['git', 'clone', '-q', '--no-local', str(ROOT / 'vendor/core'), self.upstream], check=True)
        header = self.upstream / 'lib/libsesame3bt-core/include/Sesame.h'
        header.write_text(header.read_text().replace('sesame_5 = 5,', 'sesame_5 = 5,\n\t\tsesame_99 = 99,'))
        for args in (['commit', '-qam', 'fixture'], ['tag', '-a', 'v99.0.0', '-m', 'fixture']):
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args],
                           cwd=self.upstream, check=True)
        snippet = '  sesame_core_version: v99.0.0\n' + self.two_locks.replace('sesame_5_us', 'sesame_99')
        main = self.check_git_package(snippet, ['Top', 'Bottom'])
        self.assertIn('model_t::sesame_99,', main)
        self.assertIn('sesame_99 = 99', (self.generated / 'upstream_Sesame.h').read_text())
        self.assertNotIn('sesame_99', (self.output / COMPONENT / 'upstream_Sesame.h').read_text())
        yaml = self.node / 'node.yaml'
        yaml.write_text(yaml.read_text().replace('sesame_99', 'sesame_98'))
        self.regenerate(error='does not declare sesame_98')

    def test_git_multiple_locks(self):
        main = self.check_git_package(self.two_locks, ['Top', 'Bottom'])
        self.assertFalse('->set_last_operation(' in main)
        self.check_multiple_bindings(main)

    def test_git_single_operation_details(self):
        main = self.check_git_package('''  sesame_model: sesame_5_pro
  sesame_operation_details: true
  sesame_mac: !secret sesame_mac
  sesame_secret: !secret sesame_secret
packages:
  sesame: github://ssttevee/esphome-sesame/packages/sesame.yaml@${sesame_version}
''', ['Sesame Lock'])
        self.assertTrue('sesame_lock->set_last_operation(sesame_last_operation)' in main)
        self.assertTrue('Sesame Lock Last Operation' in main)

    def test_git_per_lock_features(self):
        snippet = self.two_locks.replace('sesame_id: top', 'sesame_id: top\n          sesame_diagnostics: true')
        main = self.check_git_package(snippet + '''          sesame_operation_details: true
          sesame_mechanical_details: true
''', ['Top', 'Bottom'])
        self.check_multiple_bindings(main)
        self.assertIn('top_ble_client->register_ble_node(top_rssi)', main)
        self.assertIn('top_rssi->set_device_(top_device)', main)
        self.assertNotIn('bottom_rssi', main)
        for key in ('connection_uptime', 'reconnect_count', 'last_error'):
            self.assertEqual(main.count(f'->set_{key}('), 1)
            self.assertIn(f'top_lock->set_{key}(top_{key})', main)
        for key in ('last_operation', 'operation_tag', 'operation_source', 'operation_time',
                    'position', 'target', 'motor_stopped', 'clutch_failed'):
            self.assertEqual(main.count(f'->set_{key}('), 1)
            self.assertTrue(f'bottom_lock->set_{key}(bottom_{key})' in main)
            self.assertTrue(f'bottom_{key}->set_device_(bottom_device)' in main)

    two_locks = '''packages:
  sesame:
    url: https://github.com/ssttevee/esphome-sesame.git
    ref: ${sesame_version}
    files:
      - packages/base.yaml
      - path: packages/lock.yaml
        vars:
          sesame_id: top
          sesame_command_tag: Upstairs
          sesame_name: Top
          sesame_model: sesame_5_pro
          sesame_mac: !secret sesame_mac
          sesame_secret: !secret sesame_secret
      - path: packages/lock.yaml
        vars:
          sesame_id: bottom
          sesame_name: Bottom
          sesame_model: sesame_5_us
          sesame_mac: !secret bottom_mac
          sesame_secret: !secret bottom_secret
'''

    def check_multiple_bindings(self, main):
        self.check_device(main, 'top', 'Top')
        self.check_device(main, 'bottom', 'Bottom')
        self.assertTrue('top_ble_client->set_address(0xCAFEBABE1234ULL)' in main)
        self.assertTrue('bottom_ble_client->set_address(0xCAFEBABE1235ULL)' in main)
        self.assertTrue('top_lock->set_history_tag("Upstairs")' in main)
        self.assertTrue('bottom_lock->set_history_tag("ESPHome")' in main)
        self.assertTrue('top_lock->set_secret(libsesame3bt::Sesame::model_t::sesame_5_pro, "' + '01' * 16 + '"' in main)
        self.assertTrue('bottom_lock->set_secret(libsesame3bt::Sesame::model_t::sesame_5_us, "' + '02' * 16 + '"' in main)

    def check_git_package(self, snippet, names):
        self.package()
        origin = self.output
        env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file',
                   GIT_CONFIG_COUNT='1', GIT_CONFIG_KEY_0=f'url.{origin.as_uri()}.insteadOf',
                   GIT_CONFIG_VALUE_0='https://github.com/ssttevee/esphome-sesame.git')
        upstream = getattr(self, 'upstream', ROOT / 'vendor/core')
        env.update(GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_1=f'url.{upstream.as_uri()}.insteadOf',
                   GIT_CONFIG_VALUE_1='https://github.com/homy-newfs8/libsesame3bt-core.git')
        for args in (['init', '-b', 'fixture'], ['add', '.'],
                     ['-c', 'user.name=Fixture', '-c', 'user.email=test@example.invalid', 'commit', '-m', 'fixture']):
            subprocess.run(['git', *args], cwd=origin, env=env, check=True, capture_output=True)
        node = self.base / 'consumer'
        node.mkdir()
        (node / 'secrets.yaml').write_text("sesame_mac: 'CA:FE:BA:BE:12:34'\nsesame_secret: '" + '01' * 16 + "'\n"
                                           "bottom_mac: 'CA:FE:BA:BE:12:35'\nbottom_secret: '" + '02' * 16 + "'\n")
        (node / 'node.yaml').write_text('''esphome:
  name: package-test
esp32:
  board: esp32dev
  framework:
    type: esp-idf
substitutions:
  sesame_version: fixture
''' + snippet)
        self.node, self.env = node, env
        self.regenerate()
        src = node / '.esphome/build/package-test/src'
        self.generated = src / 'esphome' / COMPONENT
        main = (src / 'main.cpp').read_text()
        self.assertIn('->set_secret(libsesame3bt::Sesame::model_t::sesame_5_pro,', main)
        self.assertEqual(main.count('->set_secret('), len(names))
        for name in names:
            for suffix in ('', ' Battery', ' Battery Voltage', ' Battery Critical', ' Connection'):
                self.assertIn(name + suffix, main)
        self.assertTrue((src / 'esphome' / COMPONENT / 'upstream_ClientCore.cpp').is_file())
        return main

    def regenerate(self, error=None):
        result = subprocess.run([sys.executable, '-m', 'esphome', 'compile', '--only-generate', 'node.yaml'],
                                cwd=self.node, env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.log = result.stdout
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, self.log)
        else:
            self.assertEqual(result.returncode, 0, self.log)

    def test_git_external_component(self):
        self.package()
        origin = self.output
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
