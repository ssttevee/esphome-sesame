"""Exercise ESPHome validation, including the real sensor/lock schemas."""
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]


class ConfigTest(unittest.TestCase):
    def validate(self, config, secret='01' * 16, error=None, generate=False):
        with tempfile.TemporaryDirectory() as directory:
            here = Path(directory)
            (here / 'components').symlink_to(ROOT / 'components', target_is_directory=True)
            shutil.copytree(ROOT / 'packages', here / 'packages')
            shutil.copyfile(ROOT / 'bench.yaml', here / 'bench.yaml')
            shutil.copyfile(ROOT / 'minimal.yaml', here / 'minimal.yaml')
            (here / 'node.yaml').write_text(config)
            (here / 'secrets.yaml').write_text(
                "sesame_mac: 'CA:FE:BA:BE:12:34'\n"
                "sesame_api_key: 'AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8='\n"
                f"sesame_secret: '{secret}'\n"
            )
            command = ['compile', '--only-generate'] if generate else ['config']
            result = subprocess.run([sys.executable, '-m', 'esphome', *command, 'node.yaml'],
                                    cwd=here, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
            if error:
                self.assertNotEqual(result.returncode, 0)
                self.assertIn(error, result.stdout)
            else:
                self.assertEqual(result.returncode, 0, result.stdout)
                self.assertNotIn(secret, result.stdout)
                if generate:
                    return (here / '.esphome/build/sesame-bt-proxy-poe/src/main.cpp').read_text()
                return result.stdout

    # Exercise the component independently of the proxy's board and OTA requirements.
    proxy = (ROOT / 'sesame-bt-proxy.yaml').read_text()
    example = '''esphome:
  name: sesame-bt-proxy-poe
logger:
esp32:
  board: esp32dev
  framework:
    type: esp-idf
''' + proxy[proxy.index('esp32_ble_tracker:'):]

    second_lock = '''
  - ble_client_id: back_door_ble
    model: sesame_5_us
    secret: !secret sesame_secret
    lock:
      name: Back Door
'''

    def test_duplicate_client(self):
        config = self.example + self.second_lock.replace('back_door_ble', 'front_door_ble')
        self.validate(config, error="BLE client 'front_door_ble' is already assigned to a Sesame lock")

    def two_clients(self, mac='CA:FE:BA:BE:12:35'):
        return self.example.replace('external_components:', f'''  - id: back_door_ble
    mac_address: '{mac}'
    auto_connect: false

external_components:''')

    def test_core_version(self):
        self.validate(self.example.replace('    model:', '    core_version: main\n    model:'),
                      error='upstream tag')
        self.validate(self.two_clients() + self.second_lock.replace('    model:', '    core_version: v0.50.0\n    model:'),
                      error='same core_version')

    def test_duplicate_mac(self):
        config = self.two_clients('ca:fe:ba:be:12:34') + self.second_lock
        self.validate(config, error="'back_door_ble' has the same MAC address as 'front_door_ble'")

    def test_distinct_assignments(self):
        cpp = self.validate(self.two_clients() + self.second_lock, generate=True)
        self.assertEqual(cpp.count('->set_reconnect_backoff(true)'), 1)
        self.assertIn('sesame_5_lock->set_reconnect_backoff(true)', cpp)

    def test_ambiguous_lock_id(self):
        self.validate(self.example + '\n    id: another_lock\n', error='only one of id and lock.id')

    def test_ambiguous_client(self):
        config = self.two_clients().replace('ble_client_id: front_door_ble\n    ', '')
        self.validate(config, error="Too many candidates found for 'ble_client_id'")

    def test_full_node(self):
        from esphome.const import __version__
        try:
            from esphome.core import Version
        except ImportError:
            from esphome.config_validation import Version
        minimum = next((line.split(':')[1].strip() for line in self.proxy.splitlines()
                        if line.strip().startswith('min_version:')), '0.0.0')
        if Version.parse(__version__) < Version.parse(minimum):
            self.validate(self.proxy, error='Please update to at least ' + minimum)
        else:
            self.validate(self.proxy)

    def test_backoff_respects_manual_clients(self):
        manual = self.example.replace('    mac_address:', '    auto_connect: false\n    mac_address:')
        self.assertNotIn('->set_reconnect_backoff(true)', self.validate(manual, generate=True))
        self.assertIn('->set_reconnect_backoff(true)', self.validate(self.example, generate=True))

    def test_diagnostic_category(self):
        text = self.validate(self.example)
        self.assertEqual(text.count('entity_category: diagnostic'), 4)

    def test_lock_only(self):
        self.validate(self.example.split('    battery_pct:')[0])

    def test_bench_package(self):
        from esphome.components.debug import sensor
        cfg = 'packages:\n  bench: !include bench.yaml\n' + self.example
        if not hasattr(sensor, 'CONF_MIN_FREE'):
            # The optional bench instrumentation requires ESPHome 2026.2+.
            self.validate(cfg, error='[min_free] is an invalid option')
            return
        text = self.validate(cfg)
        for label in ('Link RSSI', 'Free Heap', 'Minimum Heap', 'Node Uptime', 'Bench BLE'):
            self.assertIn('name: Sesame ' + label, text)

    def test_default_package_model(self):
        cfg = self.example.split('esp32_ble_tracker:')[0] + '''
substitutions:
  sesame_mac: !secret sesame_mac
  sesame_secret: !secret sesame_secret
packages:
  sesame: !include packages/sesame.yaml
'''
        cpp = self.validate(cfg, generate=True)
        self.assertTrue('->set_secret(libsesame3bt::Sesame::model_t::sesame_5_us,' in cpp)
        self.assertTrue('sesame_lock->set_history_tag("ESPHome")' in cpp)
        self.assertFalse('->set_operation_' in cpp or '->set_last_operation(' in cpp)
        text = self.validate(cfg)
        self.assertIn('sesame_ble_client->register_ble_node(sesame_rssi)', cpp)
        self.assertIn('sesame_lock->set_clutch_failed(sesame_clutch_failed)', cpp)
        self.assertEqual(text.count('disabled_by_default: true'), 7)
        self.assertRegex(text, r'(?s)clutch_failed:\s+id: sesame_clutch_failed\s+[^:]+: [^\n]+\s+name: Sesame Lock Clutch Failed\s+disabled_by_default: false')
        enabled = cfg.replace('  sesame_mac:', '''  sesame_operation_details: true
  sesame_command_tag: Bridge
  sesame_mac:''')
        cpp = self.validate(enabled, generate=True)
        for key in ('position', 'last_error', 'operation_source'):
            self.assertIn(f'sesame_lock->set_{key}(sesame_{key})', cpp)
        self.assertIn('sesame_ble_client->register_ble_node(sesame_rssi)', cpp)
        self.assertIn('sesame_lock->set_history_tag("Bridge")', cpp)

    def test_minimal_package(self):
        cfg = self.example.split('esp32_ble_tracker:')[0] + 'packages:\n  lock_node: !include minimal.yaml\n'
        text = self.validate(cfg)
        self.assertIn('name: Sesame 5 Lock', text)
        self.assertNotIn('name: Sesame 5 Battery', text)

    def test_link_diagnostics(self):
        text = self.validate(self.example + '''
    connection_uptime:
      name: Session Uptime
      disabled_by_default: true
    reconnect_count:
      name: Session Reconnects
      disabled_by_default: true
''')
        self.assertEqual(text.count('entity_category: diagnostic'), 6)
        self.assertIn('device_class: duration', text)
        self.assertIn('state_class: total_increasing', text)

    def test_optional_entities(self):
        keys = ('position', 'target', 'motor_stopped', 'clutch_failed', 'last_error',
                'last_operation', 'operation_source', 'operation_tag', 'operation_time')
        config = self.example + ''.join(f'\n    {key}: {{name: {key}}}' for key in keys)
        cpp = self.validate(config, generate=True)
        for key in keys:
            self.assertTrue(f'sesame_5_lock->set_{key}(' in cpp, key)
        text = self.validate(config)
        self.assertIn('device_class: timestamp', text)
        self.assertIn('device_class: problem', text)

    def test_command_tag(self):
        self.assertTrue('->set_history_tag("ESPHome")' in self.validate(self.example, generate=True))
        tag = 'a' * 29
        config = self.example + f'\n    history_tag: "{tag}"\n'
        self.assertTrue(f'->set_history_tag("{tag}")' in self.validate(config, generate=True))
        self.validate(config.replace(tag, 'é' * 15), error='29')

    def test_invalid_key(self):
        self.validate(self.example, '01' * 15 + 'gg', '32 hexadecimal')

    def test_mixed_models(self):
        config = self.two_clients().replace('sesame_5_us', 'sesame_5_pro')
        config += self.second_lock.replace('sesame_5_us', 'sesame_5')
        cpp = self.validate(config, generate=True)
        self.assertIn('sesame_5_lock->set_secret(libsesame3bt::Sesame::model_t::sesame_5_pro,', cpp)
        self.assertIn('->set_secret(libsesame3bt::Sesame::model_t::sesame_5,', cpp)

    def test_sesame_6_models(self):
        cfg = self.two_clients().replace('sesame_5_us', 'sesame_6_pro')
        cpp = self.validate(cfg + self.second_lock.replace('sesame_5_us', 'sesame_6'), generate=True)
        self.assertTrue('sesame_5_lock->set_secret(libsesame3bt::Sesame::model_t::sesame_6_pro,' in cpp)
        self.assertTrue('->set_secret(libsesame3bt::Sesame::model_t::sesame_6,' in cpp)
        self.validate(self.example.replace('sesame_5_us', 'sesame_bot_3'), error='sesame_5_us')

    def test_wrong_model(self):
        self.validate(self.example.replace('sesame_5_us', 'sesame_4'), error='sesame_5_us')

    def test_missing_client(self):
        self.validate(self.example.replace('ble_client_id: front_door_ble', 'ble_client_id: unknown_ble'), error='unknown_ble')
