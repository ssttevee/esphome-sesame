from pathlib import Path
import subprocess
import sys
import unittest


class AddressTest(unittest.TestCase):
    def test_address(self):
        # Independent OpenSSL-derived fixture; not a real lock.
        value = '00112233-4455-6677-8899-aabbccddeeff'
        result = subprocess.run([sys.executable, str(Path(__file__).parents[1]/'address.py'), value], capture_output=True, text=True)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.strip(), 'C9:3A:44:C9:6E:23')
