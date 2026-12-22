"""Talk to the Rust ROM judge from a local desktop attempt worker."""

import atexit
import hashlib
import json
import subprocess
import threading
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import asdict
from pathlib import Path

from .. import compiler, scoring
from ..app import mcp_gateway
from ..elfobj import FunctionObj, Reloc, unmangle
from ..hostenv import NO_WINDOW
from . import verifier_link
from .symbols import AUTO_NAME


def _identity(path):
    try:
        stat = path.stat()
    except FileNotFoundError:
        return None
    return stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns


def image_identity(root, image):
    root = Path(root)
    manifest = root / "memory_regions.json"
    manifest_id = _identity(manifest)
    payload_id = _identity(root / json.loads(manifest.read_bytes())["file"]) if manifest_id else None
    return _identity(root / image), manifest_id, payload_id


# The Rust judge's project inputs, by project: shared by every judge, since judges move between projects.
MAX_PROJECT_INPUTS = 16
MAX_PROJECT_INPUT_BYTES = 256 << 20
_project_inputs = OrderedDict()  # (root, config) -> (identity, symbols, base inputs, base key, JSON size)
_project_inputs_lock = threading.Lock()


def project_inputs(read, symbols):
    """The project's inputs and their key for the function `read` is for.

    The symbol part is built and hashed once per symbol table, project and image: copying every symbol into two dicts
    and hashing their JSON takes about 5 ms for a game with 12,000 symbols, and linking asked for it on every candidate
    (#5620). It used to be cached in each judge, one project at a time, but judges are a pool shared by every project:
    with ten games' autopilots running, a judge seldom met the project it last saw, so most links rebuilt it, holding
    the GIL in `json.dumps` while a hundred threads waited. It is cached here by project instead.

    `slot_images` (#5890) are the function's own: the data of the RAM-slot bank or jump table its code is in. They
    are added per call and are part of the key, so a judge that last linked another bank's function is sent the
    inputs again (the per-judge cache, keyed by the project alone, gave the next function the last one's banks).
    The image files' identities (a stat each) are still read every time, so a rebuilt image is noticed; a table changed
    in place (`add`, `rename`) changes its counts or is a new table after the engine's generation bump."""
    project = read.project
    root, config = str(project["root"]), project["config"]
    cfg = read.net.cfg(project)
    images = image_identity(root, cfg["rom"]["file"])
    identity = (len(symbols.by_name), len(symbols.by_addr), images)
    entry_key = (root, config)
    with _project_inputs_lock:
        cached = _project_inputs.get(entry_key)
        if cached is not None and cached[0] == identity and cached[1] is symbols:
            _project_inputs.move_to_end(entry_key)
        else:
            cached = None
    if cached is None:
        base = read.base_inputs(symbols)
        encoded = json.dumps((base, images), sort_keys=True).encode()
        # (the table is held, so a new table is never mistaken for it)
        cached = (identity, symbols, base, hashlib.sha256(encoded).hexdigest(), len(encoded))
        with _project_inputs_lock:
            _project_inputs[entry_key] = cached
            _project_inputs.move_to_end(entry_key)
            total = sum(item[4] for item in _project_inputs.values())
            while len(_project_inputs) > 1 and (len(_project_inputs) > MAX_PROJECT_INPUTS
                                                or total > MAX_PROJECT_INPUT_BYTES):
                total -= _project_inputs.popitem(last=False)[1][4]
    slots = read.slot_images()
    key = hashlib.sha256(f"{cached[3]}:{json.dumps(slots)}".encode()).hexdigest()
    return {**cached[2], "slot_images": slots}, key


def preferred_key(read, symbols):
    """The project key a judge for `read` will be sent, so the pool can hand out one already holding it; None when the
    inputs can't be read (the link then declines, as before)."""
    if not isinstance(read, verifier_link.PackReader):
        return None
    try:
        return project_inputs(read, symbols)[1]
    except (OSError, ValueError, KeyError, TypeError):
        return None


class RustJudge:
    def __init__(self, program=None):
        self.program = program
        self.process = None
        self.project_key = None
        self.available = True

    def close(self):
        process, self.process = self.process, None
        self.project_key = None
        if process is None:
            return
        try:
            process.stdin.close()
        except OSError:
            pass
        try:
            process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()
        process.stdout.close()

    def _write(self, message):
        self.process.stdin.write(json.dumps(message) + "\n")
        self.process.stdin.flush()

    def _request(self, action, request, lookup=None):
        self._write({"action": action, "request": request})
        while True:
            reply = json.loads(self.process.stdout.readline())
            if "rom_lookup" not in reply or lookup is None:
                return reply["result"]
            try:
                value = lookup(reply["rom_lookup"])
            except Exception:
                # End the in-flight request before retrying in Python, which reports the reader's error.
                self._write({"error": "desktop ROM lookup failed"})
            else:
                self._write({"rom_value": value})

    def _exchange(self, action, request, lookup=None):
        if not self.available:
            return None
        try:
            if self.process is None:
                program = self.program or mcp_gateway.program()
                if program is None:
                    self.available = False
                    return None
                self.process = subprocess.Popen(
                    [str(program.resolve()), "desktop-judge"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                    creationflags=NO_WINDOW, encoding="utf-8",
                )
                if self._request("ping", {}) != 4:  # 4: a voted base places a datum only where the ROM can hold it
                    self.available = False
                    self.close()
                    return None
        except (OSError, ValueError, KeyError):
            self.available = False
            self.close()
            return None
        try:
            return self._request(action, request, lookup)
        except KeyError:  # Rust declined this input. The Python judge can handle it.
            return None
        except (OSError, ValueError):
            self.close()
            return None

    def link(self, obj, target, symbols, read):
        if not self.available:
            return None
        if not isinstance(read, verifier_link.PackReader):
            def exchange(action, request, lookup):
                return self._exchange(action, {**request, "callback_reader": True}, lookup)

            return verifier_link.link_rom(obj, target, symbols, read, exchange)
        return verifier_link.link_rom(obj, target, symbols, read,
                                      lambda action, request, _: self._project_request(action, request, symbols, read))

    def _project_inputs(self, read, symbols):
        return project_inputs(read, symbols)

    def _project_request(self, action, request, symbols, read):
        try:
            inputs, key = self._project_inputs(read, symbols)
        except (OSError, ValueError, KeyError, TypeError):
            return None
        request["project_key"] = key
        if key != self.project_key:
            request["project_inputs"] = inputs
        result = self._exchange(action, request)
        if result is not None:
            self.project_key = key
        return result

    def _batch_request(self, action, payload, target, canonical, symbols, read, overlay):
        if not scoring.native_mips_comparison(canonical, canonical):
            return None
        plan = asdict(target)
        plan["code"] = target.code.hex()
        request = {**payload, "target": plan, "comparison": verifier_link.comparison_input(canonical),
                   "overlay": overlay, "align_branches": scoring.ALIGN_BRANCH_TARGETS}
        if overlay is None:
            request["rom_offset"] = read.function["rom_offset"]
            return self._project_request(action, request, symbols, read)
        return self._exchange(action, request)

    @staticmethod
    def _summary(row, target, canonical):
        if row is None:
            return None
        candidate = FunctionObj(target.name, canonical.arch, target.big_endian, bytes.fromhex(row["code"]),
                                [Reloc.from_json(item) for item in row["relocs"]])
        score = 0 if row["exact"] else max(1, row["score"])
        # Older downloaded gateways return the raw symbolic score. Repair only
        # proven identical literal words here, so both batch paths agree with
        # the ordinary ROM linker without requiring a gateway update.
        from . import match
        if type(target) is match.RomTarget:
            shown = match.equivalent_literal_relocs(canonical, candidate, clean=row["clean"])
            if shown is not candidate:
                candidate = shown
                # The batch already holds a gateway slot. Do not request a second
                # one: concurrent batches could otherwise exhaust the pool.
                score = 0 if row["exact"] else max(1, scoring.score(canonical, candidate, native=False).score)
        diff = scoring.DiffResult(score, row["max_score"], [], row["exact"])
        return candidate, diff, row["clean"]

    def batch(self, objects, target, canonical, symbols, read, overlay=None):
        known = (lambda name: name == target.name) if overlay is not None else (
            lambda name: name in symbols.by_name or bool(AUTO_NAME.match(name)))
        payload = {"objects": [unmangle(obj, known).hex() for obj in objects]}
        reply = self._batch_request("judge_mips_batch", payload, target, canonical, symbols, read, overlay)
        if not isinstance(reply, list) or len(reply) != len(objects):
            return None
        return [self._summary(row, target, canonical) for row in reply]

    def combined(self, obj, count, target, canonical, symbols, read, overlay=None):
        payload = {"object": obj.hex(), "count": count}
        reply = self._batch_request("judge_mips_combined", payload, target, canonical, symbols, read, overlay)
        if not isinstance(reply, list) or len(reply) != count:
            return None
        rows = []
        for slot, row in enumerate(reply):
            status = row["status"]
            if status in ("local", "missing"):
                rows.append((status, None, None))
            elif status == "ready":
                suffix = row["suffix"]
                expected = f"__b{slot}".encode() + b"\0"
                if suffix < 0 or obj[suffix:suffix + len(expected)] != expected:
                    return None
                rows.append((status, suffix, self._summary(row["judgment"], target, canonical)))
            else:
                return None
        return rows

    def data(self, plan, lookup):
        return self._exchange("rom_data_mips", plan, lookup)

    def link_overlay(self, obj, name, target, info):
        return verifier_link.link_overlay(obj, name, target, info, self._exchange)

    def diff(self, target, candidate, *, details=True):
        if not scoring.native_mips_comparison(target, candidate):
            return None
        result = verifier_link.compare_mips(target, candidate, scoring.ALIGN_BRANCH_TARGETS, self._exchange,
                                           details=details, summary=not details)
        if result is None or "rows" not in result:
            return None
        result["rows"] = [tuple(row) for row in result["rows"]]
        return scoring.DiffResult(**result)


class JudgePool:
    """The direct judges, most recently used first (each keeps its last project's snapshot warm).

    Sized to the compiler slots: with a fixed 4, a user's compiler comparison (4 workers) and the Deep Permuter's
    preflights queued for judges while the compilers and the judges themselves sat idle. Background threads
    (`compiler.is_background`) leave the last free judge for work the user started, so a click never waits behind
    the permuter for one."""

    def __init__(self, size, reserve=1, make=None):
        self.size, self.reserve = max(1, size), max(0, min(reserve, size - 1))
        self._make = make or RustJudge
        self._free, self._made = [], 0
        self._condition = threading.Condition()

    def _available(self, background):
        free = len(self._free) + (self.size - self._made)
        return free > (self.reserve if background else 0)

    def take(self, background=False, prefer=None):
        """A free judge, preferring one whose Rust process already holds the project snapshot `prefer` (a project key):
        any other has to be sent the whole project again. Without one, the judge left free longest, so the judges
        warm for other projects stay warm (ten games' autopilots share this pool)."""
        with self._condition:
            self._condition.wait_for(lambda: self._available(background))
            if self._free:
                if prefer is None:
                    return self._free.pop()
                for index in range(len(self._free) - 1, -1, -1):
                    if getattr(self._free[index], "project_key", None) == prefer:
                        return self._free.pop(index)
                return self._free.pop(0)
            self._made += 1
        judge = self._make()
        atexit.register(judge.close)
        return judge

    def give(self, judge):
        with self._condition:
            self._free.append(judge)
            self._condition.notify_all()


# Direct checks can run on search and export threads outside the attempt-worker pool.
# Bound the number of live processes and retain their project snapshots between checks.
_direct_pool = JudgePool(compiler.concurrency_limit())


@contextmanager
def direct_judge(prefer=None):
    program = mcp_gateway.program()
    if program is None:
        yield None
        return
    judge = _direct_pool.take(compiler.is_background(), prefer)
    try:
        if judge.program != program:
            judge.close()
            judge.program = program
            judge.available = True
        yield judge
    except BaseException:
        judge.close()
        raise
    finally:
        _direct_pool.give(judge)


def direct_link(obj, target, symbols, read):
    with direct_judge(preferred_key(read, symbols)) as judge:
        return judge.link(obj, target, symbols, read) if judge is not None else None


def direct_overlay(obj, name, code, info):
    with direct_judge() as judge:
        return judge.link_overlay(obj, name, code, info) if judge is not None else None


def direct_diff(target, candidate, *, details=True):
    with direct_judge() as judge:
        return judge.diff(target, candidate, details=details) if judge is not None else None


def direct_evidence(target, candidate, align_branches):
    with direct_judge() as judge:
        if judge is None:
            return None
        return verifier_link.compare_mips(target, candidate, align_branches, judge._exchange)
