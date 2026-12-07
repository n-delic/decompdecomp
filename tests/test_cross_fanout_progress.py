"""A cross-game stage's progress counts trials finished, not queued."""
from decompnet.app.cross_fanout import Fanout


class _Job:
    cross_exhaustive = False


def test_finished_counts_inline_trials():
    with Fanout(_Job(), purpose='test', size=1) as fanout:
        for index in range(3):
            fanout.submit(index, lambda: 0, meta={'function': f'f{index}'})
            assert fanout.finished == index + 1


def test_finished_counts_pooled_trials():
    with Fanout(_Job(), purpose='test', size=4) as fanout:
        for index in range(8):
            fanout.submit(index, lambda: 1)
        fanout.drain()
        assert fanout.finished == 8
        assert fanout.matched == 8
