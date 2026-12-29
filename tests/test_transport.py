"""Host tests for SesameLock behind ESPHome's real BLE client.

Real: SesameLock, the vendored core and PSA adapter, ESP-IDF's TF-PSA-Crypto and
ESPHome's BLEClient/BLEClientBase, lock and sensor sources (ASan/UBSan).
Fake: Bluedroid, FreeRTOS and the ESPHome application (transport/harness.cpp).
The lock on the other end is test_core.PythonLock.
Needs ESPHome importable and an ESP-IDF 6 tree, like test_core.
"""
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'tests'))
import test_core  # noqa: E402
from test_core import KEY, Process, PythonLock, tx  # noqa: E402

COMPONENT = ROOT / 'components' / 'sesame'
HERE = ROOT / 'tests' / 'transport'
SPEC = importlib.util.find_spec('esphome')
SOURCES = [
    'components/ble_client/ble_client.cpp', 'components/esp32_ble_client/ble_client_base.cpp',
    'components/esp32_ble_client/ble_service.cpp', 'components/esp32_ble_client/ble_characteristic.cpp',
    'components/ble_device_base/ble_device.cpp', 'components/ble_device_base/ble_client_state.cpp',
    'components/lock/lock.cpp', 'components/sensor/sensor.cpp', 'components/binary_sensor/binary_sensor.cpp',
    'components/text_sensor/text_sensor.cpp', 'core/helpers.cpp',
]
UNKNOWN, LOCKED, UNLOCKED, JAMMED = range(4)
CONGESTED = '8f'


def stage_esphome(src, esphome, extensions):
    # ESPHome headers include each other relatively, so -I alone cannot replace defines.h.
    shutil.copytree(esphome, src / 'esphome', ignore=lambda d, names: [
        n for n in names if not (Path(d) / n).is_dir() and not n.endswith(extensions)])
    shutil.copytree(HERE / 'stubs', src, dirs_exist_ok=True)


def idf_headers():
    components = test_core.IDF / 'components'
    psa = components / 'mbedtls/mbedtls/tf-psa-crypto'
    return [psa / 'include', psa / 'drivers/builtin/include',
            components / 'bt/host/bluedroid/api/include/api', components / 'bt/include/esp32s3/include',
            components / 'esp_common/include']


@unittest.skipUnless(test_core.IDF and SPEC, 'needs ESPHome and an ESP-IDF 6 tree')
class HeaderTest(unittest.TestCase):
    def test_transport_api(self):
        """Set ESPHOME_HEADER_ROOT to an unpacked wheel to check another release without installing it."""
        test_core.prepare_core.prepare()
        installed = Path(next(iter(SPEC.submodule_search_locations)))
        root = Path(os.environ.get('ESPHOME_HEADER_ROOT', installed.parent))
        src = Path(self.enterContext(tempfile.TemporaryDirectory()))
        stage_esphome(src, root / 'esphome', '.h')
        include = [src, test_core.prepare_core.OUTPUT, COMPONENT, *idf_headers()]
        test_core.run('g++', '-std=gnu++20', '-DUSE_ESP32', '-DESPHOME_LOG_LEVEL=5', '-fsyntax-only',
                      '-Werror', '-fno-exceptions', *(f'-I{p}' for p in include), COMPONENT / 'sesame.cpp')


@unittest.skipUnless(test_core.IDF and SPEC, 'needs ESPHome and an ESP-IDF 6 tree')
class TransportTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        test_core.prepare_core.prepare()
        cls.work = Path(tempfile.mkdtemp(prefix='sesame-transport-'))
        cls.addClassCleanup(shutil.rmtree, cls.work)
        src = cls.work / 'src'
        stage_esphome(src, Path(next(iter(SPEC.submodule_search_locations))), ('.h', '.cpp'))

        components = test_core.IDF / 'components'
        psa = components / 'mbedtls/mbedtls/tf-psa-crypto'
        shim = cls.work / 'shim/mbedtls'
        shim.mkdir(parents=True)
        for name in ('bignum', 'ecp'):
            (shim / f'{name}.h').write_text(f'#include "mbedtls/private/{name}.h"\n')
        library = test_core.cmake_library(psa, cls.work / 'psa', 'tfpsacrypto', f'-idirafter {shim.parent}')
        include = [f'-I{p}' for p in (
            src, test_core.prepare_core.OUTPUT, COMPONENT, *idf_headers(), cls.work / 'psa/include')]
        cxx = ['g++', '-std=gnu++20', '-g', '-DUSE_ESP32', '-DESPHOME_LOG_LEVEL=5', '-fsanitize=address,undefined', '-fno-sanitize=vptr',
               '-fno-sanitize-recover=all', *include]
        cls.program = cls.work / 'harness'
        test_core.run(*cxx, '-Wall', '-Wextra', '-Wno-unused-parameter', '-Werror', '-fno-exceptions', '-c',
                      COMPONENT / 'sesame.cpp', '-o', cls.work / 'sesame.o')
        test_core.run(*cxx, '-w', '-ffunction-sections', '-Wl,--gc-sections', HERE / 'harness.cpp', cls.work / 'sesame.o', *(src / 'esphome' / s for s in SOURCES),
                      COMPONENT / 'psa_crypt.cpp', *sorted(test_core.prepare_core.OUTPUT.glob('upstream_*.cpp')), library,
                      '-o', cls.program)

    def setUp(self):
        node = self.node = Process(self.program)
        # Also fails the test on a sanitizer or leak report.
        self.addCleanup(lambda: self.assertEqual(node.close(), 0))

    def do(self, command):
        return self.node(command)[1]

    def feed(self, packets):
        return [line for packet in packets for line in self.do('rx ' + packet.hex())]

    def subscribe(self):
        self.do('connect')
        self.assertEqual(self.do('discover'), ['register 12 if 5'])
        self.assertEqual(self.do('registered'), ['descr 13 0100 type 2', 'cache_clean'])

    def login(self, nonce=b'abcd', init=True):
        if init:
            self.assertEqual(self.do('init ' + KEY), ['connection 0'])
        self.subscribe()
        peer = PythonLock(nonce)
        self.assertEqual(tx(self.feed(peer.initial())), [b'\x03\x02' + peer.session[:4]])
        self.assertEqual(self.do('written 13 0'), [])
        self.assertEqual(self.feed(peer.login_response()), ['connection 1'])
        return peer

    def assert_dropped(self, lines):
        self.assertIn('close', lines)
        self.assertEqual(self.do('query'), ['node 1 client 1 state 0'])

    # Setup

    def test_bad_secret_fails_component(self):
        self.assertIn('failed', self.do('init abcd'))

    def test_secret_is_never_logged(self):
        peer = self.login()
        self.feed(peer.status())
        self.do('lock')
        self.do('dump')
        logs = ' '.join(self.do('logs')).lower()
        self.assertIn('session state active', logs)
        self.assertNotIn(KEY, logs)
        self.assertNotIn(peer.session.hex(), logs)

    def test_sensors_are_optional(self):
        self.assertEqual(self.do(f'init {KEY} nosensors'), [])
        self.subscribe()
        peer = PythonLock(b'abcd')
        self.feed(peer.initial() + peer.login_response())
        self.assertEqual(self.feed(peer.status()), [f'lock {LOCKED}'])
        self.assertEqual(self.do('disconnected'), ['cache_clean', f'lock {UNKNOWN}'])

    # Subscription

    def test_established_only_after_registration(self):
        self.do('init ' + KEY)
        self.do('connect')
        self.do('discover')
        self.assertEqual(self.do('query'), ['node 5 client 6 state 0'])
        self.do('registered')
        self.assertEqual(self.do('query'), ['node 6 client 6 state 0'])

    def test_incomplete_gatt_table_drops_link(self):
        self.do('init ' + KEY)
        for table in ('-', 's', 'sr', 'st', 'str'):
            with self.subTest(table):
                self.do('table ' + table)
                self.do('connect')
                self.assert_dropped(self.do('discover'))
                self.do('closed')

    def test_registration_errors_drop_link(self):
        self.do('init ' + KEY)
        self.do('fail register')
        self.do('connect')
        self.assert_dropped(self.do('discover'))
        self.do('closed')
        self.do('connect')
        self.do('discover')
        self.assert_dropped(self.do('registered bad'))

    def test_cccd_error_drops_link(self):
        self.do('init ' + KEY)
        self.subscribe()
        self.assertEqual(self.do('written 99 3'), [])  # another node's descriptor
        self.assert_dropped(self.do('written 13 3'))

    def test_discovery_timeout_drops_link(self):
        self.do('init ' + KEY)
        self.do('connect')
        self.assertEqual(self.do('advance 9000'), [])
        self.assert_dropped(self.do('advance 2000'))
        self.assertNotIn('register 12 if 5', self.do('discover'))

    def test_login_timeout_drops_link(self):
        self.do('init ' + KEY)
        self.subscribe()
        self.assertEqual(self.do('advance 9000'), [])
        self.assert_dropped(self.do('advance 2000'))

    def test_missing_first_status_drops_link(self):
        self.do('init ' + KEY)
        self.subscribe()
        self.do('advance 9000')
        peer = PythonLock(b'abcd')
        self.feed(peer.initial() + peer.login_response())
        self.assertEqual(self.do('advance 9000'), [])  # the login's time does not count
        lines = self.do('advance 2000')
        self.assertIn('connection 0', lines)
        self.assert_dropped(lines)

    def test_failed_login_drops_link(self):
        self.do('init ' + KEY)
        self.subscribe()
        peer = PythonLock(b'abcd')
        self.feed(peer.initial())
        lines = self.feed(peer.login_response(result=4))
        self.assertNotIn('connection 1', lines)
        self.assert_dropped(lines)

    # State

    def test_status_is_published(self):
        peer = self.login()
        self.assertEqual(self.do('query'), ['node 6 client 6 state 0'])
        self.assertEqual(sorted(self.feed(peer.status())),
                         sorted([f'lock {LOCKED}', 'pct 100', 'voltage 5.85', 'critical 0']))
        self.assertIn(f'lock {UNLOCKED}', self.feed(peer.status(locked=False)))
        self.assertIn('critical 1', self.feed(peer.status(critical=True)))
        self.assertEqual(self.do('advance 60000'), [])

    def test_mechanical_readings_follow_status_and_disconnect(self):
        self.do('mechanical')
        peer = self.login()
        body = b'\x08\x51' + (2925).to_bytes(2, 'little')
        body += (1234).to_bytes(2, 'little') + (-345).to_bytes(2, 'little', signed=True)
        readings = self.feed(peer.encrypt(body + b'\x1b'))  # stopped, critical, locked, clutch failed
        for reading in ('position -345', 'target 1234', 'stopped 1', 'clutch 1', f'lock {JAMMED}'):
            self.assertIn(reading, readings)
        readings = self.feed(peer.status(locked=False))
        for reading in ('position 0', 'target 0', 'stopped 0', 'clutch 0', f'lock {UNLOCKED}'):
            self.assertIn(reading, readings)
        readings = self.do('disconnected')
        for reading in ('position nan', 'target nan', 'stopped none', 'clutch none'):
            self.assertIn(reading, readings)

    def test_critical_fault_is_jammed(self):
        peer = self.login()
        packet = peer.encrypt(b'\x08\x51' + (2925).to_bytes(2, 'little') + bytes(4) + bytes([0x08]))
        self.assertIn(f'lock {JAMMED}', self.feed(packet))

    def test_plaintext_status_is_not_trusted(self):
        peer = self.login()
        body = b'\x08\x51' + (2925).to_bytes(2, 'little') + bytes(4) + bytes([2])
        self.assertEqual(self.feed(peer.fragments(body, 1)), [])
        self.assertIn(f'lock {LOCKED}', self.feed(peer.status()))

    def test_plaintext_login_is_not_trusted(self):
        self.do('init ' + KEY)
        self.subscribe()
        peer = PythonLock(b'abcd')
        forged = peer.fragments(bytes([7, 2, 0]) + bytes(4), 1)
        self.assertEqual(self.feed(forged), [])
        self.feed(peer.initial())
        self.assertEqual(self.feed(forged), [])
        self.assertEqual(self.do('lock'), [])
        self.assertEqual(self.feed(peer.login_response()), ['connection 1'])

    def test_other_and_empty_notifications_are_ignored(self):
        peer = self.login()
        packet = peer.status()[0].hex()
        self.assertEqual(self.do(f'rx {packet} 20'), [])
        self.assertEqual(self.do('rx 05'), [])
        self.assertIn(f'lock {LOCKED}', self.do('rx ' + packet))

    def test_corrupt_notification_drops_link(self):
        peer = self.login()
        self.feed(peer.status())
        packet = peer.status(locked=False)[0]
        lines = self.do('rx ' + (packet[:-1] + bytes([packet[-1] ^ 1])).hex())
        self.assertNotIn(f'lock {UNLOCKED}', lines)
        self.assertIn(f'lock {UNKNOWN}', lines)
        self.assert_dropped(lines)

    # Commands

    def test_custom_tag_is_sent_without_history_reads_or_logging(self):
        tag = '玄関-bridge'
        self.do('tag ' + tag)
        peer = self.login()
        self.feed(peer.status())
        for verb, code in [('unlock', 0x53), ('lock', 0x52)]:
            self.assertEqual(peer.decrypt(tx(self.do(verb))), bytes([code, len(tag.encode())]) + tag.encode())
            self.feed(peer.status(locked=verb == 'lock'))
            self.assertEqual(self.do('advance 60000'), [])
        self.do('dump')
        self.assertNotIn(tag, ' '.join(self.do('logs')))

    def test_commands_wait_for_confirmation(self):
        self.check_commands(self.login())

    def test_pro_commands(self):
        self.do(f'init {KEY} pro')
        self.check_commands(self.login(init=False))

    def test_standard_commands(self):
        self.do(f'init {KEY} standard')
        self.check_commands(self.login(init=False))

    def check_commands(self, peer):
        self.assertIn('voltage 5.85', self.feed(peer.status(locked=False)))
        for verb, code, locked, state in (('lock', 0x52, True, LOCKED), ('unlock', 0x53, False, UNLOCKED)):
            lines = self.do(verb)
            self.assertEqual(peer.decrypt(tx(lines)), bytes([code, 7]) + b'ESPHome')
            self.assertEqual(len(lines), len(tx(lines)))  # nothing published
            self.assertEqual(self.do('written 10 0'), [])
            self.assertIn(f'lock {state}', self.feed(peer.status(locked=locked)))

    def test_unconfirmed_command_drops_link_without_replay(self):
        peer = self.login()
        self.feed(peer.status())
        self.do('unlock')
        self.assertNotIn('close', self.do('advance 6000'))
        self.feed(peer.status())  # still turning
        self.do('unlock')  # does not extend the deadline
        lines = self.do('advance 6000')
        self.assertIn(f'lock {UNKNOWN}', lines)
        self.assert_dropped(lines)
        self.do('closed')
        peer = self.login(b'wxyz', init=False)
        self.assertEqual(tx(self.feed(peer.status())), [])
        self.assertEqual(self.do('advance 60000'), [])

    def test_reversal_waits_for_fresh_confirmation(self):
        peer = self.login()
        self.feed(peer.status())
        self.do('unlock')
        self.do('advance 6000')
        self.do('lock')  # last reported state, but unlock is in flight
        self.feed(peer.status(locked=False))
        self.assertNotIn('close', self.do('advance 6000'))
        self.assert_dropped(self.do('advance 5000'))

    def test_answered_commands_keep_link(self):
        peer = self.login()
        fault = b'\x08\x51' + (2925).to_bytes(2, 'little') + bytes(4) + bytes([0x08])
        self.feed(peer.status())
        self.do('lock')  # already locked, so the lock has nothing to report
        self.assertEqual(self.do('advance 60000'), [])
        for answer in (lambda: peer.status(locked=False), lambda: peer.encrypt(fault)):
            self.do('unlock')
            self.feed(answer())
            self.assertEqual(self.do('advance 60000'), [])
            self.feed(peer.status())

    def test_command_from_automation_sees_new_state(self):
        for sensor in ('pct', 'voltage', 'critical', 'lock'):
            with self.subTest(sensor):
                self.setUp()
                peer = self.login()
                self.do(f'automate {sensor} ok')  # unlocks when the status arrives
                self.assertEqual(len(tx(self.feed(peer.status(locked=False)))), 1)
                self.assertEqual(self.do('advance 60000'), [])

    def test_only_lock_and_unlock(self):
        self.login()
        for command in ('open', 'state 0', 'state 3', 'state 4', 'state 7'):
            self.assertEqual(self.do(command), [], command)

    def test_commands_without_session_are_not_replayed(self):
        self.do('init ' + KEY)
        self.assertEqual(self.do('lock'), [])
        self.subscribe()
        self.assertEqual(self.do('lock'), [])
        peer = PythonLock(b'abcd')
        self.feed(peer.initial())
        self.assertEqual(self.do('unlock'), [])
        self.assertEqual(self.feed(peer.login_response()), ['connection 1'])
        self.assertEqual(self.do('advance 1000'), [])

    def test_failed_write_drops_link_without_replay(self):
        self.login()
        self.do('fail write')
        self.assertEqual(self.do('lock'), [])
        self.assertEqual(self.do('lock'), [])  # not sent on the broken session
        self.assert_dropped(self.do('advance 0'))
        self.do('closed')
        self.login(b'wxyz', init=False)
        self.assertEqual(self.do('advance 1000'), [])

    def test_async_write_error_drops_link(self):
        self.login()
        self.do('lock')
        self.assertEqual(self.do('written 99 85'), [])
        self.assertEqual(self.do('written 10 ' + CONGESTED), [])  # Bluedroid: sent, channel now full
        self.assert_dropped(self.do('written 10 85'))

    def test_failed_command_from_automation_leaves_state_unknown(self):
        for sensor in ('pct', 'voltage', 'critical', 'lock', 'connection'):
            with self.subTest(sensor):
                self.setUp()
                self.do('init ' + KEY)
                self.subscribe()
                peer = PythonLock(b'abcd')
                self.feed(peer.initial())
                self.do('automate ' + sensor)  # its next update sends a command that fails
                lines = self.feed(peer.login_response() + peer.status()) + self.do('advance 0')
                self.assert_dropped(lines)
                for name in ('pct', 'voltage', 'critical', 'lock', 'connection'):
                    values = [line.split()[1] for line in lines if line.startswith(name + ' ')]
                    self.assertIn(values[-1:], ([], ['nan'], ['none'], ['0']), lines)

    # Disconnects

    def test_disconnect_resets_and_reconnects(self):
        peer = self.login()
        self.feed(peer.status())
        lines = self.do('disconnected')
        self.assertEqual(sorted(lines), sorted(
            ['cache_clean', 'connection 0', f'lock {UNKNOWN}', 'pct nan', 'voltage nan', 'critical none']))
        self.assertEqual(self.do('lock'), [])
        self.assertEqual(self.feed(peer.status()), [])
        self.assertEqual(self.do('closed'), ['cache_clean'])
        peer = self.login(b'wxyz', init=False)
        self.assertIn(f'lock {UNLOCKED}', self.feed(peer.status(locked=False)))

    def test_local_disconnect_blocks_commands_at_once(self):
        peer = self.login()
        self.feed(peer.status())
        self.assertEqual(self.do('local_disconnect'), ['close'])
        self.assertEqual(self.do('unlock'), [])
        self.assertIn('connection 0', self.do('closed'))

    def test_link_lost_without_events_resets(self):
        for command in ('ble_disable', 'local_disconnect'):  # the second runs into the client's 10 s timeout
            with self.subTest(command):
                self.setUp()
                peer = self.login()
                self.feed(peer.status())
                self.do(command)
                lines = self.do('advance 11000')
                self.assertIn('connection 0', lines)
                self.assertIn(f'lock {UNKNOWN}', lines)

    def test_late_registration_event_is_ignored(self):
        self.do('init ' + KEY)
        self.do('connect')
        self.do('discover')
        self.do('disconnected')
        self.do('registered')
        self.assertEqual(self.do('query'), ['node 1 client 1 state 0'])

    # Reconnect backoff

    def fail_session(self):
        self.subscribe()
        self.assert_dropped(self.do('advance 11000'))
        self.do('closed')

    def reconnects(self):
        return self.do('advertise') == ['found 1']

    def start_backoff(self):
        self.do('init ' + KEY)
        self.do('backoff')
        for _ in range(3):
            self.assertTrue(self.reconnects())
            self.fail_session()
        self.assertFalse(self.reconnects())

    def test_repeated_failures_pause_reconnects_up_to_a_cap(self):
        self.start_backoff()
        for seconds in (10, 20, 40, 80, 160, 160, 160):
            self.do(f'advance {seconds * 1000 - 1000}')
            self.assertFalse(self.reconnects(), seconds)
            self.do('advance 2000')
            self.assertTrue(self.reconnects(), seconds)
            self.fail_session()

    def test_status_ends_backoff(self):
        self.start_backoff()
        peer = self.login(init=False)  # connected by hand during the pause
        self.feed(peer.status())
        self.do('disconnected')
        self.do('closed')
        for _ in range(3):
            self.assertTrue(self.reconnects())
            self.fail_session()
        self.do('advance 11000')  # back to the shortest pause
        self.assertTrue(self.reconnects())

    def test_lock_hanging_up_before_status_counts_as_failure(self):
        self.do('init ' + KEY)
        self.do('backoff')
        for _ in range(3):
            self.assertTrue(self.reconnects())
            self.subscribe()
            self.do('disconnected')
            self.do('closed')
        self.assertFalse(self.reconnects())

    def test_disconnect_during_discovery_counts_once(self):
        self.do('init ' + KEY)
        self.do('backoff')
        for _ in range(3):
            self.assertTrue(self.reconnects())
            self.do('connect')  # OPEN, no SEARCH_CMPL yet
            self.do('disconnected')
            self.do('closed')
        self.assertFalse(self.reconnects())
        self.do('advance 11000')
        self.assertTrue(self.reconnects())

    def test_failed_discovery_counts_as_failure(self):
        self.do('init ' + KEY)
        self.do('backoff')
        self.do('table -')
        for _ in range(3):
            self.assertTrue(self.reconnects())
            self.do('connect')
            self.assert_dropped(self.do('discover'))
            self.do('closed')
        self.assertFalse(self.reconnects())

    def test_dropped_links_after_status_do_not_pause(self):
        self.do('init ' + KEY)
        self.do('backoff')
        for _ in range(5):
            self.feed(self.login(init=False).status())
            self.do('disconnected')
            self.do('closed')
            self.assertTrue(self.reconnects())

    def test_backoff_leaves_disabled_client_disabled(self):
        self.start_backoff()
        self.do('enable 0')
        self.do('advance 200000')
        self.assertFalse(self.reconnects())
        self.do('enable 1')
        self.assertTrue(self.reconnects())

    def test_disabling_client_is_not_a_failure(self):
        self.do('init ' + KEY)
        self.do('backoff')
        for _ in range(4):
            self.subscribe()
            self.do('enable 0')
            self.do('closed')
            self.do('enable 1')
            self.assertTrue(self.reconnects())

    def test_without_backoff_auto_connect_is_untouched(self):
        self.do('init ' + KEY)
        for auto_connect in (True, False):
            self.do(f'auto_connect {int(auto_connect)}')
            for _ in range(4):
                self.fail_session()
                self.assertEqual(self.reconnects(), auto_connect)
            self.do('advance 200000')
            self.assertEqual(self.reconnects(), auto_connect)

    # History

    def history(self, peer, kind, tag=b'', timestamp=1700000000, record=1):
        header = b'\x07\x04\x00' + record.to_bytes(4, 'little') + bytes([kind])
        return self.feed(peer.encrypt(header + timestamp.to_bytes(4, 'little') + bytes(7) + tag))

    def request(self, peer, locked=True):
        self.assertEqual(tx(self.feed(peer.status(locked=locked))), [])
        packets = tx(self.do('advance 1500'))
        self.assertTrue(packets, 'missing history request')
        self.assertEqual(peer.decrypt(packets), b'\x04\x00')

    def test_history_is_one_record_per_change_not_command_confirmation(self):
        self.do('history')
        peer = self.login()
        self.assertEqual(self.do('advance 1500'), [])
        self.request(peer)
        self.assertEqual(self.do('advance 2000'), [])
        self.do('unlock')
        self.assertCountEqual(self.history(peer, 2, b'\x07ESPHome'),
                              ['operation unlock', 'source BLE', 'tag ESPHome', 'time 1700000000'])
        self.assertEqual(self.do('advance 2000'), [])
        self.assert_dropped(self.do('advance 9000'))

    def test_history_sources_and_missing_tag(self):
        self.do('history')
        peer = self.login()
        for i, (kind, tag, action, source, value) in enumerate([
                (1, b'\x06bridge', 'lock', 'BLE', 'bridge'),
                (8, b'', 'unlock', 'manual', ''),
                (1, b'\x1fX', 'lock', 'WM2', 'X'),
                (2, b'\x3dY', 'unlock', 'web', 'Y'),
                (6, b'', 'lock', 'auto-lock', ''),
                (2, bytes([0, 1]) + bytes(16), 'unlock', 'fingerprint', '0' * 32),
                (10, b'', 'locked', 'motor', ''),
                (2, bytes([0, 250]) + bytes(16), 'unlock', 'unknown', '0' * 32),
                (1, bytes(18), 'lock', 'BLE', ''),
        ]):
            self.request(peer, i % 2 == 0)
            self.assertCountEqual(self.history(peer, kind, tag, record=i),
                                  [f'operation {action}', f'source {source}', f'tag {value}', 'time 1700000000'])
        self.do('dump')
        self.assertNotIn('bridge', ' '.join(self.do('logs')))

    def test_history_ignores_unsolicited_empty_and_stale_records(self):
        self.do('history')
        peer = self.login()
        self.assertEqual(self.history(peer, 1), [])
        self.request(peer)
        self.assertIn('source manual', self.history(peer, 7))
        for i, response in enumerate([lambda: self.history(peer, 7),
                                      lambda: self.history(peer, 8, timestamp=1600000000),
                                      lambda: self.feed(peer.encrypt(b'\x07\x04\x05')),
                                      lambda: self.feed(peer.encrypt(b'\x07\x04\x00'))]):
            self.request(peer, bool(i % 2))
            self.assertEqual(response(), [])
            self.assertEqual(self.do('advance 60000'), [])

    def test_history_no_polling_or_retry_and_reconnect_resets_wait(self):
        self.do('history time')
        peer = self.login()
        self.request(peer)
        self.feed(peer.status(locked=False))
        self.assertEqual(self.do('advance 2000'), [])
        self.assertEqual(self.do('advance 60000'), [])
        self.do('disconnected')
        self.do('closed')
        peer = self.login(b'wxyz', init=False)
        self.request(peer)
        self.assertEqual(self.history(peer, 8), ['time 1700000000'])
        self.feed(peer.status())
        self.assertEqual(self.do('advance 60000'), [])

    def test_history_rejects_controls_and_never_exposes_bytes_beyond_tag(self):
        self.do('history')
        peer = self.login()
        self.request(peer)
        self.assertIn('tag ', self.history(peer, 1, b'\x05a\nbcd'))
        # The core may already have trimmed the decoded tag to the single available byte.
        for i in range(1, 9):
            self.request(peer, i % 2 == 0)
            lines = self.history(peer, 1, b'\x1da', record=i + 1)
            tags = [line for line in lines if line.startswith('tag ')]
            self.assertIn(tags, (['tag '], ['tag a']))
            self.assertIn('source BLE', lines)

    def test_manual_record_is_not_attributed_to_padded_tag(self):
        self.do('history')
        peer = self.login()
        self.request(peer)
        lines = self.history(peer, 7, bytes(18))
        self.assertIn('source manual', lines)
        self.assertIn('tag ', lines)

    def test_history_coalesces_changes_and_defers_to_commands(self):
        self.do('history')
        peer = self.login()
        self.feed(peer.status())
        self.assertEqual(peer.decrypt(tx(self.do('unlock'))), b'\x53\x07ESPHome')
        self.assertEqual(self.do('advance 1500'), [])
        self.feed(peer.status(locked=False))
        self.assertEqual(self.do('advance 900'), [])
        self.request(peer)
        self.assertIn('source manual', self.history(peer, 7))
        self.assertEqual(self.do('advance 60000'), [])

    def test_history_failed_write_drops_link(self):
        self.do('history')
        peer = self.login()
        self.feed(peer.status())
        self.do('fail write')
        self.assert_dropped(self.do('advance 1500'))

    # Diagnostics

    def test_last_error_does_not_enable_history_or_replay_commands(self):
        self.do('errors')
        peer = self.login()
        self.feed(peer.status())
        self.assertEqual(self.do('advance 60000'), [])
        self.do('unlock')
        lines = self.do('advance 11000')
        self.assertIn('error command not confirmed', lines)
        self.assert_dropped(lines)
        self.assertNotIn('error command not confirmed', self.do('closed'))
        peer = self.login(b'wxyz', init=False)
        self.feed(peer.status())
        self.assertEqual(self.do('advance 60000'), [])

    def test_connection_uptime(self):
        self.do('diagnostics')
        self.do('init ' + KEY)
        self.subscribe()
        peer = PythonLock(b'abcd')
        self.feed(peer.initial())
        self.assertIn('uptime 0', self.feed(peer.login_response()))
        self.feed(peer.status())
        self.assertEqual(self.do('advance 59000'), [])
        self.assertEqual(self.do('advance 2000'), ['uptime 60'])
        self.assertEqual(self.do('advance 58000'), [])  # late updates do not add up
        self.assertEqual(self.do('advance 2000'), ['uptime 120'])
        self.assertIn('uptime nan', self.do('disconnected'))
        self.do('closed')
        self.assertEqual(self.do('advance 200000'), [])

    def test_reconnect_count(self):
        self.do('diagnostics')
        self.assertIn('reconnects 0', self.do('init ' + KEY))
        for count in range(3):
            self.subscribe()
            peer = PythonLock(b'abcd')
            self.assertFalse([x for x in self.feed(peer.initial()) if x.startswith('reconnects')])
            lines = self.feed(peer.login_response())
            self.assertEqual([x for x in lines if x.startswith('reconnects')], [f'reconnects {count}'] if count else [])
            self.do('disconnected')
            self.do('closed')
            self.fail_session()  # no login, not counted


if __name__ == '__main__':
    unittest.main()
