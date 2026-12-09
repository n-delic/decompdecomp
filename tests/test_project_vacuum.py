"""Background SQLite VACUUM for closed projects, ordered largest-first."""
from __future__ import annotations

import shutil
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace

import pytest

from decompnet.app import project_vacuum
from decompnet.app.project_activity import Activity
from decompnet.app.project_vacuum import ProjectVacuum, candidates, checkpoint_open
from decompnet.app.transcripts import service
from decompnet.network import Network
from decompnet.writer_gate import WriterGate


def _close_network(net: Network) -> None:
    net._pool.shutdown()
    stores = {net.store}
    if net._project_files is not None:
        with net._project_files.lock:
            stores.update(net._project_files.opened.values())
    transcripts = net.__dict__.get("_transcript_service")
    if transcripts is not None:
        with transcripts.lock:
            stores.update(item.store for item in transcripts.stores.values())
    for store in stores:
        reader = getattr(store._local, "reader", None)
        if reader is not None:
            reader.conn.close()
        store.conn.close()


def _register_project(net: Network, root: Path, slug: str):
    with net.project_registration(
        slug=slug,
        name=slug,
        description="",
        arch="mips",
        big_endian=True,
        root=root / slug,
        config={"kind": "rom"},
    ) as (db, pid):
        db.execute(
            "INSERT INTO functions(id,project_id,name,n_insns,target,relocs,asm) VALUES(?,?,'same_name',1,?,'[]','nop')",
            (pid * 10, pid, b"\0" * 4),
        )
    return pid, net.project_store(pid)


@pytest.fixture
def migrated(tmp_path):
    net = Network(tmp_path / "decomp.db", project_databases=True)
    stores = {}
    for slug in ("first", "second"):
        pid, store = _register_project(net, tmp_path, slug)
        stores[pid] = stores[slug] = store
    yield net, stores
    _close_network(net)


def _bloat(store, size_bytes: int) -> None:
    with store.tx() as db:
        db.execute("CREATE TABLE IF NOT EXISTS vacuum_bloat(value BLOB)")
        db.execute("INSERT INTO vacuum_bloat VALUES(zeroblob(?))", (size_bytes,))
    store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
    with store.tx() as db:
        db.execute("DELETE FROM vacuum_bloat")
    store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()


def _attach_activity(net, *, jobs=None):
    manager = SimpleNamespace(sessions={})
    jobs = jobs or SimpleNamespace(jobs={})
    net.project_activity = Activity(manager, jobs, net=net)
    return net.project_activity, jobs


def test_vacuums_closed_projects_largest_first_and_skips_open_project(migrated, tmp_path):
    net, stores = migrated
    _pid3, store3 = _register_project(net, tmp_path, "third")
    policy, jobs = _attach_activity(net)

    # first: 1 MiB bloat (closed), second: 3 MiB bloat (closed), third: 4 MiB bloat (open/active)
    _bloat(stores["first"], 1_000_000)
    _bloat(stores["second"], 3_000_000)
    _bloat(store3, 4_000_000)
    policy.touch("third")

    order = [item["slug"] for item in candidates(net)]
    assert order == ["second", "first"]

    worker = ProjectVacuum(
        net,
        jobs,
        startup_delay=0,
        pause_between=0,
        min_free_bytes=256 * 1024,
        min_free_ratio=0.05,
    )
    results = worker.sweep_once()
    vacuumed = [r for r in results if r.get("vacuumed") and r["kind"] == "main"]
    assert [r["slug"] for r in vacuumed] == ["second", "first"]
    assert all(r["reclaimed_bytes"] > 500_000 for r in vacuumed)

    # Open project 'third' was not touched and still has its freelist.
    assert store3.one("PRAGMA freelist_count")[0] > 0
    for store in (stores["first"], stores["second"], store3):
        assert store.one("PRAGMA integrity_check")[0] == "ok"

    # Second sweep skips unchanged already-clean files without re-vacuuming.
    assert worker.sweep_once() == []


def test_vacuums_unopened_project_without_loading_store_into_opened(migrated):
    net, stores = migrated
    _attach_activity(net)
    pid1 = next(pid for pid, s in stores.items() if isinstance(pid, int) and s is stores["first"])
    _bloat(stores["first"], 1_500_000)
    path1 = Path(stores["first"].path)
    before = project_vacuum._disk_bytes(path1)

    # Simulate a project that has never been opened in this process.
    with net._project_files.lock:
        evicted = net._project_files.opened.pop(pid1)
    evicted.conn.close()
    assert pid1 not in net._project_files.opened

    worker = ProjectVacuum(net, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    results = worker.sweep_once()
    main_res = next(r for r in results if r["slug"] == "first" and r["kind"] == "main")
    assert main_res["vacuumed"] is True
    assert project_vacuum._disk_bytes(path1) < before - 1_000_000
    assert pid1 not in net._project_files.opened

    with sqlite3.connect(str(path1)) as conn:
        assert conn.execute("PRAGMA integrity_check").fetchone()[0] == "ok"


def test_vacuums_closed_project_transcript_database(migrated):
    net, stores = migrated
    _attach_activity(net)
    transcripts = service(net).for_project("first")
    with stores["first"].tx() as db:
        db.execute(
            "INSERT INTO helper_sessions(id,helper_id,project,kind,model,agent,started_at) "
            "VALUES(1,1,'first','codex','test','worker',1)"
        )
    transcripts.append(1, "text", "kept message")
    _bloat(transcripts.store, 1_500_000)

    worker = ProjectVacuum(net, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    results = worker.sweep_once()
    tx_res = next(r for r in results if r["slug"] == "first" and r["kind"] == "transcripts")
    assert tx_res["vacuumed"] is True
    assert tx_res["reclaimed_bytes"] > 1_000_000
    assert transcripts.read("first", 1)["events"][0]["text"] == "kept message"


def _make_legacy_auto_vacuum(store) -> None:
    """Switch a store back to legacy auto_vacuum=NONE (0) to exercise legacy database upgrade paths."""
    with store.writer_gate.hold(), store.lock:
        store.conn.execute("PRAGMA auto_vacuum=NONE").close()
        store.conn.execute("VACUUM")
        store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
    assert store.one("PRAGMA auto_vacuum")[0] == 0


def test_new_project_databases_enable_incremental_auto_vacuum(migrated):
    net, stores = migrated
    transcripts = service(net).for_project("first")
    assert stores["first"].one("PRAGMA auto_vacuum")[0] == 2
    assert stores["second"].one("PRAGMA auto_vacuum")[0] == 2
    assert transcripts.store.one("PRAGMA auto_vacuum")[0] == 2


def test_legacy_database_upgrades_to_incremental_on_full_vacuum_then_uses_incremental(migrated):
    net, stores = migrated
    _attach_activity(net)
    _make_legacy_auto_vacuum(stores["first"])
    _bloat(stores["first"], 1_500_000)

    worker = ProjectVacuum(net, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    first_pass = worker.sweep_once()
    main_res = next(r for r in first_pass if r["slug"] == "first" and r["kind"] == "main")
    assert main_res["vacuumed"] is True
    assert not main_res.get("incremental")
    assert stores["first"].one("PRAGMA auto_vacuum")[0] == 2

    # Subsequent space reclamation on the same project uses incremental_vacuum.
    _bloat(stores["first"], 1_500_000)
    second_pass = worker.sweep_once()
    inc_res = next(r for r in second_pass if r["slug"] == "first" and r["kind"] == "main")
    assert inc_res["vacuumed"] is True
    assert inc_res.get("incremental") is True
    assert inc_res["reclaimed_bytes"] > 1_000_000
    assert stores["first"].one("PRAGMA freelist_count")[0] == 0


def test_interrupts_vacuum_when_project_opens_mid_run(migrated, monkeypatch):
    net, stores = migrated
    policy, jobs = _attach_activity(net)
    _make_legacy_auto_vacuum(stores["second"])
    _bloat(stores["first"], 1_000_000)
    _bloat(stores["second"], 3_000_000)

    monkeypatch.setattr(project_vacuum, "PROGRESS_STEPS", 1)
    monkeypatch.setattr(project_vacuum, "ACTIVE_CHECK_SECONDS", 0.0)

    worker = ProjectVacuum(net, jobs, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    original_active = policy.active
    calls = {"second": 0}

    def become_active(slug):
        if slug == "second":
            calls["second"] += 1
            # Become active once VACUUM has started stepping.
            if calls["second"] >= 4:
                policy.touch("second")
        return original_active(slug)

    monkeypatch.setattr(policy, "active", become_active)

    results = worker.sweep_once()
    second_main = next(r for r in results if r["slug"] == "second" and r["kind"] == "main")
    first_main = next(r for r in results if r["slug"] == "first" and r["kind"] == "main")
    assert second_main.get("interrupted") is True
    assert second_main["vacuumed"] is False
    assert first_main["vacuumed"] is True
    assert stores["second"].one("PRAGMA integrity_check")[0] == "ok"


def test_interrupts_incremental_vacuum_keeping_freed_pages(migrated, monkeypatch):
    net, stores = migrated
    policy, jobs = _attach_activity(net)
    _bloat(stores["first"], 1_500_000)
    monkeypatch.setattr(project_vacuum, "INCREMENTAL_PAGES", 32)

    worker = ProjectVacuum(net, jobs, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    original_active = policy.active
    calls = {"first": 0}

    def become_active(slug):
        if slug == "first":
            calls["first"] += 1
            # Let a couple of incremental chunks run, then open the project.
            if calls["first"] >= 6:
                policy.touch("first")
        return original_active(slug)

    monkeypatch.setattr(policy, "active", become_active)

    results = worker.sweep_once()
    first_main = next(r for r in results if r["slug"] == "first" and r["kind"] == "main")
    assert first_main.get("incremental") is True
    assert first_main.get("interrupted") is True
    assert first_main["reclaimed_pages"] > 0
    assert stores["first"].one("PRAGMA integrity_check")[0] == "ok"


def test_skips_insufficient_disk_space_for_legacy_and_continues_to_smaller_project(migrated, monkeypatch):
    net, stores = migrated
    _attach_activity(net)
    _make_legacy_auto_vacuum(stores["second"])
    _bloat(stores["first"], 600_000)
    _bloat(stores["second"], 2_500_000)

    # Less than 2x second (~5 MB); legacy second skips, incremental first still reclaims space.
    monkeypatch.setattr(shutil, "disk_usage", lambda _p: SimpleNamespace(total=10_000_000, used=7_000_000, free=3_000_000))

    worker = ProjectVacuum(net, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    results = worker.sweep_once()
    second_main = next(r for r in results if r["slug"] == "second" and r["kind"] == "main")
    first_main = next(r for r in results if r["slug"] == "first" and r["kind"] == "main")
    assert second_main.get("skipped") == "disk_space"
    assert first_main["vacuumed"] is True
    assert first_main.get("incremental") is True


def test_checkpoint_open_truncates_wal_on_shutdown(migrated):
    net, stores = migrated
    transcripts = service(net).for_project("first")
    with stores["first"].tx() as db:
        db.execute("CREATE TABLE wal_test(value BLOB)")
        db.execute("INSERT INTO wal_test VALUES(zeroblob(500000))")
    with transcripts.store.tx() as db:
        db.execute("CREATE TABLE wal_test(value BLOB)")
        db.execute("INSERT INTO wal_test VALUES(zeroblob(200000))")

    main_wal = Path(str(stores["first"].path) + "-wal")
    tx_wal = Path(str(transcripts.store.path) + "-wal")
    assert main_wal.is_file() and main_wal.stat().st_size > 0
    assert tx_wal.is_file() and tx_wal.stat().st_size > 0

    count = checkpoint_open(net)
    assert count >= 2
    assert not main_wal.is_file() or main_wal.stat().st_size == 0
    assert not tx_wal.is_file() or tx_wal.stat().st_size == 0

    # Busy writer gate is skipped cleanly without blocking shutdown.
    with WriterGate(stores["first"].path).hold():
        skipped_count = checkpoint_open(net)
    assert skipped_count == count - 1


def test_skips_when_storage_job_running_or_writer_gate_busy(migrated):
    net, stores = migrated
    _, jobs = _attach_activity(net)
    _bloat(stores["first"], 1_000_000)

    jobs.jobs["j1"] = {"id": "j1", "kind": "Database compaction", "state": "running"}
    worker = ProjectVacuum(net, jobs, startup_delay=0, pause_between=0, min_free_bytes=256 * 1024)
    assert worker.sweep_once() == []

    jobs.jobs.clear()
    # Hold the writer gate on project 1 so non-blocking acquisition skips it cleanly.
    with WriterGate(stores["first"].path).hold():
        results = worker.sweep_once()
    first_main = next(r for r in results if r["slug"] == "first" and r["kind"] == "main")
    assert first_main.get("skipped") == "busy"
    assert first_main["vacuumed"] is False


def test_skips_without_project_files_or_activity_and_respects_env(migrated, monkeypatch):
    net, _stores = migrated
    # No project_activity attached -> no candidates.
    assert candidates(net) == []

    _attach_activity(net)
    monkeypatch.setattr(net, "_project_files", None)
    assert candidates(net) == []

    monkeypatch.setenv("DECOMP_AUTO_VACUUM", "0")
    worker = ProjectVacuum(net, startup_delay=0)
    worker.start()
    assert worker.thread is None
    worker.close()


def test_background_thread_starts_and_stops_cleanly(migrated, monkeypatch):
    net, stores = migrated
    _attach_activity(net)
    _bloat(stores["first"], 1_000_000)
    monkeypatch.delenv("DECOMP_AUTO_VACUUM", raising=False)

    worker = ProjectVacuum(net, startup_delay=0, interval=60, pause_between=0, min_free_bytes=256 * 1024)
    worker.start()
    assert worker.thread is not None
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline and stores["first"].one("PRAGMA freelist_count")[0] > 0:
        time.sleep(0.05)
    worker.close()
    assert not worker.thread.is_alive()
    assert stores["first"].one("PRAGMA freelist_count")[0] == 0
