# Sesame 5 US for ESPHome

Lock and unlock your **Sesame 5 US** from Home Assistant using a Wi-Fi ESP32 placed near the lock. The ESP32 talks to the lock over Bluetooth and to Home Assistant over Wi-Fi. You don't need a separate Bluetooth proxy. This is an independent ESPHome integration built on [libsesame3bt-core](https://github.com/homy-newfs8/libsesame3bt-core), not a fork of [esphome-sesame3](https://github.com/homy-newfs8/esphome-sesame3).

## Quick start

### 1. Set up the ESP32

In Home Assistant, open **ESPHome Device Builder**. Choose **New Device**, give it a name, select your board and enter your Wi-Fi details. A standard ESP32 DevKit with Bluetooth works for this setup. The ESP32-S2 and ESP8266 lack Bluetooth.

Already have an ESPHome device near the lock? Open **Edit** and keep its existing board, Wi-Fi, API and OTA settings. Use the ESP-IDF framework. For example, a generic ESP32 DevKit uses:

```yaml
esp32:
  board: esp32dev
  framework:
    type: esp-idf
```

Keep the board selected by the wizard if yours is different. Don't add a second `esp32:` section.

### 2. Add the lock credentials

Open **Secrets** in Device Builder. Add these two lines to `secrets.yaml`, replacing both values:

```yaml
sesame_mac: "AA:BB:CC:DD:EE:FF"
sesame_secret: "REPLACE_WITH_YOUR_32_HEX_CHARACTER_KEY"
```

- `sesame_mac` is the **lock's** Bluetooth address, not the ESP32's. If you have the lock's UUID instead, see [Finding the Bluetooth address](#finding-the-bluetooth-address).
- `sesame_secret` is the lock's **Secret Key**. If you don't already have it, display an Owner or Manager key in the Sesame app and use a trusted offline Sesame QR reader to read the 32 hexadecimal characters. Keep the QR code and key private. The ESPHome API encryption key is a different key.

### 3. Add Sesame to the device YAML

Open **Edit** on the ESP32 and paste the following at the top level, alongside `wifi:` and `api:`. If you already have `external_components:` or `ble_client:`, append the new entries to those lists.

> **Before the first release:** `main` isn't installable directly. Use the [local installation](#local-installation) below until a [release tag](https://github.com/ssttevee/esphome-sesame/releases) is available. Then replace `RELEASE_TAG` with that tag.

```yaml
external_components:
  - source: github://ssttevee/esphome-sesame@RELEASE_TAG
    components: [sesame]

ble_client:
  - mac_address: !secret sesame_mac

sesame:
  - model: sesame_5_us
    secret: !secret sesame_secret
    lock:
      name: Sesame Lock
```

### 4. Install and check Home Assistant

Select **Install** in Device Builder. Use USB for a new board. Once it joins Wi-Fi, open **Settings → Devices & services** in Home Assistant. Configure the discovered ESPHome device, or choose **Add integration → ESPHome** and enter the ESP32's IP address. If prompted, use the encryption key from the device YAML under `api:`, not the lock secret.

Open the device and look for **Sesame Lock**. With the door open and another way in, turn the lock by hand and check that Home Assistant follows. Then try locking and unlocking from Home Assistant. Confirm the bolt moves before relying on automations.

### Optional battery and connection sensors

Add these lines under the same `- model: sesame_5_us` entry, aligned with `lock:`. **Sesame Connection** means the ESP32 has logged in to the lock. It doesn't tell you whether the door is closed.

```yaml
    battery_pct:
      name: Sesame Battery
    battery_voltage:
      name: Sesame Battery Voltage
    battery_critical:
      name: Sesame Battery Critical
    connection_sensor:
      name: Sesame Connection
```

### Local installation

If you have a prepared copy, put its `components/` directory beside your device YAML. In step 3, replace `github://ssttevee/esphome-sesame@RELEASE_TAG` with `components`. Keep the rest of the configuration unchanged.

To prepare a copy before the first release, run these commands on a computer with Git and Python 3.10 or newer:

```sh
git clone --recurse-submodules https://github.com/ssttevee/esphome-sesame.git
cd esphome-sesame
python3 prepare_core.py
```

Copy the resulting `components/sesame/` folder into `/config/esphome/components/sesame/` on Home Assistant, for example through a Samba share. Keep your existing `secrets.yaml` and other components.

## Troubleshooting

### Finding the Bluetooth address

Use a BLE scanner near the lock to read its advertised address. If you know its UUID, you can also run `python3 address.py YOUR-DEVICE-UUID` from the project directory in a Python environment with `cryptography` installed. [The converter](address.py) runs locally and never needs the lock secret.

### The ESP32 is online but the lock is unavailable

Move the ESP32 closer, close the Sesame app on nearby phones and check the lock's Bluetooth address. Open **Logs** in Device Builder. Repeated login failures usually mean you should double-check the model and secret. Only `sesame_5_us` is supported, not the 5 Pro or older OS2 locks.

After three consecutive sessions without a status report, automatic reconnects pause for 10 seconds. The delay doubles up to 160 seconds and resets after a valid report.

### ESPHome can't select a BLE client

If the device has more than one `ble_client` entry, put `id: sesame_ble_client` alongside the lock's `mac_address:` and `ble_client_id: sesame_ble_client` alongside `model:`. Don't assign the same client or address to two locks.

### The lock state becomes unknown after a command

Check the bolt and wait for a fresh report before trying again. The ESP32 disconnects if discovery, login, the first status or confirmation of a state change takes more than 10 seconds per step. On disconnect, lock and battery readings become unknown. Commands aren't queued or retried.

For intermittent problems, add `connection_uptime:` and `reconnect_count:` alongside `lock:`, each with a `name:` like the sensors above. Uptime counts seconds since login and updates every minute. Reconnects count successful logins after the first since boot.

## Migrating from esphome-sesame3

1. Back up your YAML and make sure you can flash over USB. Keep your node name, network configuration, API key and entity names where possible.
2. Replace the old `sesame` and `sesame_ble` imports with the single `sesame` component from step 3. Remove NimBLE SDK options, CMAC build flags and PlatformIO overrides that were only needed by the old integration. Select ESP-IDF.
3. Replace `uuid:` with the lock's Bluetooth address under `ble_client:`. Reuse the lock secret. Keep the entity ID under `lock.id`, not at the top of the Sesame entry.
4. Verify the lock state and check Home Assistant entity IDs before re-enabling automations. See [security precautions](SECURITY.md).

## Development

The [developer guide](https://github.com/ssttevee/esphome-sesame/blob/main/DEVELOPMENT.md) covers the [protocol dependency](https://github.com/homy-newfs8/libsesame3bt-core), tests and release process. The development branch pins the dependency as a submodule. Distribution tags include the prepared sources.

Hardware testing used a Sesame 5 US and an [ESP32-S3 with W5500 Ethernet](sesame-bt-proxy.yaml) on ESPHome 2026.12.2 and ESP-IDF 6.1.1. ESP32, ESP32-C3, ESP32-C6 and active Bluetooth Proxy configurations have build coverage only.

[MIT license](LICENSE) · [Upstream license](components/sesame/LICENSE.libsesame3bt-core)
