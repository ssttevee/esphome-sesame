"""Consume tracked sources through ESPHome's Git loader, without a prepared tree."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
PIN = json.loads((ROOT / 'core.lock.json').read_text())


class PackageTest(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.base = Path(temp.name)
        self.src = self.base / 'source'
        for name in subprocess.check_output(['git', 'ls-files'], cwd=ROOT, text=True).splitlines():
            if (ROOT / name).is_file():
                (self.src / name).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / name, self.src / name)
        self.assertFalse(list((self.src / 'components/sesame').glob('upstream_*')))
        self.node = self.base / 'consumer'
        self.node.mkdir()
        self.generated = self.node / '.esphome/build/package-test/src/esphome/components/sesame'
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}
        self.env.update(GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM='1', GIT_ALLOW_PROTOCOL='file',
                        GIT_CONFIG_COUNT='2', GIT_CONFIG_KEY_0=f'url.{self.src.as_uri()}.insteadOf',
                        GIT_CONFIG_VALUE_0='https://github.com/ssttevee/esphome-sesame.git',
                        GIT_CONFIG_KEY_1=f"url.{(ROOT / 'vendor/core').as_uri()}.insteadOf",
                        GIT_CONFIG_VALUE_1=PIN['repository'] + '.git')
        (self.node / 'secrets.yaml').write_text("sesame_mac: 'CA:FE:BA:BE:12:34'\nsesame_secret: '" + '01'*16 + "'\n"
                                               "bottom_mac: 'CA:FE:BA:BE:12:35'\nbottom_secret: '" + '02'*16 + "'\n")

    def start(self, snippet, error=None):
        for args in (['init', '-b', 'main'], ['add', '.'], ['commit', '-m', 'fixture']):
            subprocess.run(['git', '-c', 'user.name=Test', '-c', 'user.email=test@example.invalid', *args],
                           cwd=self.src, env=self.env, check=True, capture_output=True)
        (self.node / 'node.yaml').write_text('''esphome:
  name: package-test
esp32:
  board: esp32dev
  framework:
    type: esp-idf
substitutions:
  sesame_version: &sesame_version main
''' + snippet)
        return self.regenerate(error)

    def regenerate(self, error=None):
        result = subprocess.run([sys.executable, '-m', 'esphome', 'compile', '--only-generate', 'node.yaml'],
                                cwd=self.node, env=self.env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        self.log = result.stdout
        if error:
            self.assertNotEqual(result.returncode, 0)
            self.assertIn(error, self.log)
            return
        self.assertEqual(result.returncode, 0, self.log)
        return (self.generated.parents[2] / 'main.cpp').read_text()

    def check_pin(self):
        for entry in PIN['files'].values():
            data = (self.generated / entry['output']).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry['output_sha256'])

    # Before 2026.4, shorthand silently ignores a substituted Git ref and the
    # long form rejects it. Use a literal suffix or a YAML alias, respectively.
    one = '''  sesame_model: sesame_5_pro
  sesame_mac: !secret sesame_mac
  sesame_secret: !secret sesame_secret
packages:
  sesame: github://ssttevee/esphome-sesame/packages/sesame.yaml@main
'''
    two = '''packages:
  sesame:
    url: https://github.com/ssttevee/esphome-sesame.git
    ref: *sesame_version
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

    def test_default_offline_rebuild(self):
        main = self.start(self.one)
        self.assertIn('sesame_ble_client->register_ble_node(sesame_lock)', main)
        self.assertNotIn('->set_last_operation(', main)
        self.check_pin()
        self.env['GIT_CONFIG_VALUE_1'] = 'https://example.invalid/'
        shutil.rmtree(self.generated)
        self.regenerate()
        self.check_pin()

    def test_reject_changed_output_digest(self):
        lock = self.src / 'core.lock.json'
        data = json.loads(lock.read_text())
        next(iter(data['files'].values()))['output_sha256'] = '0'*64
        lock.write_text(json.dumps(data))
        self.start(self.one, error='sha256 mismatch')

    def test_single_options(self):
        main = self.start('  sesame_operation_details: true\n  sesame_command_tag: Custom\n' + self.one)
        self.assertIn('sesame_lock->set_history_tag("Custom")', main)
        self.assertIn('sesame_lock->set_last_operation(sesame_last_operation)', main)
        self.assertIn('Sesame Lock Last Operation', main)

    def test_per_lock_features(self):
        main = self.start(self.two + '          sesame_operation_details: true\n')
        # ESPHome renamed the entity setter during 2026.
        main = main.replace('->set_device(', '->set_device_(')
        self.assertEqual(main.count('->set_secret('), 2)
        for prefix, addr, model, key, tag in [('top','34','sesame_5_pro','01','Upstairs'),
                                               ('bottom','35','sesame_5_us','02','ESPHome')]:
            self.assertIn(f'{prefix}_device->set_name("{prefix.title()}")', main)
            self.assertIn(f'{prefix}_ble_client->set_address(0xCAFEBABE12{addr}ULL)', main)
            self.assertIn(f'{prefix}_ble_client->register_ble_node({prefix}_lock)', main)
            self.assertIn(f'{prefix}_lock->set_history_tag("{tag}")', main)
            self.assertIn(f'{prefix}_lock->set_secret(libsesame3bt::Sesame::model_t::{model}, "{key*16}"', main)
            for name in ('lock','battery_pct','battery_voltage','battery_critical','connection_sensor'):
                self.assertIn(f'{prefix}_{name}->set_device_({prefix}_device)', main)
            self.assertIn(f'{prefix}_ble_client->register_ble_node({prefix}_rssi)', main)
            self.assertIn(f'{prefix}_rssi->set_device_({prefix}_device)', main)
            for key in ('connection_uptime','reconnect_count','last_error','position','target','motor_stopped','clutch_failed'):
                self.assertIn(f'{prefix}_lock->set_{key}({prefix}_{key})', main)
                self.assertIn(f'{prefix}_{key}->set_device_({prefix}_device)', main)
        for key in ('last_operation','operation_tag','operation_source','operation_time'):
            self.assertEqual(main.count(f'->set_{key}('), 1)
            self.assertIn(f'bottom_lock->set_{key}(bottom_{key})', main)
            self.assertIn(f'bottom_{key}->set_device_(bottom_device)', main)
        self.check_pin()

    def test_override_and_rollback(self):
        future = self.base / 'future'
        subprocess.run(['git','clone','-q','--no-local',str(ROOT / 'vendor/core'),future],check=True)
        header = future / 'lib/libsesame3bt-core/include/Sesame.h'
        header.write_text(header.read_text().replace('sesame_5 = 5,', 'sesame_5 = 5,\n\t\tsesame_99 = 99,'))
        for args in (['commit','-qam','fixture'], ['tag','-a','v99.0.0','-m','fixture']):
            subprocess.run(['git','-c','user.name=Test','-c','user.email=test@example.invalid',*args], cwd=future,check=True)
        self.env['GIT_CONFIG_KEY_1'] = f'url.{future.as_uri()}.insteadOf'
        self.start(self.two)
        self.check_pin()
        node = self.node / 'node.yaml'
        original = node.read_text()
        override = original.replace('packages:', '  sesame_core_version: v99.0.0\npackages:').replace('sesame_5_us','sesame_99')
        node.write_text(override)
        self.assertIn('model_t::sesame_99,', self.regenerate())
        self.assertEqual(self.log.count('experimental libsesame3bt-core'), 1)
        self.assertIn('sesame_99 = 99', (self.generated / 'upstream_Sesame.h').read_text())
        self.env['GIT_CONFIG_VALUE_1'] = 'https://example.invalid/'
        node.write_text(override.replace('sesame_99','sesame_98'))
        self.regenerate(error='does not declare sesame_98')
        node.write_text(override.replace('v99.0.0','v999.0.0'))
        self.regenerate(error='Cannot prepare Sesame core v999.0.0')
        node.write_text(original)
        self.regenerate()
        self.check_pin()
