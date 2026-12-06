"""pytest plugin: run the app's tests with `decomprepair` pointed at the Rust backend of `decompnet.repairs` (stage A preview).

    DECOMP_REPAIR_BACKEND=rust DECOMP_REPAIR_LIB=<lib> PYTHONPATH=tools python -m pytest -p repair_redirect tests/...

The app still writes `from decomprepair import ...` (stage B rewrites those imports to `decompnet.repairs`); this plugin makes
those names the shim's Rust modules in the test processes, so a test run shows what the Rust backend can already carry and what
stage B must adapt. Nothing falls back to the Python package: a missing twin raises NoRustTwin. Not for the app."""
import os


def pytest_configure(config):
    if os.environ.get('DECOMP_REPAIR_BACKEND') != 'rust':
        raise SystemExit('repair_redirect needs DECOMP_REPAIR_BACKEND=rust')
    import repair_backend_benchmark
    repair_backend_benchmark.redirect()
