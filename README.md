# Sesame 5 US for ESPHome

An independent external component for the Sesame 5 US, not a fork of esphome-sesame3. ESPHome owns scanning, Bluetooth connections, Ethernet, the lock entity and the diagnostic entities. The protocol dependency is [libsesame3bt-core v0.50.0](https://github.com/homy-newfs8/libsesame3bt-core/tree/639f7f35f4a4f6cc37437daadf2b97e31ac52b00). No NimBLE wrapper, Arduino framework, PlatformIO overrides or user SDK flags.

## Minimal configuration

**From a prepared ZIP:** extract the archive. No preparation script, Git access or separate library installation is needed for the component. Merge the included `components/sesame/` with your existing `components/` directory, without overwriting other components. Do not replace an existing `secrets.yaml`.

For an existing ESP-IDF node with a single BLE client, put the prepared `components/` directory and `minimal.yaml` next to your node YAML. Set `sesame_mac` and `sesame_secret` in `secrets.yaml`, then add:

```yaml
packages:
  desk_lock: !include minimal.yaml
```

ESPHome selects the only BLE client automatically. For multiple BLE clients, keep explicit IDs as in the full example. The native client requires a MAC address, not a UUID. This component does not patch or replace ESPHome's BLE configuration parser.

## Example node

`sesame-bt-proxy.yaml` targets an ESP32-S3 DevKitC-1 with 16 MB flash and W5500 Ethernet. It retains the existing `sesame-bt-proxy-poe` name and UART0 logging. Despite the hostname it is a dedicated lock client, not an ESPHome Bluetooth Proxy. The example exposes Sesame 5 Lock, Battery Level, Battery Voltage, Battery Critical and Connection. Only `sesame_5_us` is accepted. The four sensors are optional.

1. Use ESPHome 2026.12.2 and its default ESP-IDF framework. Keep the prepared `components/` beside the YAML. If using a development checkout instead of a prepared ZIP, run `python prepare_core.py` first.
2. Merge `secrets.example.yaml` into your private `secrets.yaml`. Reuse the node's API key when migrating. For a new node generate a key with `openssl rand -base64 32`. Never use the lock key as the API key.
3. To convert a device UUID into `sesame_mac`, run `python address.py YOUR-DEVICE-UUID` in the ESPHome Python environment. This uses the OS3 mapping from the upstream core. It does not take a lock secret. Check the result against advertisements. Use the matching 32-hex-character lock key as `sesame_secret`.
4. `esphome compile sesame-bt-proxy.yaml` builds firmware. Treat generated files and firmware as private: they contain credentials. Back up the current configuration and arrange serial recovery before switching frameworks. The example uses encrypted API and OTA with the same node key. For migration from unencrypted OTA, prefer a serial first flash. Do not permanently enable plaintext fallback.
5. Start on a detached desk lock. Close other BLE clients, confirm a fresh connection, battery and physical state, then test one operation and its inverse. Verify reconnection without replaying a command before relying on the device.

## Session handling and diagnostics

Connection reflects login, not mechanical confirmation. A missing login, first status, or confirmation of a state-changing command causes a disconnect after 10 seconds in that phase. On disconnect the lock state and battery readings become unknown. Commands are not queued or retried. A command matching the last reported state may receive no reply. Three consecutive sessions without status trigger a 10-second automatic reconnect pause, doubling up to 160 seconds. A valid status clears the failure count. This does not change manually managed clients (`auto_connect: false`) or delay scanning for an absent peer.

Optional fields alongside `battery_pct` in a Sesame entry:

```yaml
connection_uptime:
  name: Sesame Session Uptime
  disabled_by_default: true
reconnect_count:
  name: Sesame Reconnects
  disabled_by_default: true
```

Uptime measures seconds since login, updated once a minute. Reconnects count subsequent logins since boot. For detached hardware only, add `packages: {bench: !include bench.yaml}` to the full example for signal strength, heap, node uptime and a BLE enable switch. Remove that package after testing. The switch disables the BLE client, not the motor. Treat lock telemetry as a device report, not independent proof of door position.

## Developer checks

`python prepare_core.py` imports the pinned client sources, verifies hashes against `core.lock.json`, and adapts them to PSA Crypto. `python prepare_core.py --check` verifies the prepared tree offline. Do not use a raw development branch as a Git component source: generated files are untracked. `python release.py --output dist/sesame` creates a fresh installable directory and sibling ZIP. After intentional changes to public examples, review them for credentials and update their hashes in `release.py`.

`python tests/build.py generate` checks C++ registration. `python tests/build.py` compiles a disposable S3 example and installs the ESP-IDF prerequisites. Run `python tests/ci.py` next. It rejects skipped tests and checks config validation, packaging, protocol and transport using host simulations. These require network access, Git, CMake, a C++ compiler with sanitizers, Python cryptography, ESPHome, and ESP-IDF 6 sources (`IDF_PATH` or the ESPHome cache). No test uploads firmware. The workflow builds baseline, stable and prerelease channels for ESP32, S3, C3 and C6 with lock-only, full and active proxy profiles. Compilation does not verify radio coexistence or motor operation.
