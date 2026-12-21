"""Send a share of the Deep Permuter's work to an offload worker (offload_worker.py) on rented CPU.

The user runs the worker on any container host (docs/PERMUTER_OFFLOAD.md) and gives the app its address and token
(Deep Permuter → Cloud). A run here:
1. writes the project's verification pack (hosted_pack.py: what the judge needs, not the game's assets) and uploads it
   once per revision;
2. picks the share of open functions with saved, scored C the user chose, closest first;
3. sends one search per function, several at a time (the host starts more instances as requests arrive);
4. judges each returned C again with this app's own judge (`net.attempt`): the worker only proposes, so a remote
   machine can never put a match or a better score in the project by saying so.

ROM projects only for now (N64, PS1, PS2, PSP): packs are built for ROM mode. Project-mode consoles have a ROADMAP item.
"""
from __future__ import annotations

import json
import os
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from pathlib import Path

from ..network import NetworkError
from ..read_cache import patiently

SETTINGS = "offload.json"
SPOT_PARALLEL = 8  # a spot VM has 16 cores: at least this many searches, whatever the Cloud Run setting
PARALLEL = 8  # searches in flight at once; each is a whole function's search, so the host scales out
MAX_MINUTES = 60
CONNECT_SECONDS = 30


def _settings_path(net) -> Path:
    return Path(net.workspace) / ".decomp" / SETTINGS


def settings(net) -> dict:
    """{url, token, parallel}; the token is the user's secret and is never sent to the page, only whether one is set."""
    try:
        data = json.loads(_settings_path(net).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    return {"url": str(data.get("url") or ""), "token": str(data.get("token") or ""),
            "parallel": int(data.get("parallel") or PARALLEL)}


def public_settings(net) -> dict:
    current = settings(net)
    return {"url": current["url"], "has_token": bool(current["token"]), "parallel": current["parallel"]}


def save_settings(net, url: str, token: str | None, parallel=None) -> dict:
    url = (url or "").strip().rstrip("/")
    if url and not (url.startswith("https://") or url.startswith("http://127.0.0.1") or url.startswith("http://localhost")):
        raise NetworkError("Use the worker's https:// address (plain http only for a worker on this computer).")
    current = settings(net)
    parallel = current["parallel"] if parallel in (None, "") else int(parallel)
    if not 1 <= parallel <= 256:
        raise NetworkError("Choose from 1 to 256 searches at a time.")
    data = {"url": url, "token": current["token"] if token is None else token.strip(), "parallel": parallel}
    path = _settings_path(net)
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    part.write_text(json.dumps(data), encoding="utf-8")
    os.chmod(part, 0o600)
    part.replace(path)
    return public_settings(net)


def choose(rows: list[dict], percent: int) -> list[dict]:
    """The share of eligible functions to send, closest to matching first (the likeliest to finish there)."""
    eligible = [r for r in rows if r["status"] == "open" and r["best_source"] and r["best_score"] is not None and r["best_score"] > 0]
    eligible.sort(key=lambda r: (r["best_score"] / max(8, r["n_insns"] or 8), r["name"]))
    count = (len(eligible) * percent + 99) // 100
    return eligible[:count]


CHUNK_MINUTES = 55  # one request's search, inside a serverless host's hour, with time to hand its history back
GIVE_UP_AFTER = 8  # searches that all failed alike before a run stops
BUSY_WAITS = (2, 5, 10, 20, 30, 60, 60, 60)


class Client:
    """The worker's HTTP API."""

    def __init__(self, url: str, token: str, http=None):
        import httpx
        self.url = url.rstrip("/")
        self.stopped = threading.Event()
        self.http = http or httpx.Client(headers={"Authorization": f"Bearer {token}"},
                                         timeout=httpx.Timeout(MAX_MINUTES * 60 + 120, connect=CONNECT_SECONDS))

    def stop(self) -> None:
        """Stop: close the connections, so searches waiting on the worker end now and the worker, seeing its caller
        gone, stops searching (a stopped run went on paying for its searches until each one's time ran out)."""
        self.stopped.set()
        self.http.close()

    def _call(self, method: str, address: str, what: str, **kwargs):
        import httpx
        if self.stopped.is_set():
            raise NetworkError("Stopped.")
        try:
            return getattr(self.http, method)(f"{self.url}{address}", **kwargs)
        except (httpx.HTTPError, RuntimeError) as error:
            if self.stopped.is_set():
                raise NetworkError("Stopped.") from error
            raise NetworkError(f"Could not reach the offload worker to {what}: {error}") from error

    def _check(self, response, what: str):
        if response.status_code == 401:
            raise NetworkError("The offload worker refused the token: check it in Deep Permuter → Cloud.")
        if response.status_code >= 400 and response.status_code != 409:
            try:
                detail = response.json().get("error")
            except ValueError:
                detail = response.text[:200]
            raise NetworkError(f"The offload worker could not {what}: {detail or response.status_code}")
        return response

    def health(self) -> dict:
        return self._check(self._call("get", "/health", "check it"), "answer").json()

    def ensure_pack(self, sha: str, path: Path) -> bool:
        """Upload the pack unless the worker has it; True when it was uploaded."""
        if self._call("head", f"/v1/packs/{sha}", "check its pack").status_code == 200:
            return False
        with open(path, "rb") as body:
            self._check(self._call("put", f"/v1/packs/{sha}", "upload the project", content=body,
                                   headers={"Content-Length": str(path.stat().st_size)}), "take the project")
        return True

    def _post(self, address: str, **kwargs):
        """A POST that waits out a busy host: Cloud Run answers 429 ("Rate exceeded") while every instance it may
        start is searching, and 503 while one starts. The search is queued again, never reported as failed."""
        for wait_seconds in BUSY_WAITS:
            response = self._call("post", address, "search", **kwargs)
            if response.status_code not in (429, 503):
                return self._check(response, "search")
            if self.stopped.wait(wait_seconds):
                raise NetworkError("Stopped.")
        return self._check(response, "search")

    def search(self, sha: str, path: Path, request: dict) -> dict:
        body = {"pack": sha, **request}
        response = self._post("/v1/search", json=body)
        if response.status_code == 409:  # an instance without the pack: send it with the search, to that same request
            line = json.dumps(body).encode() + b"\n"
            response = self._post("/v1/search-with-pack", content=line + path.read_bytes(),
                                  headers={"X-Search-Length": str(len(line))})
        return response.json()


MAX_HOURS = 72
RUNS = "offload-runs.json"  # runs a restart interrupted, so the app picks them up when it is back
_runs_lock = threading.Lock()


def _runs_path(net) -> Path:
    return Path(net.workspace) / ".decomp" / RUNS


def runs(net) -> dict:
    try:
        return json.loads(_runs_path(net).read_text())
    except (OSError, ValueError):
        return {}


def _update_run(net, slug: str, change) -> None:
    with _runs_lock:
        current = runs(net)
        change(current)
        path = _runs_path(net)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=1))
        os.replace(tmp, path)


def launch(net, jobs, slug: str, plan: dict) -> str:
    """Start (or go on with) a cloud run as a job, recorded on disk until it ends: a restart cancels the job, and
    `resume` starts it again from where it was, so a short restart costs at most the searches it cut off."""
    _update_run(net, slug, lambda runs_: runs_.__setitem__(slug, plan))
    active = net.__dict__.setdefault("_offload_jobs", {})
    active[slug] = jobs.start("offload", lambda log: run(net, slug, plan["percent"], plan["minutes"], plan["variants"], log,
                                                         options=plan.get("options") or {}, hours=plan.get("hours"), plan=plan),
                              project=slug, cancel_message="Cloud run stopped. Results already judged here are saved.")
    return active[slug]


def resume(net, jobs, log=None) -> list[str]:
    """At startup: go on with every cloud run a restart (or quit) interrupted, unless its time limit has passed."""
    started = []
    for slug, plan in runs(net).items():
        if plan.get("until") and plan["until"] <= time.time():
            from . import cloud_setup
            cloud_setup.finish(net, slug)  # nothing goes on with it, so its spot VM would stay on and bill
            _update_run(net, slug, lambda runs_, slug=slug: runs_.pop(slug, None))
            continue
        if log:
            log(f"Going on with the cloud run for {slug} ({len(plan.get('finished') or [])} functions already searched)")
        try:
            started.append(launch(net, jobs, slug, plan))
        except Exception as error:  # a project gone since: nothing to go on with
            if log:
                log(f"Could not go on with the cloud run for {slug}: {error}")
            _update_run(net, slug, lambda runs_, slug=slug: runs_.pop(slug, None))
    return started


def validate(net, slug: str, percent, minutes, variants, hours=None) -> None:
    if not settings(net)["url"] or not settings(net)["token"]:
        raise NetworkError("Set the offload worker's address and token in Deep Permuter → Cloud first.")
    if isinstance(percent, bool) or not isinstance(percent, int) or not 1 <= percent <= 100:
        raise NetworkError("Choose a share from 1 to 100%.")
    if isinstance(minutes, bool) or not isinstance(minutes, int) or not 1 <= minutes <= MAX_MINUTES:
        raise NetworkError(f"Choose a time limit from 1 to {MAX_MINUTES} minutes per function.")
    if isinstance(variants, bool) or not isinstance(variants, int) or not 1 <= variants <= 1_000_000:
        raise NetworkError("Choose a variant limit from 1 to 1,000,000.")
    if hours is not None and (isinstance(hours, bool) or not isinstance(hours, (int, float)) or not 0 < hours <= MAX_HOURS):
        raise NetworkError(f"Choose a run time limit from a few minutes to {MAX_HOURS} hours, or none.")
    if net.cfg(net.project_row(slug, sync=False)).get("kind") == "fork":
        raise NetworkError("Cloud runs take ROM projects (N64, PS1, PS2, PSP) for now; this project builds from its own source tree.")


def run(net, slug: str, percent: int, minutes: int, variants: int, log, client=None, options=None, hours=None,
        plan=None) -> dict:
    """Offload `percent` of the project's eligible functions; every returned C is judged here before it counts.

    `options` are the Deep Permuter card's own (all repairs, profiles, threads...), passed to each search as they are.
    `hours` bounds the whole run: no search starts after it, and each one is given only the time left, so the
    worker is idle (and a scale-to-zero host shuts its instances down) by then.

    `plan` is the run's record on disk (`launch`): its time limit is a wall-clock one, functions it already searched
    are not sent again, and it is forgotten when the run ends, unless the app's own shutdown ended it."""
    validate(net, slug, percent, minutes, variants, hours)
    if plan is not None and hours and not plan.get("until"):
        plan["until"] = time.time() + hours * 3600  # wall-clock, so a restart doesn't give it the full time again
        _update_run(net, slug, lambda runs_: runs_.__setitem__(slug, plan) if slug in runs_ else None)
    deadline = (time.monotonic() + (plan["until"] - time.time()) if plan and plan.get("until")
                else time.monotonic() + hours * 3600 if hours else None)
    finished_before = set((plan or {}).get("finished") or [])

    def note_finished(name):
        if plan is not None:
            plan.setdefault("finished", []).append(name)
            _update_run(net, slug, lambda runs_: runs_.__setitem__(slug, plan) if slug in runs_ else None)

    try:
        return _run(net, slug, percent, minutes, variants, log, client, options, deadline, finished_before, note_finished)
    finally:
        if plan is not None and not getattr(net, "shutting_down", False):
            _update_run(net, slug, lambda runs_: runs_.pop(slug, None))  # ended, or the user stopped it


def _run(net, slug, percent, minutes, variants, log, client, options, deadline, finished_before, note_finished) -> dict:
    from . import cloud_setup
    current = settings(net)
    spot = None
    if client is None:
        spot = cloud_setup.prepare(net, log, slug)  # a spot VM: this project's own, made or started, and its tunnel
    try:
        return _search_all(net, slug, percent, minutes, variants, log, client or Client(spot or current["url"], current["token"]),
                           options, deadline, finished_before, note_finished, current, spot)
    finally:
        if spot:
            cloud_setup.finish(net, slug)


def _search_all(net, slug, percent, minutes, variants, log, client, options, deadline, finished_before, note_finished,
                current, spot) -> dict:
    from . import cloud_cost, cloud_setup
    # Which worker this is, to price its time: None for a worker of the user's own. A setup from before the address
    # was recorded (no url) is taken as the setup's worker, which it almost always is.
    target = "spot" if spot else cloud_setup.target(net) if cloud_setup.url(net) in (None, current["url"]) else None
    started = time.monotonic()
    busy = [0.0]  # seconds of searching, summed over parallel searches: what Cloud Run bills
    proj = net.project_row(slug, sync=False)
    rows = [dict(r) for r in net.project_store(proj["id"]).all(
        "SELECT name,status,best_source,best_score,n_insns,asm FROM functions WHERE project_id=? AND gone_mark IS NULL", proj["id"])]
    chosen = [row for row in choose(rows, percent) if row["name"] not in finished_before]
    if finished_before:
        log(f"Going on from before the restart: {len(finished_before)} functions already searched")
    if not chosen:
        return {"sent": 0, "improved": 0, "matched": 0, "reason": "No open function has saved, scored C to start from."}
    log(f"Preparing the project for the worker ({len(chosen)} functions to send)")
    from ..hosted_pack import digest, export_pack
    path = Path(net.workspace) / ".decomp" / "offload" / f"{slug}.sqlite3"
    export_pack(net, slug, path)
    sha = digest(path)
    log.check_cancel()
    if client.ensure_pack(sha, path):
        log("Uploaded the project's pack to the worker")
    agent, _ = net.local_agent("permuter")
    done = {"sent": 0, "improved": 0, "matched": 0, "failed": 0, "skipped": 0, "results": []}
    lock = threading.Lock()

    every = bool((options or {}).get("all_repairs"))

    def one(row):
        """One function's search. With every repair on it has no time limit of its own: it runs as chunks of at most
        CHUNK_MINUTES (a host's request limit), each carrying the last one's compiled candidates on, until the
        repairs run out, it matches, the run's own time limit comes or the user stops it."""
        source, score, history = row["best_source"], row["best_score"], None
        outcome = {"function": row["name"], "starting_score": row["best_score"], "tested": 0, "chunks": 0}
        while True:
            budget = CHUNK_MINUTES if every else minutes
            if deadline is not None:
                left = int((deadline - time.monotonic()) // 60)
                if left < 1:
                    return outcome if outcome["chunks"] else {"function": row["name"], "skipped": True}
                budget = min(budget, left)
            if log.cancel_event.is_set():
                return outcome if outcome["chunks"] else {"function": row["name"], "skipped": True}
            began = time.monotonic()
            try:
                reply = client.search(sha, path, {"function": row["name"], "source": source, "score": score,
                                                  "minutes": budget, "variants": variants, "options": dict(options or {}),
                                                  "asm": row.get("asm"), "history": history})
            finally:
                spent = time.monotonic() - began
                with lock:
                    busy[0] += spent
                if target != "spot":  # the spot VM bills for being on, recorded once at the run's end
                    cloud_cost.record(net, target, spent)
            outcome["chunks"] += 1
            outcome["tested"] += int(reply.get("tested") or 0)
            outcome["worker_score"] = reply.get("best_score")
            if reply.get("source"):
                # This app's judge decides. A paid search's answer waits out another task's build of shared metadata
                # (an error report: the whole cloud run failed on ReadPending here).
                judged = patiently(lambda source=reply["source"]: net.attempt(agent, row["name"], source, slug),
                                   check_cancel=log.check_cancel)
                if judged.get("score") is not None and judged["score"] < score:
                    source, score = reply["source"], judged["score"]  # the next chunk starts from it
                outcome["score"] = score
                outcome["matched"] = score == 0
            if not every or outcome.get("matched") or "history" not in reply:
                return outcome  # finished: not cut off by its chunk's time
            history = reply["history"]
            log(f"{row['name']}: still searching every repair after {outcome['chunks']} hour-long chunks"
                if outcome["chunks"] > 1 else f"{row['name']}: every repair takes more than an hour; going on")

    errors: dict[str, int] = {}
    wanted = max(current["parallel"], SPOT_PARALLEL) if spot else current["parallel"]
    pool = ThreadPoolExecutor(max_workers=min(wanted, len(chosen)))
    try:
        pending = {pool.submit(one, row): row for row in chosen}
        while pending:
            finished, _ = wait(pending, timeout=1, return_when=FIRST_COMPLETED)
            if log.cancel_event.is_set():
                running = sum(1 for future in pending if future.running())
                client.stop()  # without waiting out the searches already running, which could take an hour
                pool.shutdown(wait=False, cancel_futures=True)
                log(f"Stopped: {done['sent']} searches finished, {running} running ones ended, none more will be sent. "
                    "The cloud worker stops searching as their connections close, and costs nothing once idle.")
                log.check_cancel()
            for future in finished:
                row = pending.pop(future)
                if not future.cancelled() and future.exception() is None and future.result().get("skipped"):
                    done["skipped"] += 1
                    continue
                with lock:
                    done["sent"] += 1
                    try:
                        outcome = future.result()
                        note_finished(row["name"])  # searched: a restart doesn't send it again
                    except NetworkError as error:
                        done["failed"] += 1
                        outcome = {"function": row["name"], "error": str(error)}
                        errors[str(error)] = errors.get(str(error), 0) + 1
                        if errors[str(error)] == 1:  # each kind of failure once, not once per function
                            log(f"{row['name']}: {error}")
                    improved = outcome.get("score") is not None and outcome["score"] < row["best_score"]
                    done["improved"] += int(improved)
                    done["matched"] += int(bool(outcome.get("matched")))
                    done["results"].append(outcome)
                    if improved:  # the news; a search that found nothing better needs no line of its own
                        log(f"{row['name']}: " + ("matched" if outcome.get("matched") else f"{row['best_score']} → {outcome['score']}"))
                    log.progress({"phase": "Searching in the cloud", "done": done["sent"], "total": len(chosen), "improved": done["improved"],
                                  "matched": done["matched"], "failed": done["failed"]})
                    if done["sent"] >= GIVE_UP_AFTER and done["failed"] == done["sent"] and len(errors) == 1:
                        # The same failure for every function so far is the worker's, not theirs: stop paying for it.
                        for waiting in pending:
                            waiting.cancel()
                        stop = next(iter(errors))
                        client.stop()
                        raise NetworkError(f"Stopped after {done['sent']} searches all failed the same way: {stop}")
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
        on = time.monotonic() - started + cloud_setup.SPOT_IDLE_MINUTES * 60  # it powers off after its idle minutes
        if target == "spot":
            cloud_cost.record(net, target, on)
        billed = on if target == "spot" else busy[0]
        cost = cloud_cost.price(target, billed)
        done["worker_hours"] = round(billed / 3600, 2)
        done["estimated_cost"] = None if cost is None else round(cost, 2)
        log(f"Worker time this run: {billed / 3600:.1f} hours" + ("" if cost is None else f", about ${cost:.2f} at list prices (an estimate)"))
    done["reason"] = f"{done['sent']} sent, {done['improved']} improved, {done['matched']} matched" + (
        f", {done['failed']} failed" if done["failed"] else "") + (
        f", {done['skipped']} not sent before the run's time limit" if done["skipped"] else "") + "".join(
        f"\n{count} × {error}" for error, count in errors.items() if count > 1)
    return done
