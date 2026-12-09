"""Background SQLite VACUUM for closed projects, largest database first.

Active projects (recently viewed in the UI, or with running agents, jobs, permuter or foreground passes via
project_activity) are left alone, and an in-progress VACUUM is interrupted promptly via SQLite's progress handler if
the user opens that project, starts manual storage maintenance, or quits the app.
"""
from __future__ import annotations

import logging
import os
import shutil
import sqlite3
import threading
import time
from pathlib import Path

from .. import thread_status
from ..project_migration import state as migration_state
from ..writer_gate import WriterGate
from . import database_storage, maintenance

log = logging.getLogger("decompdecomp")

STARTUP_DELAY_SECONDS = 60
SWEEP_INTERVAL_SECONDS = 1800
PAUSE_BETWEEN_FILES_SECONDS = 2
MIN_FREE_BYTES = 4 * 1024 * 1024
MIN_FREE_RATIO = 0.05
LARGE_FREE_BYTES = 64 * 1024 * 1024
MIN_WAL_BYTES = 16 * 1024 * 1024
INCREMENTAL_PAGES = 256
AUTO_VACUUM_INCREMENTAL = 2
PROGRESS_STEPS = 5000
ACTIVE_CHECK_SECONDS = 0.05


def enabled() -> bool:
    return os.environ.get("DECOMP_AUTO_VACUUM", "").strip() != "0"


def _disk_bytes(path: Path) -> int:
    total = 0
    for candidate in (path, Path(str(path) + "-wal"), Path(str(path) + "-shm")):
        try:
            total += candidate.stat().st_size
        except OSError:
            pass
    return total


def _file_signature(path: Path) -> tuple[int, int, int, int] | None:
    try:
        main_stat = path.stat()
    except OSError:
        return None
    try:
        wal_stat = Path(str(path) + "-wal").stat()
        wal_sig = (wal_stat.st_mtime_ns, wal_stat.st_size)
    except OSError:
        wal_sig = (0, 0)
    return (main_stat.st_mtime_ns, main_stat.st_size, wal_sig[0], wal_sig[1])


def candidates(net) -> list[dict]:
    """Closed per-project databases ordered largest-first without opening unloaded project stores."""
    files = getattr(net, "_project_files", None)
    policy = getattr(net, "project_activity", None)
    if files is None or policy is None:
        return []
    journal = migration_state(net.store)
    if not journal or journal.get("phase") != "ready":
        return []
    locations = journal.get("projects", {})
    found = []
    for row in net.store.all("SELECT id, slug FROM projects ORDER BY id"):
        pid, slug = row["id"], row["slug"]
        if policy.active(slug):
            continue
        relative = locations.get(str(pid))
        if not relative:
            continue
        try:
            main_path = files.path(pid, relative)
        except ValueError:
            continue
        db_files = []
        if main_path.is_file():
            db_files.append(("main", main_path, _disk_bytes(main_path)))
        transcript_path = Path(str(main_path) + ".transcripts.sqlite3")
        if transcript_path.is_file():
            db_files.append(("transcripts", transcript_path, _disk_bytes(transcript_path)))
        if not db_files:
            continue
        db_files.sort(key=lambda item: (-item[2], item[0]))
        found.append({
            "id": pid,
            "slug": slug,
            "total_bytes": sum(size for _, _, size in db_files),
            "files": [(kind, path) for kind, path, _ in db_files],
        })
    found.sort(key=lambda item: (-item["total_bytes"], item["id"]))
    return found


def checkpoint_open(net) -> int:
    """Fast, non-blocking WAL truncate checkpoint for currently open project databases on shutdown."""
    files = getattr(net, "_project_files", None)
    if files is None:
        return 0
    with files.lock:
        open_stores = list(files.opened.values())
    stores = list(open_stores)
    svc = net.__dict__.get("_transcript_service")
    if svc is not None and open_stores:
        with svc.lock:
            for op_store in open_stores:
                tx = svc.stores.get(op_store)
                if tx is not None:
                    stores.append(tx.store)
    checkpointed = 0
    for store in dict.fromkeys(stores):
        try:
            with store.writer_gate.hold(blocking=False) as held:
                if not held:
                    continue
                if not store.lock.acquire(blocking=False):
                    continue
                try:
                    store.conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
                    checkpointed += 1
                finally:
                    store.lock.release()
        except (sqlite3.Error, OSError) as error:
            log.debug("Skipping shutdown WAL checkpoint for %s: %s", getattr(store, "path", "?"), error)
    return checkpointed


class ProjectVacuum:
    """Low-priority background worker that vacuums closed projects starting with the largest."""

    def __init__(
        self,
        net,
        jobs=None,
        *,
        startup_delay: float = STARTUP_DELAY_SECONDS,
        interval: float = SWEEP_INTERVAL_SECONDS,
        pause_between: float = PAUSE_BETWEEN_FILES_SECONDS,
        min_free_bytes: int = MIN_FREE_BYTES,
        min_free_ratio: float = MIN_FREE_RATIO,
        large_free_bytes: int = LARGE_FREE_BYTES,
        min_wal_bytes: int = MIN_WAL_BYTES,
    ):
        self.net = net
        self.jobs = jobs
        self.startup_delay = startup_delay
        self.interval = interval
        self.pause_between = pause_between
        self.min_free_bytes = min_free_bytes
        self.min_free_ratio = min_free_ratio
        self.large_free_bytes = large_free_bytes
        self.min_wal_bytes = min_wal_bytes
        self.stop = threading.Event()
        self.thread: threading.Thread | None = None
        self._checked: dict[Path, tuple[int, int, int, int]] = {}

    def start(self) -> None:
        if not enabled():
            return
        if self.thread is not None and self.thread.is_alive():
            return
        self.stop.clear()
        self.thread = threading.Thread(target=self._loop, daemon=True, name="project-vacuum")
        self.thread.start()

    def close(self, timeout: float = 3.0) -> None:
        self.stop.set()
        if self.thread is not None and self.thread.is_alive():
            self.thread.join(timeout=timeout)

    def checkpoint_open(self) -> int:
        return checkpoint_open(self.net)

    def _storage_job_running(self) -> bool:
        if self.jobs is None:
            return False
        for job in self.jobs.jobs.copy().values():
            if job.get("state") == "running" and job.get("kind") in database_storage.STORAGE_JOBS:
                return True
        return False

    def _is_active_or_busy(self, slug: str) -> bool:
        policy = getattr(self.net, "project_activity", None)
        if policy is None or policy.active(slug):
            return True
        return self._storage_job_running()

    def _should_abort(self, slug: str) -> bool:
        return self.stop.is_set() or bool(getattr(self.net, "shutting_down", False)) or self._is_active_or_busy(slug)

    def _open_store(self, pid: int, kind: str):
        files = getattr(self.net, "_project_files", None)
        if files is None:
            return None
        with files.lock:
            op_store = files.opened.get(pid)
        if kind == "main":
            return op_store
        if op_store is None:
            return None
        svc = self.net.__dict__.get("_transcript_service")
        if svc is None:
            return None
        with svc.lock:
            tx = svc.stores.get(op_store)
            return tx.store if tx is not None else None

    def _needs_vacuum(self, allocated_bytes: int, free_bytes: int) -> bool:
        if free_bytes < self.min_free_bytes:
            return False
        if free_bytes >= self.large_free_bytes:
            return True
        return allocated_bytes > 0 and (free_bytes / allocated_bytes) >= self.min_free_ratio

    def _incremental_vacuum(self, conn: sqlite3.Connection, slug: str, kind: str, path: Path) -> dict:
        before = _disk_bytes(path)
        interrupted = False
        reclaimed_pages = 0
        with thread_status.step(f"Reclaiming space in {slug}", project=slug):
            previous = conn.execute("PRAGMA freelist_count").fetchone()[0]
            while previous > 0:
                if self._should_abort(slug):
                    interrupted = True
                    break
                conn.execute(f"PRAGMA incremental_vacuum({INCREMENTAL_PAGES})").close()
                current = conn.execute("PRAGMA freelist_count").fetchone()[0]
                if current >= previous:
                    break
                reclaimed_pages += previous - current
                previous = current
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
        after = _disk_bytes(path)
        reclaimed = max(0, before - after)
        if interrupted:
            log.info(
                "Paused incremental vacuum of %s (%s) after freeing %d pages (%.1f MiB reclaimed)",
                slug,
                kind,
                reclaimed_pages,
                reclaimed / 1048576,
            )
        else:
            log.info(
                "Background incremental vacuum of %s (%s): reclaimed %.1f MiB (%.1f MiB -> %.1f MiB)",
                slug,
                kind,
                reclaimed / 1048576,
                before / 1048576,
                after / 1048576,
            )
        return {
            "slug": slug,
            "kind": kind,
            "vacuumed": reclaimed_pages > 0 and not interrupted,
            "incremental": True,
            "interrupted": interrupted,
            "reclaimed_pages": reclaimed_pages,
            "before_bytes": before,
            "after_bytes": after,
            "reclaimed_bytes": reclaimed,
        }

    def _run_on_connection(self, conn: sqlite3.Connection, slug: str, kind: str, path: Path) -> dict:
        if self._should_abort(slug):
            return {"slug": slug, "kind": kind, "vacuumed": False, "interrupted": True}
        page_size = conn.execute("PRAGMA page_size").fetchone()[0]
        page_count = conn.execute("PRAGMA page_count").fetchone()[0]
        freelist_count = conn.execute("PRAGMA freelist_count").fetchone()[0]
        auto_vacuum = conn.execute("PRAGMA auto_vacuum").fetchone()[0]
        allocated_bytes = page_size * page_count
        free_bytes = page_size * freelist_count
        wal_path = Path(str(path) + "-wal")
        try:
            wal_bytes = wal_path.stat().st_size
        except OSError:
            wal_bytes = 0

        if auto_vacuum == AUTO_VACUUM_INCREMENTAL and free_bytes >= self.min_free_bytes:
            return self._incremental_vacuum(conn, slug, kind, path)

        if auto_vacuum == AUTO_VACUUM_INCREMENTAL or not self._needs_vacuum(allocated_bytes, free_bytes):
            if wal_bytes >= self.min_wal_bytes:
                before = _disk_bytes(path)
                conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()
                after = _disk_bytes(path)
                return {
                    "slug": slug,
                    "kind": kind,
                    "vacuumed": False,
                    "checkpointed": True,
                    "before_bytes": before,
                    "after_bytes": after,
                    "reclaimed_bytes": max(0, before - after),
                }
            return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "clean"}

        file_size = path.stat().st_size
        if shutil.disk_usage(path.parent).free < file_size * 2:
            log.warning(
                "Skipping background vacuum of %s (%s): less than %.1f MiB free on disk",
                slug,
                kind,
                file_size * 2 / 1048576,
            )
            return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "disk_space"}

        before = _disk_bytes(path)
        last_check = [0.0]
        interrupted = [False]

        def progress() -> int:
            if self.stop.is_set() or getattr(self.net, "shutting_down", False):
                interrupted[0] = True
                return 1
            now = time.monotonic()
            if now - last_check[0] >= ACTIVE_CHECK_SECONDS:
                last_check[0] = now
                if self._is_active_or_busy(slug):
                    interrupted[0] = True
                    return 1
            return 0

        with thread_status.step(f"Vacuuming {slug}", project=slug):
            conn.set_progress_handler(progress, PROGRESS_STEPS)
            try:
                # Enable incremental auto-vacuum for free while VACUUM rewrites the database so future
                # space reclamation runs in bounded incremental chunks instead of full rewrites.
                conn.execute("PRAGMA auto_vacuum=INCREMENTAL").close()
                conn.execute("VACUUM")
            except sqlite3.OperationalError as error:
                if interrupted[0]:
                    log.info(
                        "Paused background vacuum of %s (%s): project became active or maintenance requested",
                        slug,
                        kind,
                    )
                    return {"slug": slug, "kind": kind, "vacuumed": False, "interrupted": True}
                if "locked" in str(error).lower() or "busy" in str(error).lower():
                    log.debug("Skipping background vacuum of %s (%s): database busy", slug, kind)
                    return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "busy"}
                raise
            finally:
                conn.set_progress_handler(None, 0)
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)").close()

        after = _disk_bytes(path)
        reclaimed = max(0, before - after)
        log.info(
            "Background vacuum of %s (%s): reclaimed %.1f MiB (%.1f MiB -> %.1f MiB)",
            slug,
            kind,
            reclaimed / 1048576,
            before / 1048576,
            after / 1048576,
        )
        return {
            "slug": slug,
            "kind": kind,
            "vacuumed": True,
            "before_bytes": before,
            "after_bytes": after,
            "reclaimed_bytes": reclaimed,
        }

    def vacuum_file(self, pid: int, slug: str, kind: str, path: Path) -> dict | None:
        if self._should_abort(slug):
            return None
        sig = _file_signature(path)
        if sig is None:
            self._checked.pop(path, None)
            return None
        if self._checked.get(path) == sig:
            return None

        with maintenance.slot(self.stop) as acquired:
            if not acquired or self._should_abort(slug):
                return None
            try:
                open_store = self._open_store(pid, kind)
                result = None
                if open_store is not None:
                    with open_store.writer_gate.hold(blocking=False) as held:
                        if not held:
                            return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "busy"}
                        if not open_store.lock.acquire(blocking=False):
                            return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "busy"}
                        try:
                            result = self._run_on_connection(open_store.conn, slug, kind, path)
                        finally:
                            open_store.lock.release()
                        if result.get("vacuumed") and hasattr(open_store, "trim_idle"):
                            open_store.trim_idle()
                else:
                    with WriterGate(path).hold(blocking=False) as held:
                        if not held:
                            return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "busy"}
                        if self._open_store(pid, kind) is not None or self._should_abort(slug):
                            return None
                        uri = path.resolve().as_uri() + "?mode=rw"
                        conn = sqlite3.connect(uri, uri=True, isolation_level=None, timeout=0)
                        try:
                            conn.execute("PRAGMA busy_timeout=0").close()
                            result = self._run_on_connection(conn, slug, kind, path)
                        finally:
                            conn.close()
                if result is not None and not result.get("interrupted") and result.get("skipped") != "busy":
                    if final_sig := _file_signature(path):
                        self._checked[path] = final_sig
                return result
            except sqlite3.OperationalError as error:
                if "locked" in str(error).lower() or "busy" in str(error).lower():
                    log.debug("Skipping background vacuum of %s (%s): database busy", slug, kind)
                    return {"slug": slug, "kind": kind, "vacuumed": False, "skipped": "busy"}
                log.warning("Background vacuum of %s (%s) failed: %s", slug, kind, error)
                return {"slug": slug, "kind": kind, "vacuumed": False, "error": str(error)}
            except (sqlite3.DatabaseError, OSError) as error:
                log.warning("Background vacuum of %s (%s) failed: %s", slug, kind, error)
                return {"slug": slug, "kind": kind, "vacuumed": False, "error": str(error)}

    def sweep_once(self) -> list[dict]:
        """Run one pass over all closed projects, largest first."""
        if self.stop.is_set() or getattr(self.net, "shutting_down", False) or self._storage_job_running():
            return []
        results = []
        seen_paths: set[Path] = set()
        for item in candidates(self.net):
            if self.stop.is_set() or getattr(self.net, "shutting_down", False):
                break
            for kind, path in item["files"]:
                seen_paths.add(path)
                if self.stop.is_set() or getattr(self.net, "shutting_down", False):
                    break
                result = self.vacuum_file(item["id"], item["slug"], kind, path)
                if result is not None:
                    results.append(result)
                    if result.get("vacuumed") and self.pause_between > 0:
                        if self.stop.wait(self.pause_between):
                            break
        # Drop cached stat signatures for removed files so memory stays bounded.
        for path in list(self._checked):
            if path not in seen_paths and not path.is_file():
                self._checked.pop(path, None)
        return results

    def _loop(self) -> None:
        from .workers import lower_priority

        lower_priority()
        if self.startup_delay > 0 and self.stop.wait(self.startup_delay):
            return
        while not self.stop.is_set():
            try:
                self.sweep_once()
            except Exception:
                log.exception("Background project vacuum sweep failed")
            if self.stop.wait(self.interval):
                return
