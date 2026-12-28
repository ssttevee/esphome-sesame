#!/usr/bin/env python3
"""Package a prepared Sesame external component as a directory and sibling ZIP."""
import argparse
import os
import subprocess
import tempfile
from contextlib import ExitStack
from pathlib import Path
import re
import shutil
import zipfile

import prepare_core as core

LICENSE = 'LICENSE.libsesame3bt-core'
COMPONENT = Path('components/sesame')
# Only ship reviewed examples, never a user's personalized copy. Update these
# digests after reviewing changes for credentials, including comments.
PUBLIC = {
    'minimal.yaml': 'f5136d4daba8fe5d9e8789ba9b2c5c41b102091e9a1cc1cb52ff6086d5063c3d',
    'sesame-bt-proxy.yaml': '1711968ee4af2c4fc12a2442d03161402404271f8c107e2fc2e6280c8ea2ec2f',
    'secrets.example.yaml': 'f591a9a1963d7917fea3184d21251a0a0bd146a747098c22e83854c3eaff5cf4',
    'bench.yaml': '4445861201507b854e92acee12a5daea0ff39acc4cea3a921df423b3a9b58915',
    'address.py': '35071a5df59a0bf860d1a024397e113797b7dc6b9bea463d257b010dddb30959',
}


def payload():
    names = {'__init__.py', 'sesame.cpp', 'sesame.h', 'sesame_core.h',
             'psa_crypt.cpp', 'psa_crypt.h'}
    address = core.OUTPUT / 'address.py'
    if address.exists() or address.is_symlink():
        names.add('address.py')
    pins = {e['output']: e['output_sha256'] for e in core.LOCK['files'].values()}
    for name in pins:
        if not re.fullmatch(r'upstream_\w+\.(h|cpp)', name):
            raise ValueError(f'unsafe core filename: {name}')
    pins[LICENSE] = '9e39778c0b37035740584b08f91e9154bc78dc19a122e7ba43cfc8aa57ab7f58'
    expected = {COMPONENT / name: digest for name, digest in pins.items()}
    expected.update({Path(name): digest for name, digest in PUBLIC.items()})
    files = {}
    for relative in sorted(expected.keys() | {COMPONENT / name for name in names}):
        path = core.ROOT / relative
        if path.resolve() != path or not path.is_file():
            raise ValueError(f'{relative}: expected regular file; run prepare_core.py first')
        data = path.read_bytes()
        if relative in expected and core.sha256(data) != expected[relative]:
            raise ValueError(f'{relative}: SHA-256 mismatch; restore reviewed release inputs')
        files[relative] = data
    return files


def package(output):
    files = payload()
    sibling = output.with_name(output.name + '.zip')
    with ExitStack() as rollback:
        output.mkdir(parents=True)
        rollback.callback(shutil.rmtree, output)
        with sibling.open('xb') as stream:
            rollback.callback(sibling.unlink)
            (output / COMPONENT).mkdir(parents=True)
            with zipfile.ZipFile(stream, 'w') as archive:
                for path, data in files.items():
                    (output / path).write_bytes(data)
                    info = zipfile.ZipInfo(path.as_posix(), (1980, 1, 1, 0, 0, 0))
                    info.create_system = 3
                    info.external_attr = 0o100644 << 16
                    archive.writestr(info, data)
        rollback.pop_all()


def candidate(repo=core.ROOT):
    """Build an immutable local distribution branch without touching the checkout."""
    env = {k: v for k, v in os.environ.items() if not k.startswith('GIT_')}

    def git(*args, data=None):
        return subprocess.check_output(['git', *args], cwd=repo, env=env, input=data).decode().strip()

    if git('status', '--porcelain'):
        raise ValueError('Candidate requires a clean checkout')
    source = git('rev-parse', 'HEAD')
    branch = f'dist/{source}'
    ref = f'refs/heads/{branch}'
    with tempfile.TemporaryDirectory() as directory:
        env['GIT_INDEX_FILE'] = str(Path(directory) / 'index')
        for path, data in payload().items():
            blob = git('hash-object', '-w', '--stdin', data=data)
            git('update-index', '--add', '--cacheinfo', f'100644,{blob},{path}')
        tree = git('write-tree')
    for role in ('AUTHOR', 'COMMITTER'):
        env[f'GIT_{role}_NAME'] = 'Sesame release builder'
        env[f'GIT_{role}_EMAIL'] = 'release@example.invalid'
        env[f'GIT_{role}_DATE'] = git('show', '-s', '--format=%cI', source)
    commit = git('commit-tree', tree, '-m', f'Sesame source {source}; core {core.LOCK["revision"]}')
    if git('for-each-ref', '--format=%(objectname)', ref) != commit:
        git('update-ref', ref, commit, '')  # create only; never move an existing ref
    return branch


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument('--output', type=Path, help='fresh directory path')
    mode.add_argument('--candidate', action='store_true', help='create a local Git distribution branch')
    args = parser.parse_args()
    try:
        if args.candidate:
            core.prepare()
            print(candidate())
        else:
            package(args.output)
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == '__main__':
    main()
