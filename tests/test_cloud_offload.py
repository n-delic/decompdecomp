"""The Deep permuter in the cloud: the offload worker (offload_worker.py) and the app's side (app/cloud_offload.py).

The search itself is the app's ordinary deep search, tested elsewhere; here it is a stub, so these tests check what
crosses the wire, who is let in, and that the app judges whatever comes back again before it counts.
"""
import json
import threading
from http.server import ThreadingHTTPServer

import httpx
import pytest

from decompnet import offload_worker
from decompnet.app import cloud_offload, deep_permuter
from decompnet.hosted_pack import digest, export_pack
from decompnet.network import NetworkError
from tests.test_hosted_pack import game

TOKEN = "t" * 32


@pytest.fixture
def worker(tmp_path, monkeypatch):
    """A worker on a free localhost port whose search finds `ret 0` for every function, improving its score to 1."""
    calls = []

    def search(net, slug, name, minutes, variants, log, *args, **kwargs):
        calls.append((name, minutes, variants))
        fn = net._function(name, slug)
        with net.project_store(fn["project_id"]).tx() as db:
            db.execute("UPDATE functions SET best_source=?, best_score=1 WHERE id=?", ("int found(void) { return 0; }", fn["id"]))
        return {"matched": False, "tested": 7, "reason": "Candidate limit reached"}

    monkeypatch.setattr(deep_permuter, "run", search)
    server = ThreadingHTTPServer(("127.0.0.1", 0), offload_worker.handler(offload_worker.Worker(tmp_path / "worker", TOKEN)))
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_address[1]}", calls
    server.shutdown()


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
    judged = []
    monkeypatch.setattr(net, "attempt", lambda agent, name, source, slug: judged.append((name, source)) or {"score": 1})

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
