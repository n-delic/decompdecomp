import json
import socket
import stat
from types import SimpleNamespace

import pytest

from decompnet.app import lend, lend_pairing, mcp_gateway, remote_judge
from decompnet.network import NetworkError


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def running_host(tmp_path, monkeypatch, workers=1):
    host = lend.LendHost(tmp_path)
    monkeypatch.setattr(lend.LendHost, "running", lambda self: True)
    monkeypatch.setattr(lend.LendHost, "workers", lambda self: [{"connected": True}] * workers)
    host.local = "http://100.64.0.1:6491"
    (tmp_path / "lend-host").mkdir()
    (tmp_path / "lend-host" / "admin-token").write_text("dd_admin")
    return host


def test_searches_stay_local_until_a_lent_computer_is_connected(tmp_path, monkeypatch):
    host = running_host(tmp_path, monkeypatch, workers=0)
    published = []
    monkeypatch.setattr("decompnet.hosted_export.publish", lambda *a, **k: published.append(a) or {"pack_sha256": "ab"})
    assert host.judge_settings(object(), "game") is None
    assert published == []


def test_the_pack_is_published_once_for_a_while_and_a_failure_is_not_retried_at_once(tmp_path, monkeypatch):
    host = running_host(tmp_path, monkeypatch)
    published = []
    monkeypatch.setattr("decompnet.hosted_export.publish",
                        lambda net, slug, server, token, log: published.append((slug, server, token)) or {"pack_sha256": "ab" * 32})
    clock = [1000.0]
    monkeypatch.setattr(lend.time, "monotonic", lambda: clock[0])
    first = host.judge_settings(object(), "game")
    assert first == {"server": "http://100.64.0.1:6491", "remote": "game", "token": "dd_admin", "pack_sha256": "ab" * 32}
    assert host.judge_settings(object(), "game") == first
    assert published == [("game", "http://100.64.0.1:6491", "dd_admin")]
    clock[0] += lend.REPUBLISH_SECONDS + 1
    host.judge_settings(object(), "game")
    assert len(published) == 2

    def refuse(*args, **kwargs):
        raise RuntimeError("Only ROM projects export")

    monkeypatch.setattr("decompnet.hosted_export.publish", refuse)
    assert host.judge_settings(object(), "fork-game") is None
    monkeypatch.setattr("decompnet.hosted_export.publish", lambda *a, **k: pytest.fail("retried at once"))
    assert host.judge_settings(object(), "fork-game") is None


def test_remote_judge_uses_the_lent_computers_when_no_settings_file_is_set(tmp_path, monkeypatch):
    monkeypatch.delenv("DECOMP_REMOTE_JUDGES", raising=False)
    lent = SimpleNamespace(judge_settings=lambda net, slug: {"server": "http://h:1", "remote": slug, "token": "t",
                                                            "pack_sha256": "a" * 64})
    net = SimpleNamespace(_context=lambda *_: {"header": "h"}, lend=lent, local_verifiers=None)
    fn = {"project_id": 1, "unit": "", "name": "f"}
    judge = remote_judge.RemoteJudge.configured(net, "game", fn, {"slug": "game"})
    assert judge.url == "http://h:1/v1/p/game/judge-trials"
    assert remote_judge.RemoteJudge.configured(SimpleNamespace(), "game", fn, {"slug": "game"}) is None


def test_a_lender_needs_a_pairing_and_passes_its_token_in_the_environment_only(tmp_path, monkeypatch):
    lender = lend.Lender(tmp_path)
    with pytest.raises(NetworkError, match="isn't paired"):
        lender.start("http://studio:6491")
    lend_pairing.write_pairs(tmp_path, [{"server": "http://studio:6491", "token": "dd_secret", "name": "laptop"}])
    monkeypatch.setattr(lend.mcp_gateway, "program", lambda: tmp_path / "gateway")
    seen = {}

    class Child:
        pid = 1234
        stdin = SimpleNamespace(close=lambda: seen.setdefault("closed", True))

        def poll(self):
            return None

        def wait(self, timeout=None):
            return 0

    def popen(command, **kwargs):
        seen.update(command=command, env=kwargs["env"])
        return Child()

    monkeypatch.setattr(lend.subprocess, "Popen", popen)
    monkeypatch.setattr(lend.os, "setpriority", lambda *a: seen.setdefault("niceness", a), raising=False)
    assert lender.start("http://studio:6491/", slots=3) == {"running": True, "server": "http://studio:6491"}
    assert seen["env"]["DECOMP_VERIFIER_TOKEN"] == "dd_secret"
    assert "dd_secret" not in " ".join(seen["command"])
    assert seen["command"][seen["command"].index("--slots") + 1] == "3"
    assert "--trials-only" in seen["command"] and "--parent-pipe" in seen["command"]
    assert "--idle-exit" not in seen["command"]  # a lent computer stays until it is stopped
    assert seen["niceness"][2] == 10
    lender.stop()
    assert seen["closed"] and lender.status() == {"running": False, "server": ""}


def test_the_status_never_carries_a_token(tmp_path):
    lend_pairing.write_pairs(tmp_path, [{"server": "http://studio:6491", "token": "dd_secret", "name": "laptop",
                                         "paired_at": 5.0}])
    status = lend.Lend(tmp_path).status()
    assert status["pairs"] == [{"server": "http://studio:6491", "name": "laptop", "paired_at": 5.0}]
    assert "dd_secret" not in json.dumps(status)


def test_starting_without_tailscale_says_how_to_fix_it(tmp_path, monkeypatch):
    monkeypatch.setattr(lend.mcp_gateway, "program", lambda: tmp_path / "gateway")
    monkeypatch.setattr(lend.collab, "tailscale_self", lambda: None)
    with pytest.raises(NetworkError, match="Tailscale"):
        lend.LendHost(tmp_path).start()


@pytest.mark.skipif(mcp_gateway.built() is None, reason="needs a built gateway program (the tests turn it off by default)")
def test_a_real_host_pairs_a_second_computer_with_a_code(tmp_path, monkeypatch):
    monkeypatch.setattr(lend.mcp_gateway, "program", mcp_gateway.built)
    port = free_port()
    monkeypatch.setattr(lend, "PORT", port)
    monkeypatch.setattr(lend.collab, "tailscale_self", lambda: ("", ["127.0.0.1"]))
    host = lend.LendHost(tmp_path / "host")
    (tmp_path / "host").mkdir()
    try:
        assert host.start()["running"]
        assert stat.S_IMODE((tmp_path / "host" / "lend-host" / "admin-token").stat().st_mode) == 0o600
        code = host.code()
        assert code["address"] == f"http://127.0.0.1:{port}"
        (tmp_path / "idle").mkdir()
        item = lend_pairing.pair(tmp_path / "idle", code["address"], code["code"].lower(), "idle laptop")
        assert item["name"] == "idlelaptop"
        with pytest.raises(NetworkError, match="already used"):
            lend_pairing.pair(tmp_path / "idle", code["address"], code["code"], "again")
        assert host.start()["running"]  # starting twice is harmless
    finally:
        host.stop()
    assert not host.running()


def test_tailscale_is_found_where_its_apps_install_it(tmp_path, monkeypatch):
    from decompnet.app import collab

    monkeypatch.setattr(collab.shutil, "which", lambda name: None)
    monkeypatch.setattr(collab, "TAILSCALE_PROGRAMS", (str(tmp_path / "missing"),))
    assert collab.tailscale_program() is None
    app = tmp_path / "Tailscale"
    app.write_text("#!/bin/sh\n")
    app.chmod(0o755)
    monkeypatch.setattr(collab, "TAILSCALE_PROGRAMS", (str(tmp_path / "missing"), str(app)))
    assert collab.tailscale_program() == str(app)
    monkeypatch.setattr(collab.shutil, "which", lambda name: "/usr/bin/tailscale")
    assert collab.tailscale_program() == "/usr/bin/tailscale"  # the PATH wins


def status_json(me=7):
    def peer(name, user=me, online=True, os="macOS"):
        return {"DNSName": f"{name}.tail1.ts.net.", "UserID": user, "Online": online, "OS": os}

    return {"Self": {"UserID": me, "DNSName": "studio.tail1.ts.net."},
            "Peer": {"a": peer("mini"), "b": peer("laptop"), "c": peer("old-laptop", online=False),
                     "d": peer("phone", os="iOS"), "e": peer("friend", user=99), "f": peer("pc", os="windows")}}


def test_the_dropdown_lists_your_online_computers_with_those_accepting_helpers_first(monkeypatch):
    monkeypatch.setattr(lend.collab, "tailscale_status", lambda: status_json())
    asked = []

    def probe(address):
        asked.append(address)
        return address.startswith("http://laptop.")

    found = lend.peers(probe)
    assert found["tailscale"] is True
    assert [(p["name"], p["accepting"]) for p in found["peers"]] == [("laptop", True), ("mini", False), ("pc", False)]
    assert found["peers"][0]["address"] == "laptop.tail1.ts.net"  # offline, phones and other accounts are left out
    assert sorted(asked) == [f"http://{n}.tail1.ts.net:{lend.PORT}" for n in ("laptop", "mini", "pc")]


def test_the_dropdown_says_when_tailscale_is_not_running(monkeypatch):
    monkeypatch.setattr(lend.collab, "tailscale_status", lambda: None)
    assert lend.peers(lambda address: pytest.fail("nothing to probe")) == {"tailscale": False, "peers": []}


def test_a_computer_accepts_helpers_only_when_its_lending_server_answers(monkeypatch):
    reply = lambda status, body: SimpleNamespace(status_code=status, json=lambda: body)  # noqa: E731
    monkeypatch.setattr(lend.httpx, "get", lambda url, timeout: reply(401, {"error": "a valid API token is required"}))
    assert lend.accepting("http://mini:6491")
    monkeypatch.setattr(lend.httpx, "get", lambda url, timeout: reply(401, {"error": "sign in"}))
    assert not lend.accepting("http://mini:6491")  # another service that also refuses

    def down(url, timeout):
        raise lend.httpx.ConnectError("refused")

    monkeypatch.setattr(lend.httpx, "get", down)
    assert not lend.accepting("http://mini:6491")
