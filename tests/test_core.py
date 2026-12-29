"""Host tests for the generated core and its PSA adapter.

The client under test links ESP-IDF's own TF-PSA-Crypto sources (software build,
ASan/UBSan). It runs as a separate process against two independent locks: the
upstream server on mbedTLS 3.6, and a Python lock on OpenSSL.
Needs an ESP-IDF 6 tree: $IDF_PATH or ESPHome's download.
"""
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

from cryptography.hazmat.primitives.ciphers.aead import AESCCM
from cryptography.hazmat.primitives.ciphers.algorithms import AES
from cryptography.hazmat.primitives.cmac import CMAC

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import prepare_core  # noqa: E402

COMPONENT = ROOT / 'components' / 'sesame'
KEY = '000102030405060708090a0b0c0d0e0f'
US = 16  # sesame_5_us
OK, INVALID_STATE, INVALID_PACKET, CRYPT_FAILURE, TRANSPORT_FAILURE, AUTH_FAILURE, UNSUPPORTED = range(7)


def find_idf():
    candidates = [Path(os.environ['IDF_PATH'])] if 'IDF_PATH' in os.environ else []
    candidates += sorted((Path.home() / '.cache/esphome/idf/frameworks').glob('6.*'), reverse=True)
    return next((p for p in candidates if (p / 'components/mbedtls/mbedtls/tf-psa-crypto').is_dir()), None)


IDF = find_idf()


def run(*command):
    result = subprocess.run([str(c) for c in command], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    if result.returncode:
        raise RuntimeError(f'{command}\n{result.stdout[-6000:]}')


def cmake_library(source, build, target, flags=''):
    run('cmake', '-S', source, '-B', build, '-DENABLE_PROGRAMS=OFF', '-DENABLE_TESTING=OFF', '-DGEN_FILES=OFF',
        '-DTF_PSA_CRYPTO_FATAL_WARNINGS=OFF', '-DMBEDTLS_FATAL_WARNINGS=OFF', '-DCMAKE_BUILD_TYPE=Release',
        f'-DCMAKE_C_FLAGS={flags}')
    run('cmake', '--build', build, '-j', os.cpu_count(), '--target', target)
    return next(build.rglob(f'lib{target}.a'))


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.output = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.output)
        self.sources = UPSTREAM

    def test_submodule_revision(self):
        self.assertEqual(prepare_core.submodule_revision(), prepare_core.LOCK['revision'])
        with self.assertRaisesRegex(prepare_core.PrepareError, 'submodule'):
            prepare_core.submodule_revision(self.output)

    def test_generation_matches_lock(self):
        for path, content in self.sources.items():
            (self.output / 'src' / path).parent.mkdir(parents=True, exist_ok=True)
            (self.output / 'src' / path).write_bytes(content)
        written = prepare_core.prepare(self.output / 'out', self.output / 'src')
        self.assertEqual(len(written), len(prepare_core.LOCK['files']) + 1)
        self.assertEqual(prepare_core.stale(self.output / 'out'), [])
        self.assertEqual(prepare_core.prepare(self.output / 'out', '/nonexistent'), [])
        (self.output / 'out' / written[0]).write_text('edited')
        self.assertEqual(prepare_core.stale(self.output / 'out'), [written[0]])

    def test_changed_upstream_is_rejected(self):
        path = next(iter(prepare_core.LOCK['files']))
        with self.assertRaisesRegex(prepare_core.PrepareError, 'upstream sha256'):
            prepare_core.generate(self.sources | {path: self.sources[path] + b'\n'})

    def test_license_is_upstream(self):
        name = 'LICENSE.libsesame3bt-core'
        self.assertFalse((COMPONENT / name).exists())
        self.assertEqual(prepare_core.pinned(self.sources)[name], self.sources['LICENSE.txt'])
        updated = self.sources['LICENSE.txt'] + b'\n'
        self.assertEqual(prepare_core.pinned(self.sources | {'LICENSE.txt': updated})[name], updated)

    def test_no_legacy_crypto(self):
        for path in list(prepare_core.OUTPUT.glob('upstream_*')) + list(COMPONENT.glob('psa_crypt.*')):
            self.assertNotIn('mbedtls', path.read_text().lower(), path.name)


class Process:
    def __init__(self, path):
        self.process = subprocess.Popen([path], stdin=subprocess.PIPE, stdout=subprocess.PIPE, text=True)

    def reply(self):
        lines = []
        while True:
            line = self.process.stdout.readline()
            if not line:
                raise RuntimeError(f'process died: {self.process.wait()}')
            if line.startswith('rc '):
                return int(line[3:]), lines
            lines.append(line.rstrip('\n'))

    def __call__(self, command):
        self.process.stdin.write(command + '\n')
        self.process.stdin.flush()
        return self.reply()

    def close(self):
        self.process.stdin.close()
        code = self.process.wait()
        self.process.stdout.close()
        return code


class PythonLock:
    """The lock side of OS3, written from the wire format on OpenSSL."""

    def __init__(self, nonce, key=KEY):
        self.nonce = nonce
        mac = CMAC(AES(bytes.fromhex(key)))
        mac.update(nonce)
        self.session = mac.finalize()
        self.ccm = AESCCM(self.session, tag_length=4)
        self.sent = self.received = 0

    def iv(self, count):
        return count.to_bytes(5, 'little') + bytes(4) + self.nonce

    @staticmethod
    def fragments(data, kind):
        chunks = [data[i:i + 19] for i in range(0, len(data), 19)]
        return [bytes([(i == 0) | (kind if i == len(chunks) - 1 else 0) << 1]) + c for i, c in enumerate(chunks)]

    def initial(self):
        return self.fragments(b'\x08\x0e' + self.nonce, 1)

    def encrypt(self, plain):
        data = self.ccm.encrypt(self.iv(self.sent), plain, b'\0')
        self.sent += 1
        return self.fragments(data, 2)

    def login_response(self, result=0):
        return self.encrypt(bytes([7, 2, result]) + bytes(4))

    def status(self, locked=True, critical=False):
        flags = (2 if locked else 4) | (0x20 if critical else 0)
        return self.encrypt(b'\x08\x51' + (2925).to_bytes(2, 'little') + bytes(4) + bytes([flags]))

    def decrypt(self, packets):
        data = self.ccm.decrypt(self.iv(self.received), b''.join(p[1:] for p in packets), b'\0')
        self.received += 1
        return data


def tx(lines, instance=0):
    prefix = f'{instance} tx '
    return [bytes.fromhex(line[len(prefix):]) for line in lines if line.startswith(prefix)]


@unittest.skipUnless(IDF, 'no ESP-IDF 6 tree')
class CoreTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.work = Path(tempfile.mkdtemp(prefix='sesame-host-'))
        cls.addClassCleanup(shutil.rmtree, cls.work)
        psa = IDF / 'components/mbedtls/mbedtls/tf-psa-crypto'
        legacy = IDF / 'components/openthread/openthread/third_party/mbedtls/repo'
        # IDF moved these two headers into its port directory.
        shim = cls.work / 'shim'
        (shim / 'mbedtls').mkdir(parents=True)
        for name in ('bignum', 'ecp'):
            (shim / 'mbedtls' / f'{name}.h').write_text(f'#include "mbedtls/private/{name}.h"\n')
        psa_library = cmake_library(psa, cls.work / 'psa', 'tfpsacrypto', f'-idirafter {shim}')
        legacy_library = cmake_library(legacy, cls.work / 'legacy', 'mbedcrypto')

        include = ['-I', prepare_core.OUTPUT, '-I', COMPONENT, '-I', psa / 'include', '-I', psa / 'drivers/builtin/include', '-I', cls.work / 'psa/include']
        cxx = ['g++', '-std=gnu++20', '-g', '-fsanitize=address,undefined', '-fno-sanitize-recover=all']
        strict = ['-Wall', '-Wextra', '-Werror', '-fno-exceptions']
        cls.client = cls.work / 'client'
        run(*cxx, *strict, *include, '-c', COMPONENT / 'psa_crypt.cpp', '-o', cls.work / 'psa_crypt.o')
        run(*cxx, *include, ROOT / 'tests/core/client.cpp', cls.work / 'psa_crypt.o',
            *sorted(prepare_core.OUTPUT.glob('upstream_*.cpp')), psa_library, '-o', cls.client)
        # ESPHome includes every component header from main.cpp.
        for header in [*prepare_core.OUTPUT.glob('upstream_*.h'), COMPONENT / 'psa_crypt.h', COMPONENT / 'sesame_core.h']:
            run('g++', '-std=gnu++20', '-fsyntax-only', '-x', 'c++', *include, header)

        upstream = cls.work / 'upstream'
        for path, content in UPSTREAM.items():
            (upstream / path).parent.mkdir(parents=True, exist_ok=True)
            (upstream / path).write_bytes(content)
        core = upstream / 'lib/libsesame3bt-core'
        # GCC 15 also matches tuple's allocator constructor for {}. Disambiguate
        # the idle session ID only in the disposable server, never the firmware.
        server = core / 'ServerCoreImpl.cpp'
        source = server.read_bytes()
        idle = b'return {{}, result_t::success};'
        if source.count(idle) != 1:
            raise RuntimeError('Review the GCC 15 test peer workaround after the core update')
        server.write_bytes(source.replace(idle, b'return {std::nullopt, result_t::success};'))
        (shim / 'esp_timer.h').write_text('#include <cstdint>\ninline int64_t esp_timer_get_time() { return 0; }\n')
        cls.peer = cls.work / 'peer'
        run('g++', '-std=gnu++20', '-w', '-DESP32', '-include', 'cstdint', '-include', 'vector', '-I', core,
            '-I', core / 'include', '-I', legacy / 'include', '-idirafter', shim, ROOT / 'tests/core/peer.cpp',
            *sorted(core.glob('*.cpp')), legacy_library, '-o', cls.peer)

    def start(self, instance=0, key=KEY, client=None):
        if client is None:
            client = Process(self.client)
            # Also fails the test on a sanitizer or leak report.
            self.addCleanup(lambda: self.assertEqual(client.close(), 0))
        self.assertEqual(client(f'{instance} begin {US}')[0], OK)
        self.assertEqual(client(f'{instance} key {key}')[0], OK)
        return client

    def feed(self, client, packets, instance=0):
        lines, rc = [], OK
        for packet in packets:
            rc, more = client(f'{instance} rx {packet.hex()}')
            lines += more
        return rc, lines

    def login(self, client, lock, instance=0):
        rc, lines = self.feed(client, lock.initial(), instance)
        self.assertEqual(rc, OK)
        self.assertEqual(tx(lines, instance), [b'\x03\x02' + lock.session[:4]])
        rc, lines = self.feed(client, lock.login_response(), instance)
        self.assertEqual((rc, lines), (OK, [f'{instance} state 2']))

    # Upstream peer

    def exchange(self, client, peer, lines):
        """Relay both ways until quiet; return everything that was not traffic."""
        events, queue = [], [('peer', line) for line in lines]
        while queue:
            origin, line = queue.pop(0)
            if origin == 'peer' and line.startswith('tx '):
                rc, more = client('0 rx ' + line[3:])
                self.assertEqual(rc, OK)
                queue += [('client', m) for m in more]
            elif origin == 'client' and line.startswith('0 tx '):
                rc, more = peer('rx ' + line[5:])
                self.assertEqual(rc, OK)
                queue += [('peer', m) for m in more]
            else:
                events.append(line)
        return events

    def start_peer(self, key=KEY):
        peer = Process(self.peer)
        self.addCleanup(peer.close)
        self.assertEqual(peer.reply()[0], OK)
        peer(f'key {key}')
        return peer

    def test_upstream_server_session(self):
        client, peer = self.start(), self.start_peer()
        for _ in range(2):  # second pass is a reconnect
            events = self.exchange(client, peer, peer('subscribe')[1])
            self.assertIn('login', events)
            self.assertIn('0 state 2', events)
            self.assertIn('0 status 100 5.85 100 -42', events)
            # Past 256 so the second counter byte is used in both directions.
            for i in range(260):
                verb, code = (('lock', 82), ('unlock', 83))[i % 2]
                rc, lines = client(f'0 {verb} ESPHome')
                self.assertEqual(rc, OK)
                packets = [line[5:] for line in lines]
                replies = []
                for packet in packets:
                    rc, more = peer('rx ' + packet)
                    self.assertEqual(rc, OK)
                    replies += more
                self.assertIn(f'command {code} ESPHome', self.exchange(client, peer, replies))
                locked = i % 2 == 0
                self.assertEqual(self.exchange(client, peer, peer(f'status {int(locked)}')[1]),
                                 [f'0 status {int(locked)}{int(not locked)}0 5.85 100 -42'])
            client('0 disconnect')
            peer('disconnect')

    def test_upstream_server_rejects_wrong_key(self):
        client, peer = self.start(key='ff' * 16), self.start_peer()
        _, lines = client('0 rx ' + peer('subscribe')[1][0][3:])
        self.assertEqual(peer('rx ' + lines[0][5:])[0], AUTH_FAILURE)

    # OpenSSL peer

    def test_command_bytes(self):
        client, lock = self.start(), PythonLock(bytes.fromhex('a1b2c3d4'))
        self.login(client, lock)
        for verb, code in (('lock', 0x52), ('unlock', 0x53)):
            rc, lines = client(f'0 {verb} ESPHome')
            self.assertEqual(rc, OK)
            self.assertEqual(lock.decrypt(tx(lines)), bytes([code, 7]) + b'ESPHome')
        rc, lines = client('0 lock ' + 'x' * 40)
        self.assertEqual([len(p) for p in tx(lines)], [20, 17])
        self.assertEqual(lock.decrypt(tx(lines)), b'\x52\x1d' + b'x' * 29)

    def test_tampered_status_is_dropped(self):
        client, lock = self.start(), PythonLock(b'abcd')
        self.login(client, lock)
        good = lock.status(critical=True)
        bad = [good[0][:-1] + bytes([good[0][-1] ^ 1])]
        self.assertEqual(self.feed(client, bad), (CRYPT_FAILURE, []))
        self.assertEqual(self.feed(client, good), (OK, ['0 status 101 5.85 100 0']))
        self.assertEqual(self.feed(client, good), (CRYPT_FAILURE, []))  # replay

    def test_no_command_without_session(self):
        client, lock = self.start(), PythonLock(b'abcd')
        self.assertEqual(client('0 lock x'), (INVALID_STATE, []))
        self.feed(client, lock.initial())
        self.assertEqual(client('0 lock x'), (INVALID_STATE, []))
        rc, lines = self.feed(client, lock.login_response(result=4))
        self.assertEqual((rc, lines), (AUTH_FAILURE, []))
        self.assertEqual(client('0 unlock x'), (INVALID_STATE, []))

    def test_disconnect_discards_session(self):
        client, old = self.start(), PythonLock(b'abcd')
        self.login(client, old)
        self.assertEqual(client('0 disconnect'), (OK, ['0 state 0']))
        self.assertEqual(client('0 lock x'), (INVALID_STATE, []))
        self.assertEqual(self.feed(client, old.status()), (INVALID_STATE, []))
        self.login(client, PythonLock(b'wxyz'))

    def test_write_failure_is_reported(self):
        client, lock = self.start(), PythonLock(b'abcd')
        self.login(client, lock)
        client('0 fail 1')
        self.assertEqual(client('0 lock x')[0], TRANSPORT_FAILURE)

    def test_keys_are_released(self):
        client = self.start()
        for i in range(100):
            self.login(client, PythonLock(i.to_bytes(4, 'little')))
            self.assertEqual(client('0 slots')[1], ['0 slots 1'])
            if i % 2:
                client('0 disconnect')
                self.assertEqual(client('0 slots')[1], ['0 slots 0'])
        self.login(client, PythonLock(b'last'))
        client('0 destroy')
        self.assertEqual(client('9 slots')[1], ['9 slots 0'])

    def test_instances_are_independent(self):
        client = self.start(1)
        self.start(2, 'ab' * 16, client)
        one, two = PythonLock(b'1111'), PythonLock(b'2222', 'ab' * 16)
        self.login(client, one, 1)
        self.login(client, two, 2)
        for _ in range(3):
            self.assertEqual(one.decrypt(tx(client('1 lock a')[1], 1)), b'\x52\x01a')
        self.assertEqual(two.decrypt(tx(client('2 unlock b')[1], 2)), b'\x53\x01b')
        client('1 disconnect')
        self.assertEqual(self.feed(client, two.status(), 2)[0], OK)

    def test_os2_is_unsupported(self):
        client = Process(self.client)
        self.addCleanup(client.close)
        self.assertEqual(client('0 begin 4')[0], UNSUPPORTED)


def setUpModule():
    global UPSTREAM
    prepare_core.prepare()
    UPSTREAM = prepare_core.fetch_archive()


if __name__ == '__main__':
    unittest.main()
