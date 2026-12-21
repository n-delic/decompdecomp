"""The app's one door to the repair library: `from decompnet.repairs import integer_abi`, then `integer_abi.some_fn(...)`.

Two backends, chosen once per process by `DECOMP_REPAIR_BACKEND` (docs/RUST_REPAIR_MIGRATION.md):

- `python` (the default for now): every name but `symbols` (`owned/`) is the installed Python package's own module, the very same object
  (`decompnet.repairs.integer_abi is decomprepair.integer_abi`), so nothing changes, a monkeypatch through either name is
  seen through both, and `rust_twins`, `repair_batch` and the package's own Rust speed-ups behave as before.
- `rust`: every name is answered by the pure-Rust library (libdecomprepair_core, built from repair_library.toml's pin) through
  its C ABI, with no Python package at all (`_rust.py`, `_registry.py`). A function the crate has no twin for raises
  `NoRustTwin` when called; nothing falls back to the Python package silently.

`import decompnet.repairs.integer_abi` and `from decompnet.repairs.integer_abi import f` work on both (a finder on
`sys.meta_path` makes the submodule), and string patches name `decompnet.repairs.<module>.<function>`.

The permuter's randomizer (permuter_gen and the files it imports) has no Rust twin and is not served here: it runs inside
decomp-permuter's own checkout by path and stays Python (the vendoring plan in docs/RUST_REPAIR_MIGRATION.md)."""
from __future__ import annotations

import importlib
import importlib.abc
import importlib.machinery
import os
import sys

BACKENDS = ('python', 'rust')
OWNED = frozenset({'symbols'})  # served by the app's own Python copy (owned/): classes and data the ABI can't carry


def backend() -> str:
    chosen = (os.environ.get('DECOMP_REPAIR_BACKEND') or 'python').strip().lower()
    if chosen not in BACKENDS:
        raise ImportError(f'DECOMP_REPAIR_BACKEND={chosen!r}: use one of {", ".join(BACKENDS)}')
    return chosen


BACKEND = backend()


def _load(name: str):
    if name in OWNED:  # the app's own copy, whichever backend (owned/)
        return importlib.import_module(f'{__name__}.owned.{name}')
    if BACKEND == 'python':
        return importlib.import_module(f'decomprepair.{name}')
    from . import _rust
    return _rust.module(name)


def __getattr__(name: str):
    if name.startswith('_'):  # this package's own modules (and dunders) are never library modules
        raise AttributeError(name)
    try:
        found = _load(name)
    except ImportError as error:
        raise AttributeError(f'decompnet.repairs has no library module {name!r}: {error}') from None
    globals()[name] = found
    return found


class _Finder(importlib.abc.MetaPathFinder, importlib.abc.Loader):
    """`import decompnet.repairs.<module>`: the backend's module object, registered under that name."""

    PREFIX = __name__ + '.'
    OWN = {'owned'}

    def find_spec(self, fullname, path=None, target=None):
        if not fullname.startswith(self.PREFIX) or fullname.count('.') != self.PREFIX.count('.'):
            return None
        name = fullname[len(self.PREFIX):]
        if name.startswith('_') or name in self.OWN:  # this package's own files
            return None
        return importlib.machinery.ModuleSpec(fullname, self)

    def create_module(self, spec):
        return _load(spec.name[len(self.PREFIX):])

    def exec_module(self, module):
        pass


if not any(isinstance(finder, _Finder) for finder in sys.meta_path):
    sys.meta_path.insert(0, _Finder())


def call(qualified: str, *args):
    """`module.function` on the Rust library with positional arguments in the arm's own order (whatever the backend)."""
    from . import _rust
    return _rust.call(qualified, *args)


def rust_available() -> bool:
    from . import _library
    return _library.library_path() is not None


def library_path():
    from . import _library
    return _library.library_path()


def stats() -> dict:
    """What the Rust backend answered, declined and could not run in this process (empty on the Python backend)."""
    if BACKEND != 'rust':
        return {}
    from . import _rust
    return _rust.stats()


def __dir__():
    return sorted([*globals(), 'call', 'backend', 'stats'])
