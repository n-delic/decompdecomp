"""Search lanes that each start a child process are limited to what fits in memory."""
import pytest

from decompnet.app import lane_memory

GB = 1 << 30


@pytest.fixture
def machine(monkeypatch):
    monkeypatch.delenv('DECOMP_DEEP_LANE_MEMORY_MB', raising=False)

    def set_memory(total, available):
        monkeypatch.setattr(lane_memory.limits, '_total_memory', lambda: total * GB)
        monkeypatch.setattr(lane_memory, 'available_bytes', lambda: None if available is None else available * GB)
    return set_memory


@pytest.mark.parametrize('total,available,asked,expected', [
    (16, 12, 15, 6),    # the reported case: 15 lanes swapped a 16 GB Mac
    (16, 3, 15, 3),     # a computer already busy gets fewer
    (16, 0, 15, 2),     # but never fewer than two
    (128, 100, 15, 15),  # plenty of memory: what was asked
    (16, None, 15, 6),  # a system that doesn't report free memory: the total decides
    (16, 0, 1, 1),      # one lane is never raised
])
def test_lanes_fit_in_memory(machine, total, available, asked, expected):
    machine(total, available)
    assert lane_memory.fit(asked) == expected


def test_a_lower_number_is_explained(machine):
    machine(16, 12)
    lines = []
    assert lane_memory.fit(15, lines.append) == 6
    assert len(lines) == 1 and 'Running 6 search lanes instead of 15' in lines[0]
    lines.clear()
    assert lane_memory.fit(4, lines.append) == 4 and not lines


def test_the_limit_can_be_changed_or_turned_off(machine, monkeypatch):
    machine(16, 12)
    monkeypatch.setenv('DECOMP_DEEP_LANE_MEMORY_MB', '0')
    assert lane_memory.fit(15) == 15
    monkeypatch.setenv('DECOMP_DEEP_LANE_MEMORY_MB', '500')
    assert lane_memory.fit(15) == 10


@pytest.mark.parametrize('coordinated', [False, True])
def test_a_pass_limits_only_lanes_that_each_start_a_child(tmp_path, monkeypatch, coordinated):
    """The sweep asks before it sizes its threads and its lanes, and not for one shared coordinator."""
    from types import SimpleNamespace

    from decompnet.app import deep_lanes, deep_sweep, permute, sdk_assembly

    class Reached(Exception):
        pass

    seen = []

    def lanes(net, count, *args, **kwargs):
        seen.append(count)
        raise Reached

    class Pool:
        def __init__(self, *, max_workers, **kwargs):
            seen.append(max_workers)

        def shutdown(self, **kwargs):
            pass

    monkeypatch.setattr(lane_memory, 'fit', lambda count, log=None: 3)
    monkeypatch.setattr(deep_lanes, 'enabled', lambda: True)
    monkeypatch.setattr(deep_lanes, 'uncoordinated_reason', lambda *a, **k: '' if coordinated else 'searches in Python')
    monkeypatch.setattr(deep_lanes, 'Lanes', lanes)
    monkeypatch.setattr(deep_sweep, 'Executor', Pool)
    monkeypatch.setattr(permute, 'ensure_available', lambda log: False)
    monkeypatch.setattr(sdk_assembly, 'discover_known', lambda *a, **k: 0)
    monkeypatch.setattr(sdk_assembly, 'discover_c', lambda *a, **k: 0)
    net = SimpleNamespace(links={}, project_row=lambda slug: {'id': 1}, is_rom=lambda proj: False,
                          fork_slug=lambda slug: None,
                          twins=SimpleNamespace(pairs=lambda proj: []))
    net.store = None
    monkeypatch.setattr(deep_sweep.Sweeps, '_prepare', lambda self, store: None)
    sweeps = deep_sweep.Sweeps(net, None)
    monkeypatch.setattr(sweeps, 'recover_room_transport', lambda slug: None)
    monkeypatch.setattr(sweeps, 'config', lambda slug: {})
    monkeypatch.setattr(sweeps, '_store', lambda slug: SimpleNamespace(all=lambda *a: []))

    class Log:
        compile_pool = SimpleNamespace(count=8)

        def __call__(self, line):
            pass

        def check_cancel(self):
            pass

    with pytest.raises(Reached):
        sweeps.run('game', 1, 10, Log(), threads=12)
    from decompnet.app import workers
    expected = workers.clamp(12) if coordinated else 3
    assert seen == [expected, expected]
