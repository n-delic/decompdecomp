"""The direct judge pool: sized to the compiler slots, and the last free judge kept for work the user started."""
import threading

from decompnet import compiler
from decompnet.rom.desktop_judge import JudgePool, _direct_pool


class Judge:
    def close(self):
        pass


def test_pool_matches_the_compiler_slots():
    """A fixed 4 judges made a user's compiler comparison and the permuter's preflights queue while both were idle."""
    assert _direct_pool.size == max(1, compiler.concurrency_limit())


def test_background_leaves_the_last_judge_for_the_user():
    pool = JudgePool(3, make=Judge)
    held = [pool.take(background=True), pool.take(background=True)]
    blocked = threading.Event()
    def third():
        pool.take(background=True)
        blocked.set()
    threading.Thread(target=third, daemon=True).start()
    assert not blocked.wait(0.2)  # a third background caller waits for a judge to come back
    user = pool.take(background=False)  # the user's work gets the reserved one at once
    assert user is not None
    pool.give(held.pop())
    assert not blocked.wait(0.2)  # one free judge is the reserve: background still waits
    pool.give(user)
    assert blocked.wait(2)


def test_judges_are_reused_most_recent_first():
    pool = JudgePool(4, make=Judge)
    first, second = pool.take(), pool.take()
    pool.give(first)
    pool.give(second)
    assert pool.take() is second
    assert pool._made == 2


def test_single_slot_pool_has_no_reserve():
    pool = JudgePool(1, make=Judge)
    assert pool.take(background=True) is not None
