"""Convert a Sesame OS3 device UUID to its advertised MAC. Not a lock key."""
import argparse
import uuid

parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('uuid', type=uuid.UUID)
args = parser.parse_args()
from cryptography.hazmat.primitives.cmac import CMAC
from cryptography.hazmat.primitives.ciphers.algorithms import AES

# libsesame3bt-core v0.50.0 ServerCore.cpp, uuid_to_ble_address.
mac = CMAC(AES(args.uuid.bytes))
mac.update(b'candy')
address = bytearray(mac.finalize()[:6][::-1])
address[0] |= 0xC0
print(address.hex(':').upper())
