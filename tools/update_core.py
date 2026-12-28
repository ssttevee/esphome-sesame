"""Preview or apply an offline libsesame3bt-core update."""
import argparse
from copy import deepcopy
import difflib
import json
from pathlib import Path
import re
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import prepare_core as core  # noqa: E402

LOCK = core.ROOT / 'core.lock.json'


def candidate(ref):
    core.submodule_revision()
    if not re.fullmatch('[0-9a-f]{40}', ref):
        ref = 'refs/tags/' + ref
        core.git(core.SOURCE, 'check-ref-format', ref)
    revision = core.git(core.SOURCE, 'rev-parse', '--verify', ref + '^{commit}').decode().strip()
    sources = core.archive_at(revision)
    if sources['LICENSE.txt'] != (core.OUTPUT / 'LICENSE.libsesame3bt-core').read_bytes():
        raise core.PrepareError('Upstream license changed; review manually')
    lock = deepcopy(core.LOCK)
    lock.update(revision=revision, version=json.loads(sources['library.json'])['version'])
    for path, entry in lock['files'].items():
        entry['sha256'] = core.sha256(sources[path])
    generated = core.generate(sources, lock=lock)
    for entry in lock['files'].values():
        entry['output_sha256'] = core.sha256(generated[entry['output']])
    return lock


def apply(revision, text):
    if core.git(core.ROOT, 'status', '--porcelain', '--ignore-submodules=none',
                '--untracked-files=all', '--', LOCK.name, 'vendor/core'):
        raise core.PrepareError('Clean core.lock.json and vendor/core before applying')
    with tempfile.TemporaryDirectory(dir=core.ROOT) as directory:
        pending = Path(directory) / LOCK.name
        pending.write_text(text)
        core.git(core.SOURCE, 'checkout', '--detach', '--no-overwrite-ignore', revision)
        try:
            pending.replace(LOCK)
        except OSError:
            core.git(core.SOURCE, 'checkout', '--detach', core.LOCK['revision'])
            raise


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument('--apply', action='store_true', help='change the lock and submodule checkout')
    parser.add_argument('ref', help='local release tag or full commit ID')
    args = parser.parse_args()
    try:
        lock = candidate(args.ref)
        print(f"{lock['version']} @ {lock['revision']}")
        if lock == core.LOCK:
            print('No changes')
            return
        text = json.dumps(lock, indent=2) + '\n'
        print(''.join(difflib.unified_diff(LOCK.read_text().splitlines(True), text.splitlines(True),
                                           'a/core.lock.json', 'b/core.lock.json')), end='')
        if args.apply:
            apply(lock['revision'], text)
            print('Updated vendor/core and core.lock.json (unstaged); run python prepare_core.py')
    except (core.PrepareError, OSError, KeyError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
