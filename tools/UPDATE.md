# Updating libsesame3bt-core (maintainers only)

Run from the source repository, not an ESPHome installation or distribution checkout. Start with a clean lock and submodule at the committed pin. The updater uses local Git objects only. Fetch and verify a new release separately if necessary; review its source, license and compatibility before trusting the new hashes.

```sh
git submodule update --init vendor/core
python tools/update_core.py v0.50.0  # current release: No changes
```

Replace the example tag with a local tag or full lowercase commit ID. Preview prints the exact commit and lock diff. It reads `library.json` for the version, keeps the existing file mapping, hashes the archived inputs, applies `patches/*.patch` in order in a temporary directory and hashes the generated outputs. Every generated header records the commit, so even unchanged inputs can have new output hashes.

For an upgrade, set `REV` to the full commit printed by preview, not a moving ref:

```sh
git -C vendor/core diff HEAD "$REV" -- lib library.json LICENSE.txt
python tools/update_core.py --apply "$REV"
git diff --submodule=log -- core.lock.json vendor/core
python prepare_core.py
python prepare_core.py --check
python -m unittest tests.test_update tests.test_core.PrepareTest
```

`--apply` repeats preview validation, checks out the exact commit detached and replaces `core.lock.json`. It does not stage, commit or write generated component files. Missing inputs, license changes, unmapped includes or patch conflicts stop before checkout. Rebase the named patch manually and retry preview; review mapping or license changes separately. If interrupted between checkout and lock replacement, inspect `git status` and `git -C vendor/core rev-parse HEAD` before restoring the original pin.

Review generated code, update the README dependency link, and run the project's full validation before release. Stage `vendor/core` and `core.lock.json` together with any reviewed patch and documentation changes. Do not stage generated files. The updater tests exercise changes and conflicts in disposable local clones only.
