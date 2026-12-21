"""Where the Rust repair library is, and the one handle every caller in this process shares.

Reuses the places app/native_library.py builds and installs it, in this order:
1. `DECOMP_REPAIR_LIB` (a file the user built), then `DECOMP_REPAIR_ENGINE_LIB` (the same override the Rust Deep Permuter reads);
2. `<this package>/bin/<library>`: a copy shipped with the app, the way `decompnet/bin/decomp-mcp-gateway` is (none today);
3. the pin's build in the data folder (`native_library._repair_library_cache`: `<data>/repair-library/<ref>/<library>`), which
   `uv sync` and the app's first start make with cargo and which does not need the Python package at all;
4. the copy installed into the Python package's `bin/` with the pin's mark (`native_library.engine_library`), while that package
   is still installed.

A file from another ref than the pin is used only through the overrides: the shim's tables (tables.json) list the twins of one
crate, and a library that answers other names would make that list wrong.

This module must not import decomprepair: it is what replaces it."""
from __future__ import annotations

import ctypes
import os
import sys
import threading
from pathlib import Path

DEFAULT_STACK_MB = 256  # dispatch on the library's large-stack workers: a deep source never overflows a Python thread's stack

_LOCK = threading.Lock()
_STATE: dict = {}


class LibraryMissing(RuntimeError):
    """The Rust repair library is not on this machine (yet)."""


def library_name() -> str:
    if sys.platform == 'darwin':
        return 'libdecomprepair_core.dylib'
    if sys.platform == 'win32':
        return 'decomprepair_core.dll'
    return 'libdecomprepair_core.so'


def candidates() -> list[tuple[str, Path]]:
    """(where, path) in the order they are tried; the files need not exist."""
    out = []
    for variable in ('DECOMP_REPAIR_LIB', 'DECOMP_REPAIR_ENGINE_LIB'):
        if os.environ.get(variable):
            out.append((variable, Path(os.environ[variable]).expanduser()))
    out.append(('bundled with the app', Path(__file__).resolve().parent.parent / 'bin' / library_name()))
    try:
        from ..app import native_library
        native_library.use_shipped_rules()  # the pin's rules, when its library was compiled for an earlier one
        pin = native_library.repair_library_pin()
        if pin is not None:
            out.append(('built from the pin', native_library._repair_library_cache(pin) / library_name()))
        installed = native_library.engine_library()
        if installed is not None:
            out.append(('installed in the decomprepair package', installed))
    except Exception:  # noqa: BLE001 - a broken pin file only removes those places; the error below names what was tried
        pass
    return out


def library_path() -> Path | None:
    for _where, path in candidates():
        if path.is_file():
            return path
    return None


def missing_message() -> str:
    tried = '; '.join(f'{where}: {path}' for where, path in candidates())
    return ('The Rust repair library (libdecomprepair_core) is not built on this machine, and DECOMP_REPAIR_BACKEND=rust needs it. '
            'Install Rust (https://rustup.rs) and run `uv sync` in the checkout (or start the app once: it builds the pinned '
            'library in the background), or set DECOMP_REPAIR_BACKEND=python while the Python package is still installed. '
            f'Looked in: {tried}.')


class Library:
    """The loaded library's entry points. ctypes releases the interpreter lock during each call, and the library keeps its
    per-call state on the calling (or worker) thread, so one handle serves every thread."""

    def __init__(self, path: Path):
        self.path = path
        lib = ctypes.CDLL(str(path))
        self.lib = lib
        argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
        self.dispatch_json = lib.decomprepair_dispatch_json
        self.dispatch_json.argtypes = argtypes
        self.dispatch_json.restype = ctypes.POINTER(ctypes.c_uint8)
        self.dispatch = lib.decomprepair_dispatch
        self.dispatch.argtypes = argtypes
        self.dispatch.restype = ctypes.POINTER(ctypes.c_uint8)
        self.free = lib.decomprepair_free
        self.free.argtypes = [ctypes.POINTER(ctypes.c_uint8), ctypes.c_size_t]
        self.free.restype = None
        self.json_calls = {}
        for name in ('decomprepair_run_json', 'decomprepair_propose_json'):
            function = getattr(lib, name, None)
            if function is not None:
                function.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
                function.restype = ctypes.POINTER(ctypes.c_uint8)
                self.json_calls[name] = function
        for name in ('decomprepair_run_many_json', 'decomprepair_propose_many_json', 'decomprepair_dispatch_many'):
            function = getattr(lib, name, None)
            if function is not None:
                function.argtypes = [ctypes.c_char_p, ctypes.c_size_t, ctypes.c_size_t, ctypes.POINTER(ctypes.c_size_t)]
                function.restype = ctypes.POINTER(ctypes.c_uint8)
                self.json_calls[name] = function
        registry = getattr(lib, 'decomprepair_registry_json', None)
        if registry is not None:
            registry.argtypes = [ctypes.POINTER(ctypes.c_size_t)]
            registry.restype = ctypes.POINTER(ctypes.c_uint8)
        self.registry = registry
        stack = getattr(lib, 'decomprepair_set_stack_mb', None)
        if stack is not None:
            stack.argtypes = [ctypes.c_size_t]
            stack.restype = None
            stack(int(os.environ.get('DECOMP_REPAIR_STACK_MB') or DEFAULT_STACK_MB))

    def _take(self, pointer, size) -> bytes | None:
        if not pointer:
            return None
        try:
            return ctypes.string_at(pointer, size.value)
        finally:
            self.free(pointer, size.value)

    def call(self, function, name: bytes, args: bytes) -> bytes | None:
        size = ctypes.c_size_t(0)
        return self._take(function(name, len(name), args, len(args), ctypes.byref(size)), size)

    def request(self, entry: str, body: bytes, threads: int | None = None) -> bytes | None:
        function = self.json_calls.get(entry)
        if function is None:
            raise LibraryMissing(f'this build of the Rust repair library ({self.path}) has no {entry}: rebuild it from the pin')
        size = ctypes.c_size_t(0)
        if threads is None:
            return self._take(function(body, len(body), ctypes.byref(size)), size)
        return self._take(function(body, len(body), threads, ctypes.byref(size)), size)

    def registry_text(self) -> bytes | None:
        if self.registry is None:
            return None
        size = ctypes.c_size_t(0)
        return self._take(self.registry(ctypes.byref(size)), size)


def load() -> Library:
    """The process's one handle; LibraryMissing with a sentence the user can act on when there is no library."""
    with _LOCK:
        if 'library' in _STATE:
            return _STATE['library']
        path = library_path()
        if path is None:
            raise LibraryMissing(missing_message())
        try:
            _STATE['library'] = Library(path)
        except (OSError, AttributeError) as error:
            raise LibraryMissing(f'The Rust repair library at {path} could not be loaded ({error}); rebuild it with `uv sync`.') from error
        return _STATE['library']


def loaded_path() -> Path | None:
    library = _STATE.get('library')
    return library.path if library is not None else None


def reset_for_tests() -> None:
    with _LOCK:
        _STATE.clear()
