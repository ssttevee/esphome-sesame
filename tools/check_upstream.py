"""Read-only check for stable releases and moved upstream tags."""
import json
from pathlib import Path
import re
import subprocess


def check(tags, version, revision):
    refs = {ref: sha for sha, ref in map(str.split, tags.splitlines())}
    pin = 'refs/tags/v' + version
    if refs.get(pin + '^{}', refs.get(pin)) != revision:
        raise ValueError('Upstream tag is missing or no longer matches the pin')
    versions = [m[1] for ref in refs if (m := re.fullmatch(r'refs/tags/v([0-9]+\.[0-9]+\.[0-9]+)', ref))]
    latest = max(versions, key=lambda v: tuple(map(int, v.split('.'))))
    return latest if latest != version else None


if __name__ == '__main__':
    lock = json.loads((Path(__file__).resolve().parents[1] / 'core.lock.json').read_text())
    tags = subprocess.check_output(['git', 'ls-remote', '--tags', lock['repository'] + '.git', 'v*'],
                                   text=True, timeout=60)
    newer = check(tags, lock['version'], lock['revision'])
    if newer:
        print(f'::warning::libsesame3bt-core v{newer} available for manual review; pin unchanged')
    else:
        print(f"Verified libsesame3bt-core v{lock['version']}; no newer stable tag")
