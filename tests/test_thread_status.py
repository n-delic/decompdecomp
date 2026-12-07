"""A long-running thread says what it is doing (Background work), and one that keeps a core busy for minutes gets its
stack logged: a user's `resume-work` ran at 100% for over 30 minutes with nothing saying where."""

import threading
import time

from decompnet import thread_cpu, thread_status
from decompnet.app import thread_activity


def test_step_shows_and_restores():
    with thread_status.step("Outer", project="p"):
        with thread_status.step("Inner"):
            thread_status.progress(3, 10)
            row = thread_status.get(threading.get_native_id())
            assert row == {"text": "Inner", "project": None, "done": 3, "total": 10}
        assert thread_status.get(threading.get_native_id())["text"] == "Outer"
    assert thread_status.get(threading.get_native_id()) is None


def test_panel_rows_carry_status_and_where_a_busy_thread_is():
    ready, stop = threading.Event(), threading.Event()

    def spin():
        thread_status.set("Verifying saved functions", project="demo")
        thread_status.progress(5, 50)
        ready.set()
        while not stop.is_set():
            pass

    worker = threading.Thread(target=spin, name="resume-work", daemon=True)
    worker.start()
    ready.wait(5)
    sampler = thread_activity.Sampler()
    sampler.read = lambda tid: time.monotonic() * (1 if tid == worker.native_id else 0)  # one core, fully busy
    try:
        sampler.snapshot()
        time.sleep(1.1)
        row = next(r for r in sampler.snapshot() if r["name"] == "resume-work")
    finally:
        stop.set()
        worker.join(5)
    assert row["status"] == {"text": "Verifying saved functions", "project": "demo", "done": 5, "total": 50}
    assert row["where"].startswith("tests/") or "spin" in row["where"]


def test_a_thread_busy_for_minutes_gets_its_stack_logged(tmp_path, monkeypatch):
    stop, ready = threading.Event(), threading.Event()

    def spin():
        thread_status.set("Restarting helpers", project="demo")
        ready.set()
        while not stop.is_set():
            time.sleep(0.01)

    worker = threading.Thread(target=spin, name="resume-work", daemon=True)
    worker.start()
    ready.wait(5)
    clock = [1000.0]
    monkeypatch.setattr(thread_cpu.time, "monotonic", lambda: clock[0])
    sampler = thread_cpu.Sampler(tmp_path / "thread-cpu.log", read=lambda: {worker.native_id: clock[0]})
    try:
        for _ in range(6):  # a full core every sample, for 150 s
            clock[0] += 30
            sampler.sample()
    finally:
        stop.set()
        worker.join(5)
    report = (tmp_path / "busy-thread-stacks.log").read_text()
    assert "thread resume-work" in report and "Status: Restarting helpers · project demo" in report
    assert "in spin" in report
    assert report.count("has kept a core busy") == 1  # not again until ten minutes later


def test_an_idle_thread_is_never_logged(tmp_path, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(thread_cpu.time, "monotonic", lambda: clock[0])
    sampler = thread_cpu.Sampler(tmp_path / "thread-cpu.log", read=lambda: {1: 5.0})
    for _ in range(10):
        clock[0] += 30
        sampler.sample()
    assert not (tmp_path / "busy-thread-stacks.log").exists()
