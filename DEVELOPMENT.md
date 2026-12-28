# Developer guide

## Who owns what

- ESPHome owns the BLE scanner, client lifecycle, service discovery, notification registration and Home Assistant entities. `components/sesame/__init__.py` validates configuration, requests framework CCM support and registers each lock with its client.
- `SesameLock` in `sesame.cpp` binds GATT notifications and writes to the core, watches login and command deadlines, and publishes confirmed state. It retains handles rather than pointers to discovery objects. ESPHome handles the notification descriptor; the adapter uses ESP-IDF for writes without response.
- `libsesame3bt-core` handles Sesame OS3 protocol messages. `psa_crypt.cpp` supplies crypto through PSA. The upstream PlatformIO library cannot be used as-is on the tested IDF version: its client includes legacy Mbed TLS headers.

## Reproduce a release candidate

Use a clean development checkout, Git, Python 3.14, ESPHome 2026.12.2, Python cryptography, CMake and a C++ compiler with sanitizers. The initial ESP-IDF install and host reference tests need network access. Keep personal configurations outside this tree.

```sh
git submodule update --init vendor/core
python prepare_core.py
python prepare_core.py --check
python release.py --candidate
ref="dist/$(git rev-parse HEAD)"
python tests/build.py --git-ref "$ref" --board s3 --profile full
python tests/ci.py
```

Run the native build before the host suite: the tests need ESP-IDF 6 sources (`IDF_PATH` or ESPHome's cache). Skipped tests fail CI. Run first-time toolchain installs serially when sharing a cache. The compatibility workflow also targets ESP32, C3 and C6 with `lock-only`, `full` and `proxy` profiles. Compilation does not verify radio coexistence or motor operation.

`main` tracks the Git pointer and ordered unified diffs under `patches/`. Preparation reads the pinned commit, not working-copy edits. It applies patches in a temporary directory, flattens include paths and maps `crypt.h` to `psa_crypt.h`. Check both upstream input and prepared output hashes in `core.lock.json`. Never edit generated files. Review upstream code, license and patch changes before committing the pointer and lockfile together. Review changes to public examples for credentials before refreshing their hashes in `release.py`.

`--candidate` creates a parentless local branch from an allowlist. Inspect `git ls-tree -r "$ref"` and `git rev-parse "$ref"`. Verify the candidate from a second clean clone before release. Only tag the tested distribution commit, not `main`. No push or tag is automatic. Keep the matching development commit accessible for reproducibility.

## Maintaining releases

Run `python tools/check_upstream.py` to compare the pinned tag to the remote. Scheduled and manual CI runs report newer stable tags without installing them. See [the offline updater guide](tools/UPDATE.md) for preview, review and explicit application. Never refresh a pin just to accommodate an ESPHome upgrade.

Draft release notes from the source history, not the parentless distribution commit: `git log --reverse --format='- %s (%h)' PREVIOUS_SOURCE_SHA..HEAD`. For the first release omit `PREVIOUS_SOURCE_SHA..`. Review the draft and distinguish compiled targets from physical tests.

## Hardware checks

Use a detached lock and verify its identity first. Compare lock reports to physical position, try a manual turn, then a command and its inverse. With the optional `bench.yaml` package, disable and re-enable the BLE client: stale readings should clear, a fresh status should return and no command should replay. Record session uptime, reconnects, heap and RSSI. Remove bench controls before deployment. Do not upload test firmware or secrets to CI.
