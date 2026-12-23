"""One repair family that raises has no children; the other families' proposals are still made. The library's Python
fallback of one module raised ValueError on a condition split over two lines, and every draft variant was lost."""
import pytest

from decompnet.app import repair_generation


def _raises_part_way(source, name):
    yield 'family', source + ' first'
    raise ValueError('substring not found')


def _raises_at_once(source, name):
    raise ValueError('substring not found')


def _reads_the_project(net, name):
    raise ValueError('the database is gone')


class Net:
    store = None


@pytest.mark.parametrize('session', [False, True])
def test_a_raising_stage_keeps_what_it_proposed(session, caplog):
    def run():
        return (list(repair_generation.call(_raises_part_way, 'int x;', 'f')),
                list(repair_generation.call(_raises_at_once, 'int x;', 'f')))
    if session:
        with repair_generation.session(Net(), 'scope', None, {'family'}):
            part, none = run()
    else:
        part, none = run()
    assert part == [('family', 'int x; first')] or part == [['family', 'int x; first']]
    assert none == []


def test_a_stage_that_reads_the_project_still_raises():
    with pytest.raises(ValueError):
        repair_generation.call(_reads_the_project, Net(), 'f')
