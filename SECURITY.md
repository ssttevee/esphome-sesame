# Security and reporting

Use the repository's private vulnerability reporting option if available. Otherwise request a private contact without posting sensitive details. Include the component revision, ESPHome and ESP-IDF versions, board and a redacted reproduction using a detached test lock. Never post keys, QR codes, firmware, generated C++, raw BLE captures or a full configuration dump.

Store the lock secret and ESPHome API key separately in `secrets.yaml`. This keeps them out of shared YAML, not out of compiled firmware. Restrict access to your build machine and backups. Use encrypted API and OTA connections, and restrict access to the device network. External components execute Python on the builder. Prefer a reviewed release tag over tracking `main`. Keep the default core pin for checksum verification.

If credentials leak, revoke or replace the affected lock credentials using the manufacturer's supported process. Change the API key separately and update paired clients and OTA configuration. Confirm local access and a recovery path before changing firmware on an installed lock.

Connection indicates a logged-in session. Lock state is a device report, not a door contact or independent proof that a bolt engaged. Treat unknown state as unknown. A disconnected client cannot establish whether an earlier command took effect. Check fresh state before deciding whether to issue a new command. Do not use automatic unlock retries.
