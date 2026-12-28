# Working on ESPHome Sesame

Read [DEVELOPMENT.md](DEVELOPMENT.md) for the build, test and release commands and [SECURITY.md](SECURITY.md) before handling credentials or hardware. Commit each independently verified change separately. Get explicit approval before pushing, tagging or publishing. Keep device credentials, private YAML, generated node sources and firmware out of Git.

## Implementation

- This is an independent integration of `libsesame3bt-core`, not a fork of `esphome-sesame3`. Let ESPHome own BLE scanning, connections, discovery, notification registration and entities. Keep the protocol in the core and use PSA Crypto. Don't require users to override the Bluetooth stack or supply crypto build flags.
- Never edit generated `upstream_*` files or the builder cache. Maintain ordered patches against the pinned submodule. Follow [tools/UPDATE.md](tools/UPDATE.md) for upgrades; preview first and apply only a reviewed commit.
- Use `LOG_STR_ARG(this->get_log_name())` for entity logs. Identify the affected lock without logging keys or session material.

## Verification

- Follow the developer guide's build order: native firmware before host tests. Serialize first-time toolchain installs or isolate `ESPHOME_ESP_IDF_PREFIX`. Report code generation, compilation, simulation, hardware checks and remote CI separately.
- Check mixed-model code generation, the single-lock US default and per-lock overrides. Reject duplicate resolved BLE clients and normalized MAC addresses. Test missing or late discovery events and count disconnect followed by close as one failure.
- Publish confirmed state only. Test command reversal while confirmation is pending, even if the new target matches the last report. Repeated commands must not extend the deadline. Never replay commands after reconnect.
- Review public examples for secrets before updating their hashes in `release.py`. Test the prepared distribution through ESPHome's Git loader, not just the working tree. Compare candidate commit IDs from two clean checkouts before release.

## README and packages

- Keep the independent integration note in the first paragraph. Document GitHub packages only. Lead with one-lock shorthand and a multi-lock `files`/`vars` example (`base.yaml` once, `lock.yaml` per lock, one shared `sesame_version`). Verify published tags contain prepared sources. Until then, label `RELEASE_TAG` as unavailable; don't recommend `main`.
- Separate Secrets from device YAML. Preserve existing network, board, API and OTA settings. Show the complete Wi-Fi `esp32dev` / ESP-IDF example inline under a descriptive heading. Distinguish hardware tests from simulations and link upstream for OS3 compatibility. Keep bench-specific boards and pinouts out of the quick start.
- Test the actual README YAML with dummy credentials. For unpublished packages, redirect Git with `insteadOf` in a disposable consumer, never globally. Check entity names, distinct lock assignments and links in both source and distribution.

## Hardware safety

- Get authorization for the specific detached test setup. Verify the node and lock independently before OTA or motor tests; old YAML does not establish which locks are present. Use `bench.yaml` only on the bench and verify its controls are gone after restoring normal firmware.
- Confirm commands with fresh reports and physical observation. Never retry an uncertain motor command. Restore the starting position when safe. A lock report is not proof of door position.
- During passive endurance runs, don't flash or actuate. Track API loss, BLE loss, uptime resets, reconnect deltas and observation gaps separately. Recheck identity after reconnect. Missing samples are not evidence of stability.
