"""A test run gives way to the user's app: few workers, at low priority (tests/conftest.py). Three runs of 18 workers
at normal priority once held the processor while the app's agents waited 40 s a call."""
import os
import subprocess
import sys

import pytest

PROBE = """
import importlib.util, json, os
spec = importlib.util.spec_from_file_location('probe', 'tests/conftest.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
print(json.dumps([module.pytest_xdist_auto_num_workers(None), os.nice(0)]))
"""


def probe(**env):
    import json
    from pathlib import Path
    kept = {k: v for k, v in os.environ.items()
            if k not in ("CI", "DECOMP_TEST_NICE", "PYTEST_XDIST_AUTO_NUM_WORKERS")}
    done = subprocess.run([sys.executable, "-c", PROBE], cwd=Path(__file__).resolve().parents[1], text=True,
                          capture_output=True, timeout=60, env=kept | env)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout.splitlines()[-1])


@pytest.mark.skipif(not hasattr(os, "nice"), reason="no process priorities here")
def test_a_run_takes_few_workers_at_low_priority_and_ci_takes_every_core():
    cores, now = os.cpu_count() or 1, os.nice(0)
    # (a child of a run that is low already stays there: a worker must not be lowered twice)
    assert probe() == [min(6, cores), max(10, now)]
    assert probe(PYTEST_XDIST_AUTO_NUM_WORKERS="3", DECOMP_TEST_NICE="0") == [3, now]
    assert probe(CI="true") == [cores, now]
