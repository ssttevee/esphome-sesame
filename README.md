# Sesame 5 US for ESPHome

An independent external component for the Sesame 5 US, not a fork of esphome-sesame3. ESPHome owns scanning, Bluetooth connections, Ethernet, the lock entity and the diagnostic entities. The protocol dependency is [libsesame3bt-core v0.50.0](https://github.com/homy-newfs8/libsesame3bt-core/tree/639f7f35f4a4f6cc37437daadf2b97e31ac52b00). No NimBLE wrapper, Arduino framework, PlatformIO overrides or user SDK flags.

## Minimal configuration

For an existing ESP-IDF node with a single BLE client, put the prepared `components/` directory and `minimal.yaml` next to your node YAML. Set `sesame_mac` and `sesame_secret` in `secrets.yaml`, then add:

```yaml
packages:
  desk_lock: !include minimal.yaml
```

ESPHome selects the only BLE client automatically. For multiple BLE clients, keep explicit IDs as in the full example. The native client requires a MAC address, not a UUID. This component does not patch or replace ESPHome's BLE configuration parser.

## Example node

`sesame-bt-proxy.yaml` targets an ESP32-S3 DevKitC-1 with 16 MB flash and W5500 Ethernet. It retains the existing `sesame-bt-proxy-poe` name and UART0 logging. Despite the hostname it is a dedicated lock client, not an ESPHome Bluetooth Proxy. The example exposes Sesame 5 Lock, Battery Level, Battery Voltage, Battery Critical and Connection. Only `sesame_5_us` is accepted. The four sensors are optional.

1. Use ESPHome 2026.12.2 and its default ESP-IDF framework. Run `python prepare_core.py` in this checkout before compiling. It imports the pinned client sources, verifies hashes against `core.lock.json`, and adapts them to PSA Crypto. Run `python prepare_core.py --check` to check the prepared tree offline. Keep the prepared `components/` beside the YAML. Do not point `external_components` at an unprepared Git checkout; the generated dependency files are intentionally untracked.
2. Merge `secrets.example.yaml` into your private `secrets.yaml`. Reuse the node's API key when migrating. For a new node generate a key with `openssl rand -base64 32`. Never use the lock key as the API key.
3. To convert a device UUID into `sesame_mac`, run `python address.py YOUR-DEVICE-UUID` in the ESPHome Python environment. This uses the OS3 mapping from the upstream core. It does not take a lock secret. Check the result against advertisements. Use the matching 32-hex-character lock key as `sesame_secret`.
4. `esphome compile sesame-bt-proxy.yaml` builds firmware. Treat generated files and firmware as private: they contain credentials. Back up the current configuration and arrange serial recovery before switching frameworks. The example uses encrypted API and OTA with the same node key. For migration from unencrypted OTA, prefer a serial first flash. Do not permanently enable plaintext fallback.
5. Start on a detached desk lock. Close other BLE clients, confirm a fresh connection, battery and physical state, then test one operation and its inverse. Verify reconnection without replaying a command before relying on the device.

## Developer checks

`python -m unittest discover -s tests` exercises the address helper and real ESPHome config validation. `python tests/build.py generate` checks generated C++ registrations. `python tests/build.py` compiles and links an S3 example using disposable secrets. Neither test command uploads firmware. The compatibility workflow runs these checks for the baseline, latest stable and prerelease channels; it does not exercise the radio or motor.
