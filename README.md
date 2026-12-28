# Sesame 5 US for ESPHome

Control a Sesame 5 US lock locally from Home Assistant through ESPHome's native BLE client. This is an independent integration using [libsesame3bt-core](https://github.com/homy-newfs8/libsesame3bt-core), not a fork of the previous ESPHome wrapper.

| Target | Verification |
|---|---|
| Sesame 5 US, ESP32-S3, W5500 Ethernet | Desk-tested with ESPHome 2026.12.2 and ESP-IDF 6.1.1 |
| ESP32, ESP32-C3, ESP32-C6 | Compilation only |
| Active Bluetooth Proxy alongside the lock | Compilation only |
| Sesame 5 Pro, OS2 devices | Not supported |

## Install from Git

Add this to an ESP32 ESP-IDF node. Replace the example repository and ref with a published **distribution** tag or commit. Do not use `main`: it contains the development sources, not the prepared library. No custom compiler flags, SDK settings or submodule checkout are needed on the builder.

```yaml
external_components:
  - source:
      type: git
      url: https://github.com/OWNER/REPOSITORY.git
      ref: RELEASE_REF
    components: [sesame]

ble_client:
  - mac_address: !secret sesame_mac

sesame:
  - model: sesame_5_us
    secret: !secret sesame_secret
    lock:
      name: Sesame 5 Lock
```

Set `sesame_mac` to the advertised BLE address and `sesame_secret` to the quoted 32-hex-character lock key in `secrets.yaml`. To convert an OS3 UUID, run `python address.py YOUR-DEVICE-UUID` in the ESPHome Python environment. Check the result against the advertisement. The converter does not need your key.

For a local installation, put the prepared `components/` and [minimal.yaml](minimal.yaml) next to your existing node YAML and include it with `packages: {desk_lock: !include minimal.yaml}`. Merge directories rather than replacing existing components. Use a dedicated BLE client for each lock. If several BLE clients are present, set `id` on the client and `ble_client_id` on its Sesame entry.

## Migrating from esphome-sesame3

1. Back up the node YAML and arrange serial recovery. Preserve the node name, API key, network settings, lock name and entity IDs where possible. Check Home Assistant automations after migration.
2. Replace the old `sesame` and `sesame_ble` imports with the single component above. Remove NimBLE options, CMAC defines and PlatformIO overrides **only if they were used for Sesame**. Use `esp32.framework.type: esp-idf`.
3. Move the UUID to a BLE client MAC as above. Keep the device key private. Put the entity ID under `lock.id`, not at the top of the Sesame entry. Do not migrate unsupported models.
4. See [the full Ethernet example](sesame-bt-proxy.yaml) and [secret placeholders](secrets.example.yaml). Despite its hostname, this example is a dedicated client, not a Bluetooth Proxy. Check flash size and pins before compiling. The example uses encrypted API and OTA; plan a serial first flash when switching from unencrypted OTA.
5. Test on a detached lock. Verify fresh status, a manual turn and a command in both directions before relying on it. See [security precautions](SECURITY.md).

## State and troubleshooting

`connection_sensor` means logged in, not mechanically locked. The lock and optional `battery_pct`, `battery_voltage` and `battery_critical` readings become unknown on disconnect. Commands are never queued or retried. A command matching the last reported state may receive no reply.

- **Never connects:** confirm the MAC, move closer and close competing BLE clients.
- **Repeated login failures:** check the model and key. Three consecutive sessions without status pause automatic reconnects for 10 seconds, doubling up to 160 seconds. Fresh status clears the pause. Manually managed clients are exempt.
- **Unknown after a command:** discovery, login, first status and state-changing command confirmation each have a 10-second timeout. Reversing a pending command needs fresh confirmation even if the last report matched the new target. The component disconnects on timeout. Check the actual position and wait for fresh status rather than retrying blindly.

Optional diagnostics alongside `lock`:

```yaml
connection_uptime:
  name: Sesame Session Uptime
  disabled_by_default: true
reconnect_count:
  name: Sesame Reconnects
  disabled_by_default: true
```

Uptime is seconds since login, updated every minute. Reconnects count subsequent logins since boot. `bench.yaml` adds an explicit BLE switch and instrumentation for detached testing only.

## Development and licensing

See `DEVELOPMENT.md` on the development branch for architecture, build checks and release instructions. The integration uses the [MIT license](LICENSE). Imported client sources retain their [upstream notice](components/sesame/LICENSE.libsesame3bt-core).
