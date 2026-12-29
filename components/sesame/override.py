"""Opt-in core builds. Never modify the external component checkout."""
import importlib.util
import logging
from pathlib import Path
import tempfile

from esphome.core import EsphomeError

_LOG = logging.getLogger(__name__)


def _fetch(core, ref, cache):
    # Never check out or import code from the selected repository. Cache just
    # the requested Git objects, and reapply this integration's patches offline.
    repo = cache / ref
    if not repo.exists():
        cache.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=cache) as tmp:
            stage = Path(tmp) / 'repo'
            stage.mkdir()
            core.git(stage, 'init', '--bare')
            target = 'refs/tags/' + ref if ref.startswith('v') else ref
            core.git(stage, 'fetch', '--depth=1', '--no-tags', core.LOCK['repository'] + '.git',
                     target + ':refs/sesame/source')
            try:
                stage.rename(repo)
            except OSError:
                if not repo.is_dir():  # another build may have populated it first
                    raise
    revision = core.git(repo, 'rev-parse', '--verify', 'refs/sesame/source^{commit}').decode().strip()
    if not ref.startswith('v') and revision != ref:
        raise core.PrepareError('Commit does not match the requested SHA')
    return core.adapt(revision, repo)


def prepare(ref, cache):
    # Load our own shipped adapter by path, without modifying sys.path.
    script = Path(__file__).resolve().parents[2] / 'prepare_core.py'
    spec = importlib.util.spec_from_file_location('sesame_prepare', script)
    core = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(core)
        lock, files = _fetch(core, ref, cache)
        output = cache / 'prepared' / core.sha256(b''.join(files.values()))
        output.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=output) as tmp:
            for name, data in files.items():
                path = Path(tmp) / name
                path.write_bytes(data)
                path.replace(output / name)
    except (RuntimeError, OSError, ValueError, KeyError) as exc:
        raise EsphomeError(f'Cannot prepare Sesame core {ref}: {exc}. Remove sesame_core_version '
                           'to restore the bundled core.') from exc
    _LOG.warning('Using experimental libsesame3bt-core %s @ %s', lock['version'], lock['revision'])
    return {name: output / name for name in files}
