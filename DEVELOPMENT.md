# Developer guide

## Who owns what

- ESPHome owns the BLE scanner, client lifecycle, service discovery, notification registration and Home Assistant entities. `components/sesame/__init__.py` validates configuration, requests framework CCM support and registers each lock with its client.
- `SesameLock` in `sesame.cpp` binds GATT notifications and writes to the core, watches login and command deadlines, and publishes confirmed state. It retains handles rather than pointers to discovery objects. ESPHome handles the notification descriptor; the adapter uses ESP-IDF for writes without response.
- `libsesame3bt-core` handles Sesame OS3 protocol messages. `psa_crypt.cpp` supplies crypto through PSA. The upstream PlatformIO library cannot be used as-is on the tested IDF version: its client includes legacy Mbed TLS headers.

## Build and test a source commit

Use a clean development checkout, Git, Python 3.14, ESPHome 2026.12.2, Python cryptography, CMake and a C++ compiler with sanitizers. The initial ESP-IDF install and host reference tests need network access. Keep personal configurations outside this tree.

```sh
git submodule update --init vendor/core
python tests/build.py --git-ref HEAD --board s3 --profile full
python tests/ci.py
```

Run the native build before the host suite: the tests need ESP-IDF 6 sources (`IDF_PATH` or ESPHome's cache). Skipped tests fail CI. Run first-time toolchain installs serially when sharing a cache. The compatibility workflow also targets ESP32, C3 and C6 with `lock-only`, `full` and `proxy` profiles. Compilation does not verify radio coexistence or motor operation.

## How the core gets built

ESPHome loads the source repository directly. `components/sesame/core_loader.py` uses the initialized `vendor/core` submodule when present. In a normal Device Builder checkout, it fetches the exact commit from `core.lock.json` into a bare Git cache under `sesame-core/<ref>` in ESPHome's data directory. Later builds reuse the Git objects. Neither path imports upstream Python or modifies the checkout.

`prepare_core.py` reads committed files, checks their SHA-256 digests, applies the ordered diffs in `patches/` in a temporary directory, flattens includes and maps `crypt.h` to `psa_crypt.h`. It checks the output digests before ESPHome adds the files via `esp32.add_extra_build_file`. Host tests use the same preparation code with output under `.esphome/host-core/`. Never edit generated files.

The packages pass `sesame_core_version` to each lock's `core_version`. All locks must agree. Explicit overrides use `prepare_core.adapt()` like the offline updater. They trust the selected tag or commit instead of comparing it to the default digests.

Run `python -m unittest tests.test_packages tests.test_config` to check Git imports, offline reuse, hash enforcement, rollback and model selection.

## Maintaining releases

Run `python tools/check_upstream.py` to compare the pinned tag to the remote. Scheduled and manual CI runs report newer stable tags without installing them. See [the offline updater guide](tools/UPDATE.md) for preview, review and explicit application. Never refresh a pin just to accommodate an ESPHome upgrade.

Tag the tested source commit directly. Review public examples for credentials before publishing. Draft notes with `git log --reverse --format='- %s (%h)' PREVIOUS_TAG..HEAD`. For the first release omit `PREVIOUS_TAG..`. Distinguish compiled targets from physical tests.

## Setup and migration tool

GitHub Pages serves `docs/` directly, without a build step. Keep everything under that directory public and free of credentials. The page uses bundled jsQR 1.4.0 (Apache 2.0), yaml 2.9.1 (ISC) and browser Web Crypto. See [QR format notes](tools/QR.md) for supported shares. Don't send configuration, images or keys over the network or save them in browser storage. Use synthetic examples for testing.

To rebuild the YAML parser, install `yaml@2.9.1` and `esbuild@0.28.2` in a temporary npm project. Run `node_modules/.bin/esbuild node_modules/yaml/browser/index.js --bundle --minify --global-name=SesameYAML --outfile=yaml.js` there. Copy `yaml.js` and `node_modules/yaml/LICENSE` to `docs/vendor/` as `yaml.js` and `yaml.LICENSE`.

Run `node --test tests/qr-parse.test.cjs tests/setup.cjs tests/migrate.cjs`, then `node tests/setup-browser.cjs` with Playwright Chromium and `qrcode` installed. The browser test uses a synthetic camera stream and a PNG, not a physical phone. Check the generated YAML against the source repository through ESPHome's Git loader before publishing.

## Hardware checks

Use a detached lock and verify its identity first. Compare lock reports to physical position, try a manual turn, then a command and its inverse. With the optional `bench.yaml` package, disable and re-enable the BLE client: stale readings should clear, a fresh status should return and no command should replay. Record session uptime, reconnects, heap and RSSI. Remove bench controls before deployment. Do not upload test firmware or secrets to CI.
