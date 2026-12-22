"""The Deep permuter in the cloud: the offload worker (offload_worker.py) and the app's side (app/cloud_offload.py).

The search itself is the app's ordinary deep search, tested elsewhere; here it is a stub, so these tests check what
crosses the wire, who is let in, and that the app judges whatever comes back again before it counts.
"""
import json
import threading
import time
from http.server import ThreadingHTTPServer

import httpx
import pytest

from decompnet import offload_worker, read_cache
from decompnet.app import cloud_offload, deep_permuter
from decompnet.hosted_pack import digest, export_pack
from decompnet.network import NetworkError
from tests.test_hosted_pack import game

TOKEN = "t" * 32


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """A worker on a free localhost port whose search finds `ret 0` for every function, improving its score to 1."""
    calls, options = [], []

    def search(net, slug, name, minutes, variants, log, *args, **kwargs):
        calls.append((name, minutes, variants))
        options.append((kwargs, log.maximum_seconds))
        search.asm.append(net._function(name, slug)["asm"])
        fn = net._function(name, slug)
        with net.project_store(fn["project_id"]).tx() as db:
            db.execute("UPDATE functions SET best_source=?, best_score=1 WHERE id=?", ("int found(void) { return 0; }", fn["id"]))
        return {"matched": False, "tested": 7, "reason": "Candidate limit reached"}

    monkeypatch.setattr(deep_permuter, "run", search)
    search.options, search.asm = options, []
    server = ThreadingHTTPServer(("127.0.0.1", 0), offload_worker.handler(offload_worker.Worker(tmp_path / "worker", TOKEN)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    worker_url = f"http://127.0.0.1:{server.server_address[1]}"
    yield worker_url, calls
    server.shutdown()


@pytest.fixture
def searched(worker, monkeypatch):
    """The Deep Permuter options and time cap each stubbed search was given."""
    return deep_permuter.run.options


def _pack(tmp_path):
    net = game(tmp_path)
    path = tmp_path / "pack.sqlite3"
    export_pack(net, "game", path)
    return net, path, digest(path)


def test_a_worker_refuses_a_short_token(tmp_path):
    with pytest.raises(ValueError, match="at least 16"):
        offload_worker.Worker(tmp_path, "short")


def test_every_request_needs_the_token(worker):
    url, _ = worker
    assert httpx.get(f"{url}/health").status_code == 401
    assert httpx.get(f"{url}/health", headers={"Authorization": "Bearer wrong-token-wrong-token"}).status_code == 401
    assert httpx.post(f"{url}/v1/search", json={}).status_code == 401
    health = httpx.get(f"{url}/health", headers={"Authorization": f"Bearer {TOKEN}"}).json()
    assert health["app"] == offload_worker.APP and "toolchains" in health


def test_a_pack_is_kept_only_when_its_digest_is_its_name(tmp_path, worker):
    url, _ = worker
    _, path, sha = _pack(tmp_path)
    client = cloud_offload.Client(url, TOKEN)
    wrong = "0" * 64
    response = client.http.put(f"{url}/v1/packs/{wrong}", content=path.read_bytes())
    assert response.status_code == 400 and not (tmp_path / "worker" / "packs" / f"{wrong}.sqlite3").exists()
    assert client.ensure_pack(sha, path) is True
    assert client.ensure_pack(sha, path) is False  # already there: not sent again


def test_a_search_without_the_pack_uploads_it_and_returns_only_a_better_source(tmp_path, worker):
    url, calls = worker
    _, path, sha = _pack(tmp_path)
    client = cloud_offload.Client(url, TOKEN)
    reply = client.search(sha, path, {"function": "f3", "source": "int f3(void) { return 1; }", "score": 9,
                                      "minutes": 999, "variants": 50})
    assert reply["best_score"] == 1 and reply["source"] == "int found(void) { return 0; }" and reply["tested"] == 7
    assert calls == [("f3", offload_worker.MAX_MINUTES, 50)]  # minutes capped at a host's request limit
    no_better = client.search(sha, path, {"function": "f4", "source": "x", "score": 1, "minutes": 1, "variants": 1})
    assert "source" not in no_better


def test_a_cloud_run_judges_what_comes_back_here(tmp_path, worker, monkeypatch):
    url, calls = worker
    net = game(tmp_path)
    store = net.project_store(1)
    with store.tx() as db:  # three functions with saved, scored C; the closest goes first
        for name, score in (("f1", 40), ("f2", 2), ("f5", 8)):
            db.execute("UPDATE functions SET best_source=?, best_score=? WHERE name=?", (f"int {name}(void);", score, name))
    cloud_offload.save_settings(net, url, TOKEN, 2)
    judged, busy = [], []

    def attempt(agent, name, source, slug):
        if not busy:  # another task builds the shared metadata: waited out (an error report: the whole run failed)
            busy.append(name)
            raise read_cache.ReadPending("Shared metadata is still being prepared.")
        judged.append((name, source))
        return {"score": 1}
    monkeypatch.setattr(read_cache, "PATIENT_PAUSE", 0)
    monkeypatch.setattr(net, "attempt", attempt)

    class Log:
        cancel_event = threading.Event()
        lines = []

        def __call__(self, line):
            self.lines.append(line)

        def progress(self, value):
            pass

        def check_cancel(self):
            pass

    result = cloud_offload.run(net, "game", 60, 2, 30, Log())
    assert sorted(name for name, *_ in calls) == ["f2", "f5"]  # 60% of three, rounded up, closest first
    assert sorted(judged) == [("f2", "int found(void) { return 0; }"), ("f5", "int found(void) { return 0; }")]
    assert result["sent"] == 2 and result["improved"] == 2 and result["matched"] == 0


def test_settings_keep_the_token_private(tmp_path):
    net = game(tmp_path)
    shown = cloud_offload.save_settings(net, "https://worker.example/", "secret-token-secret", 4)
    assert shown == {"url": "https://worker.example", "has_token": True, "parallel": 4}
    path = tmp_path / ".decomp" / cloud_offload.SETTINGS
    assert path.stat().st_mode & 0o077 == 0
    assert cloud_offload.save_settings(net, "https://worker.example", None)["has_token"]  # blank keeps the token
    with pytest.raises(NetworkError, match="https"):
        cloud_offload.save_settings(net, "http://worker.example", None)


def test_a_project_mode_game_is_refused_with_a_reason(tmp_path, monkeypatch):
    net = game(tmp_path)
    cloud_offload.save_settings(net, "https://worker.example", TOKEN)
    monkeypatch.setattr(net, "cfg", lambda proj: {"kind": "fork"})
    with pytest.raises(NetworkError, match="ROM projects"):
        cloud_offload.validate(net, "game", 10, 1, 1)


def test_choose_takes_the_share_closest_to_matching():
    rows = [{"name": n, "status": s, "best_source": "c", "best_score": b, "n_insns": i}
            for n, s, b, i in (("a", "open", 50, 10), ("b", "open", 5, 10), ("c", "matched", 0, 10),
                               ("d", "open", 0, 10), ("e", "open", 20, 100))]
    assert [r["name"] for r in cloud_offload.choose(rows, 100)] == ["e", "b", "a"]
    assert [r["name"] for r in cloud_offload.choose(rows, 1)] == ["e"]
    assert json.dumps(cloud_offload.choose([], 50)) == "[]"


class _Log:
    cancel_event = threading.Event()

    def __init__(self):
        self.lines = []

    def __call__(self, line):
        self.lines.append(line)

    def progress(self, value):
        pass

    def check_cancel(self):
        pass


def _scored(tmp_path, url):
    net = game(tmp_path)
    with net.project_store(1).tx() as db:
        for name, score in (("f2", 2), ("f5", 8)):
            db.execute("UPDATE functions SET best_source=?, best_score=? WHERE name=?", (f"int {name}(void);", score, name))
    cloud_offload.save_settings(net, url, TOKEN, 1)
    return net


def test_a_cloud_search_uses_the_deep_permuters_own_options(tmp_path, worker, searched, monkeypatch):
    url, calls = worker
    net = _scored(tmp_path, url)
    monkeypatch.setattr(net, "attempt", lambda *a: {"score": 1})
    cloud_offload.run(net, "game", 100, 5, 30, _Log(), options={
        "all_repairs": True, "compiler_profiles": 3, "threads_per_function": 2, "maximum_throughput": False})
    assert [kwargs for kwargs, _ in searched] == [{"all_repairs": True, "compiler_profiles": 3, "threads_per_function": 2,
                                                   "maximum_throughput": False}] * 2
    # every repair isn't held to the card's 5 minutes: each request gets a whole chunk
    assert {seconds for _, seconds in searched} == {cloud_offload.CHUNK_MINUTES * 60}


def test_a_worker_drops_options_it_does_not_know_or_that_are_out_of_range():
    assert offload_worker.search_options({"all_repairs": "yes", "compiler_profiles": 99, "threads_per_function": 4,
                                          "shell": "rm -rf /"}) == {"threads_per_function": 4}
    assert offload_worker.search_options(None) == {}


def test_a_run_time_limit_gives_each_search_only_the_time_left_and_sends_none_after_it(tmp_path, worker, monkeypatch):
    url, calls = worker
    net = _scored(tmp_path, url)
    monkeypatch.setattr(net, "attempt", lambda *a: {"score": 1})
    clock = [1000.0]
    monkeypatch.setattr(cloud_offload.time, "monotonic", lambda: clock[0])
    original = cloud_offload.Client.search

    def search(self, sha, path, request):  # the first search uses up the run's time
        reply = original(self, sha, path, request)
        clock[0] += 3 * 60
        return reply

    monkeypatch.setattr(cloud_offload.Client, "search", search)
    result = cloud_offload.run(net, "game", 100, 10, 30, _Log(), hours=0.05)  # three minutes
    assert calls == [("f2", 3, 30)]
    assert result["sent"] == 1 and result["skipped"] == 1
    assert "not sent before the run's time limit" in result["reason"]


def test_a_run_time_limit_must_be_sensible(tmp_path):
    net = game(tmp_path)
    cloud_offload.save_settings(net, "http://127.0.0.1:1", TOKEN, 1)
    with pytest.raises(NetworkError, match="run time limit"):
        cloud_offload.validate(net, "game", 10, 5, 30, hours=0)
    with pytest.raises(NetworkError, match="run time limit"):
        cloud_offload.validate(net, "game", 10, 5, 30, hours=500)


def test_only_the_named_proprietary_compilers_go_in_the_image(monkeypatch):
    import runpy
    from pathlib import Path

    from decompnet import toolchains
    installed = []
    monkeypatch.setattr(toolchains, "install", lambda tid, accept_license=False, log=print: installed.append((tid, accept_license)))
    script = str(Path(__file__).parents[1] / "packaging" / "offload" / "install_free.py")
    monkeypatch.delenv("ACCEPT_PROPRIETARY", raising=False)
    runpy.run_path(script)
    assert not any(toolchains.get(tid).proprietary for tid, _ in installed)
    installed.clear()
    monkeypatch.setenv("ACCEPT_PROPRIETARY", "ido")
    runpy.run_path(script)
    accepted = {tid for tid, accepted in installed if accepted}
    assert "ido-7.1" in accepted and all(tid.startswith("ido-") for tid in accepted)


def test_the_search_gets_the_functions_disassembly_which_the_pack_leaves_out(tmp_path, worker):
    """A real cloud run: every search failed at once ("expected string or bytes-like object, got 'NoneType'")
    because the search reads the disassembly the judge's pack doesn't carry."""
    url, calls = worker
    _, path, sha = _pack(tmp_path)
    cloud_offload.Client(url, TOKEN).search(sha, path, {"function": "f3", "source": "int f3(void);", "score": 9,
                                                         "minutes": 1, "variants": 5, "asm": "glabel f3\n jr $ra"})
    assert deep_permuter.run.asm == ["glabel f3\n jr $ra"]


def test_a_new_instance_gets_the_pack_in_the_same_request_as_the_search(tmp_path, worker):
    """Cloud Run sends each request to any instance: an upload, then a search, can reach two different ones."""
    url, calls = worker
    _, path, sha = _pack(tmp_path)
    sent = []

    class Spy(httpx.Client):
        def post(self, address, **kwargs):
            sent.append(address.rsplit("/", 1)[1])
            return super().post(address, **kwargs)

    client = cloud_offload.Client(url, TOKEN, http=Spy(headers={"Authorization": f"Bearer {TOKEN}"}))
    reply = client.search(sha, path, {"function": "f3", "source": "x", "score": 9, "minutes": 1, "variants": 5})
    assert sent == ["search", "search-with-pack"] and reply["best_score"] == 1
    client.search(sha, path, {"function": "f4", "source": "x", "score": 9, "minutes": 1, "variants": 5})
    assert sent[2:] == ["search"]  # that instance keeps it


def test_a_busy_host_is_waited_out_not_reported_as_a_failure(monkeypatch):
    monkeypatch.setattr(cloud_offload.time, "sleep", lambda seconds: None)
    answers = [429, 503, 200]

    def reply(request):
        status = answers.pop(0)
        return httpx.Response(status, json={"error": "Rate exceeded."} if status != 200 else {"best_score": 3})

    client = cloud_offload.Client("https://w.example", TOKEN, http=httpx.Client(transport=httpx.MockTransport(reply)))
    assert client.search("a" * 64, None, {"function": "f"}) == {"best_score": 3}


def test_a_run_whose_searches_all_fail_alike_stops_and_says_why_once(tmp_path, worker, monkeypatch):
    url, calls = worker
    net = game(tmp_path)
    with net.project_store(1).tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void);', best_score=5")
    cloud_offload.save_settings(net, url, TOKEN, 1)

    def broken(self, sha, path, request):
        raise NetworkError("The offload worker could not search: broken")

    monkeypatch.setattr(cloud_offload.Client, "search", broken)
    monkeypatch.setattr(cloud_offload, "GIVE_UP_AFTER", 2)
    log = _Log()
    with pytest.raises(NetworkError, match="Stopped after 2 searches all failed the same way: .*broken"):
        cloud_offload.run(net, "game", 100, 1, 5, log)
    assert sum("broken" in line for line in log.lines) == 1


class _Cache:
    """deep_cache's client, in memory: what a chunk compiled, by function."""

    def __init__(self):
        self.rows = {}

    def flush(self):
        pass

    def misses(self, fid):
        return [(signature, outcome, None) for signature, (outcome, _) in self.rows.get(fid, {}).items()]

    def get(self, fid, signatures):
        return {signature: self.rows[fid][signature] for signature in signatures if signature in self.rows.get(fid, {})}

    def put(self, rows, mode="miss"):
        for fid, signature, outcome, reason, feedback in rows:
            self.rows.setdefault(fid, {})[signature] = (outcome, feedback)


def test_an_unfinished_chunk_hands_its_compiled_candidates_on():
    first, second = _Cache(), _Cache()
    first.put([(7, "deep-v1:a", "miss", "", '{"score": 9}'), (7, "deep-v1:b", "failed", "", '{"score": null}')])
    history = offload_worker.save_history(first, 7)
    assert offload_worker.load_history(second, 7, history) == 2
    assert second.rows == first.rows
    assert offload_worker.load_history(second, 7, None) == 0


def test_every_repair_runs_as_hour_chunks_until_its_repairs_run_out(tmp_path, monkeypatch):
    """Every repair has no time limit of its own: a serverless host ends a request within the hour, so the search
    goes on in chunks, each from the last one's best C and with its compiled candidates."""
    net = game(tmp_path)
    with net.project_store(1).tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void);', best_score=5 WHERE name='f2'")
        db.execute("UPDATE functions SET best_source=NULL, best_score=NULL WHERE name!='f2'")
    cloud_offload.save_settings(net, "http://127.0.0.1:1", TOKEN, 1)
    sent, replies = [], [
        {"best_score": 3, "source": "int f(void) { return 3; }", "tested": 40, "history": "h1"},
        {"best_score": 3, "tested": 30, "history": "h2"},
        {"best_score": 2, "source": "int f(void) { return 2; }", "tested": 5},  # its repairs ran out
    ]

    class Client:
        def ensure_pack(self, sha, path):
            return False

        def search(self, sha, path, request):
            sent.append(request)
            return replies[len(sent) - 1]

    monkeypatch.setattr(net, "attempt", lambda agent, name, source, slug: {"score": int(source.split("return ")[1][0])})
    log = _Log()
    result = cloud_offload.run(net, "game", 100, 10, 30, log, client=Client(), options={"all_repairs": True})
    assert [r["minutes"] for r in sent] == [cloud_offload.CHUNK_MINUTES] * 3  # not the card's 10 minutes
    assert [r["history"] for r in sent] == [None, "h1", "h2"]
    assert [r["score"] for r in sent] == [5, 3, 3] and sent[1]["source"] == "int f(void) { return 3; }"
    assert result["results"][0]["chunks"] == 3 and result["results"][0]["score"] == 2 and result["improved"] == 1


def test_without_every_repair_a_search_is_one_request(tmp_path, monkeypatch):
    net = game(tmp_path)
    with net.project_store(1).tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void);', best_score=5 WHERE name='f2'")
        db.execute("UPDATE functions SET best_source=NULL, best_score=NULL WHERE name!='f2'")
    cloud_offload.save_settings(net, "http://127.0.0.1:1", TOKEN, 1)
    sent = []

    class Client:
        def ensure_pack(self, sha, path):
            return False

        def search(self, sha, path, request):
            sent.append(request)
            return {"best_score": 5, "tested": 3, "history": "h"}

    cloud_offload.run(net, "game", 100, 10, 30, _Log(), client=Client())
    assert [r["minutes"] for r in sent] == [10]


def test_stop_closes_running_searches_without_waiting(tmp_path):
    """A stopped run used to wait for each running search to end on the worker (up to an hour, billed)."""
    import threading
    import time as clock

    from decompnet.app import cloud_offload
    started, released = threading.Event(), threading.Event()

    class Http:
        def close(self):
            released.set()

    client = cloud_offload.Client("http://worker", "t", http=Http())

    def hang(*_args, **_kwargs):
        started.set()
        released.wait(30)
        raise RuntimeError("closed")
    client.http.post = hang
    began = clock.monotonic()
    threading.Timer(0.2, client.stop).start()
    try:
        client.search("sha", tmp_path / "p", {})
    except cloud_offload.NetworkError as error:
        assert "Stopped" in str(error)
    assert clock.monotonic() - began < 5 and started.is_set()


def test_worker_notices_its_caller_leaving():
    import socket
    import threading

    from decompnet.offload_worker import watch_caller
    ours, theirs = socket.socketpair()
    cancel, done = threading.Event(), threading.Event()
    thread = threading.Thread(target=watch_caller, args=(ours, cancel, done, 0.05))
    thread.start()
    theirs.close()
    assert cancel.wait(5)
    done.set(); thread.join(5)
    ours.close()


def test_worker_stops_when_idle_and_not_while_searching(tmp_path):
    """A spot VM powers off once the worker exits, so it must exit after a run ends and never during a search."""
    import threading

    from decompnet.offload_worker import Idle, stop_when_idle
    idle = Idle()
    idle.begin()
    idle.last -= 3600
    assert idle.idle_for() == 0.0  # a search running for an hour is not idle
    idle.end()
    idle.last -= 120
    stopped = threading.Event()

    class Server:
        def shutdown(self):
            stopped.set()
    beat = tmp_path / "heartbeat"
    stop_when_idle(Server(), idle, 1, every=0.01, heartbeat=beat)
    assert stopped.is_set()
    assert beat.exists()  # what the VM's start script watches, for a worker too stuck to run this


def test_a_worker_with_a_search_stuck_past_its_time_exits_so_its_vm_powers_off():
    """A frozen search never ends: counted as working, it kept a spot VM on for eleven idle hours."""
    from decompnet.offload_worker import HUNG_GRACE, Idle, stop_when_idle
    idle = Idle()
    key = idle.begin(600)
    assert not idle.hung()
    idle.searches[key] -= 600 + HUNG_GRACE + 1
    assert idle.hung() and idle.idle_for() == 0.0
    exits = []
    stop_when_idle(object(), idle, 15, every=0.01, exit=exits.append)
    assert exits == [3]


def test_a_cloud_run_records_its_worker_time_and_prices_it(tmp_path, monkeypatch):
    """Google has no live spending API, so the card estimates from the time searches ran (cloud_cost.py)."""
    from decompnet.app import cloud_cost, cloud_setup
    net = game(tmp_path)
    with net.project_store(1).tx() as db:
        db.execute("UPDATE functions SET best_source='int f(void);', best_score=5 WHERE name='f2'")
        db.execute("UPDATE functions SET best_source=NULL, best_score=NULL WHERE name!='f2'")
    cloud_offload.save_settings(net, "https://worker.example", TOKEN, 1)
    cloud_setup._write_state(net, target="run", url="https://worker.example")
    clock = [0.0]
    monkeypatch.setattr(cloud_offload.time, "monotonic", lambda: clock[0])

    class Client:
        def ensure_pack(self, sha, path):
            return False

        def search(self, sha, path, request):
            clock[0] += 1800  # the search takes half an hour
            return {"best_score": 5, "tested": 3}

    result = cloud_offload.run(net, "game", 100, 10, 30, _Log(), client=Client())
    assert result["worker_hours"] == 0.5  # the search's 1,800 seconds, not the whole run's
    assert result["estimated_cost"] == round(1800 * (4 * 0.000024 + 8 * 0.0000025), 2)
    month = cloud_cost.summary(net)
    assert month["hours"] == 0.5 and month["cost"] == result["estimated_cost"] and month["free"] == month["cost"]


def test_cloud_cost_prices_each_worker_its_own_way(tmp_path):
    from decompnet.app import cloud_cost

    class Net:
        workspace = tmp_path
    now = 1_800_000_000
    cloud_cost.record(Net, "run", 3600, now)
    cloud_cost.record(Net, "spot", 7200, now)
    cloud_cost.record(Net, None, 3600, now)
    month = cloud_cost.summary(Net, now)
    assert month["hours"] == 4.0 and month["unpriced_hours"] == 1.0  # a worker of the user's own has no known price
    assert month["cost"] == round(3600 * 0.000116 + 2 * cloud_cost.SPOT_HOUR + cloud_cost.SPOT_DISK_MONTH, 2)
    assert cloud_cost.summary(Net, now + 40 * 86400)["hours"] == 0  # a new month starts at nothing
    # Past the free allowance's 12.5 hours, only those hours are covered.
    assert abs(cloud_cost.free_allowance(20 * 3600) - 45_000 * 0.000116) < 1e-9


def test_a_run_a_restart_cut_short_goes_on_without_resending_what_it_searched(tmp_path, monkeypatch):
    """A restart cancels the run's job; the record on disk keeps it, and startup goes on with the rest."""
    net = _scored(tmp_path, "http://127.0.0.1:1")
    sent = []

    class Client:
        def ensure_pack(self, sha, path):
            return False

        def search(self, sha, path, request):
            sent.append(request["function"])
            if len(sent) == 2 and getattr(net, "shutting_down", None) is None:
                net.shutting_down = True  # the app restarts during the second search, which never answers
                raise RuntimeError("cut off")
            return {"best_score": 9, "tested": 1}

    plan = {"percent": 100, "minutes": 5, "variants": 30, "options": {}, "hours": 2}
    cloud_offload._update_run(net, "game", lambda r: r.__setitem__("game", plan))
    with pytest.raises(RuntimeError):
        cloud_offload.run(net, "game", 100, 5, 30, _Log(), client=Client(), hours=2, plan=plan)
    kept = cloud_offload.runs(net)["game"]
    assert kept["until"] > time.time() + 3600 and kept["finished"] == sent[:1]  # kept: the shutdown ended it
    net.shutting_down = False
    first = list(sent)
    cloud_offload.run(net, "game", 100, 5, 30, _Log(), client=Client(), hours=2, plan=kept)
    assert sent[len(first):] == first[1:]  # only the one cut off is sent again
    assert "game" not in cloud_offload.runs(net)  # finished: forgotten


def test_resume_starts_each_recorded_run_and_drops_expired_ones(tmp_path, monkeypatch):
    net = _scored(tmp_path, "http://127.0.0.1:1")
    cloud_offload._update_run(net, "game", lambda r: r.update(
        game={"percent": 100, "minutes": 5, "variants": 30, "until": time.time() + 600},
        old={"percent": 100, "minutes": 5, "variants": 30, "until": time.time() - 1}))
    started = []

    class Jobs:
        def start(self, kind, fn, **kw):
            started.append(kw["project"])
            return "j1"

    from decompnet.app import cloud_setup
    deleted = []
    monkeypatch.setattr(cloud_setup, "finish", lambda net, slug: deleted.append(slug))
    assert cloud_offload.resume(net, Jobs()) == ["j1"] and started == ["game"]
    assert deleted == ["old"]  # its spot VM has no run left to end it
    assert set(cloud_offload.runs(net)) == {"game"}


def test_spot_runs_fill_the_vm():
    from decompnet.app import cloud_offload
    assert cloud_offload.SPOT_PARALLEL >= 8


def test_interrupted_cloud_runs_go_on_before_startup_maintenance():
    """A spot VM bills while it waits: the resume runs in the resume-work thread, not the quiet-gated startup queue."""
    from pathlib import Path
    source = (Path(__file__).parents[1] / "src/decompnet/app/server.py").read_text()
    assert "Go on with interrupted cloud runs" not in source
    body = source[source.index("def resume_work"):]
    assert body.index("cloud_offload.resume(") < body.index("net.source_queue.resume()")


def test_an_arm_image_gets_only_the_compilers_with_linux_arm_builds(monkeypatch, tmp_path):
    """Cloud Build writes the manifest on x86-64 for an arm64 image too: TARGET_PLATFORM picks the image's compilers,
    and names the platform so the two images' compilers layers never share a name."""
    import json
    import runpy
    from pathlib import Path

    from decompnet import toolchains
    monkeypatch.setattr(toolchains, "current_platform", toolchains.current_platform)  # restored after the test
    script = str(Path(__file__).parents[1] / "packaging" / "offload" / "install_free.py")
    monkeypatch.setenv("ACCEPT_PROPRIETARY", "ido,sn")
    monkeypatch.setenv("TARGET_PLATFORM", "linux-aarch64")
    out = tmp_path / "manifest.json"
    monkeypatch.setattr("sys.argv", ["install_free.py", "--manifest", str(out)])
    with pytest.raises(SystemExit):
        runpy.run_path(script)
    manifest = json.loads(out.read_text())
    assert manifest["platform"] == "linux-aarch64"
    assert {"gcc-2.7.2-kmc", "ido-7.1", "ido-5.3", "binutils-mips", "m2c"} <= set(manifest["packs"])
    assert not any(tid.startswith("sn-n64") or tid.endswith("-psx") for tid in manifest["packs"])
