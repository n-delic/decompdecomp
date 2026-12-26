"""The local app: GUI API security, demo import, live feed, agent output parsing, the built-in API agent."""

import json
import logging
import os
import shutil
import sys
import threading
import time
from pathlib import Path

import httpx
import pytest
from starlette.testclient import TestClient

from decompnet import agents as kinds
from decompnet import toolchains
from decompnet.agents import api
from decompnet.app import agents, window
from decompnet.app.engine import RomNetwork
from decompnet.app.server import build

# the tests that import the demo ROM (the rest, such as the GUI's security, run anywhere)
needs_demo = pytest.mark.skipif(toolchains.installed("gcc-2.7.2-kmc") is None or not shutil.which("ld.lld"),
                                reason="needs gcc-2.7.2-kmc")
PORT, SECRET = 6499, "s3cret-for-tests"


@pytest.fixture(scope="module")
def app(tmp_path_factory):
    home = tmp_path_factory.mktemp("home")
    (home / ".decomp").mkdir()
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    mcp, manager, security, _ = build(net, home / ".decomp", PORT, SECRET)
    app = mcp.streamable_http_app(transport_security=security, host="127.0.0.1")
    client = TestClient(app, base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    return client, net, manager


WINDOW = {"User-Agent": f"Mozilla/5.0 AppleWebKit/605.1.15 {window.TOKEN_AGENT}{SECRET}"}


def test_deep_permuter_job_can_be_found_and_stopped_from_the_function(app, monkeypatch):
    from decompnet.app import deep_permuter

    client, _, _ = app
    started = threading.Event()
    release = threading.Event()
    monkeypatch.setattr(deep_permuter, "validate", lambda *args: None)

    def run(net, slug, name, minutes, variants, log):
        log.progress({"tested": 2, "starting_score": 40, "best_score": 20})
        started.set()
        release.wait(2)
        log.check_cancel()
        return {"function": name}

    monkeypatch.setattr(deep_permuter, "run", run)
    payload = {"slug": "game", "name": "f", "minutes": 1, "variants": 10}
    try:
        response = client.post("/api/deep-permuter", headers={"X-Decomp": "1"}, json=payload)
        assert response.status_code == 200, response.text
        jid = response.json()["job"]
        assert started.wait(1)
        found = client.get("/api/deep-permuter", params={"slug": "game", "name": "f"}).json()
        assert found["job"] == jid and found["last"]["function"] == "f"
        assert found["last"]["progress"]["tested"] == 2
        again = client.post("/api/deep-permuter", headers={"X-Decomp": "1"}, json=payload)
        assert again.json()["job"] == jid
        other = client.post("/api/deep-permuter", headers={"X-Decomp": "1"}, json={**payload, "name": "g"})
        assert other.status_code == 400 and "Another function" in other.json()["error"]
        assert client.post("/api/job/cancel", headers={"X-Decomp": "1"}, json={"id": jid}).json() == {"cancelled": True}
    finally:
        release.set()
    for _ in range(100):
        state = client.get("/api/job", params={"id": jid}).json()["state"]
        if state != "running":
            break
        time.sleep(.01)
    found = client.get("/api/deep-permuter", params={"slug": "game", "name": "f"}).json()
    assert found["job"] is None and found["last"]["state"] == "cancelled"
    assert found["last"]["progress"]["best_score"] == 20


def test_deep_searches_are_capped_app_wide_below_the_shared_workers(app, monkeypatch):
    """#244: a fixed cap of 2 searches could take every shared worker of a small machine."""
    from decompnet.app import deep_permuter

    client, _, _ = app
    started, release = threading.Event(), threading.Event()
    monkeypatch.setattr(deep_permuter, "validate", lambda *args: None)
    monkeypatch.setattr(deep_permuter.workers, "WORKERS", 2)

    def run(net, slug, name, minutes, variants, log):
        started.set()
        release.wait(2)
        return {"function": name}

    monkeypatch.setattr(deep_permuter, "run", run)
    payload = {"slug": "capped-a", "name": "f", "minutes": 1, "variants": 10}
    try:
        jid = client.post("/api/deep-permuter", headers={"X-Decomp": "1"}, json=payload).json()["job"]
        assert started.wait(1)
        other = client.post("/api/deep-permuter", headers={"X-Decomp": "1"}, json={**payload, "slug": "capped-b"})
        assert other.status_code == 400 and "1 deep search is already running" in other.json()["error"]
    finally:
        release.set()
    for _ in range(100):
        if client.get("/api/job", params={"id": jid}).json()["state"] != "running":
            break
        time.sleep(.01)


def test_opening_a_project_recovers_its_own_successful_save_destination(app, tmp_path):
    from .test_loading import tiny_game

    client, net, _ = app
    first, second = "save-location-first", "save-location-second"
    tiny_game(net, first)
    tiny_game(net, second)
    for slug in (first, second):
        target = tmp_path / slug
        response = client.post("/api/save", headers={"X-Decomp": "1"},
                               json={"slug": slug, "folder": str(target)})
        assert response.status_code == 200, response.text
        assert response.json()["folder"] == str(target.resolve())
    for slug in (second, first):
        response = client.get("/api/project", params={"slug": slug})
        assert response.status_code == 200, response.text
        assert response.json()["save_folder"] == str((tmp_path / slug).resolve())


def test_compiler_comparison_route_passes_options_and_reuses_running_job(tmp_path, monkeypatch):
    from .test_loading import tiny_game

    (tmp_path / '.decomp').mkdir()
    net = RomNetwork(tmp_path / '.decomp' / 'decomp.db', tmp_path)
    tiny_game(net, 'comparison-route')
    mcp, _, security, _ = build(net, tmp_path / '.decomp', PORT, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host='127.0.0.1'),
                        base_url=f'http://127.0.0.1:{PORT}', headers=WINDOW)
    started = threading.Event()
    release = threading.Event()
    seen = []

    def compare(slug, log, **options):
        seen.append((slug, options))
        started.set()
        assert release.wait(5)
        return {'tried': 0, 'results': []}

    monkeypatch.setattr(net, 'find_better_compiler_settings', compare)
    request = {'slug': 'comparison-route', 'find_better_settings': True, 'flags_only': True,
               'auto_apply': False}
    try:
        first = client.post('/api/compilermap', headers={'X-Decomp': '1'}, json=request)
        assert first.status_code == 200, first.text
        assert started.wait(5)
        second = client.post('/api/compilermap', headers={'X-Decomp': '1'}, json=request)
        assert second.status_code == 200 and second.json()['job'] == first.json()['job']
    finally:
        release.set()
    assert seen == [('comparison-route', {'flags_only': True, 'used_profiles_only': False,
                                          'untested_only': True, 'auto_apply': False})]


def test_a_project_remembers_which_functions_helpers_take_first(app):
    """Issue #205: the owner's order is kept with the project, and only the choices it knows are taken."""
    from .test_loading import tiny_game

    client, net, _ = app
    slug = "claim-order"
    tiny_game(net, slug)
    headers = {"X-Decomp": "1"}
    response = client.post("/api/claim-order", headers=headers, json={"slug": slug, "order": "untried"})
    assert response.status_code == 200, response.text
    assert response.json()["claim_order"] == "untried"
    assert client.get("/api/project", params={"slug": slug}).json()["claim_order"] == "untried"
    bad = client.post("/api/claim-order", headers=headers, json={"slug": slug, "order": "sideways"})
    assert bad.status_code == 400 and "claim order" in bad.json()["error"]
    assert net.claim_order(slug) == "untried"  # a refused choice changes nothing
    cleared = client.post("/api/claim-order", headers=headers, json={"slug": slug, "order": ""})
    assert cleared.status_code == 200 and cleared.json()["claim_order"] == ""
    assert net.claim_order(slug) == ""
    net.remove_project(slug)


def test_on_windows_it_stops_updating_and_shows_the_way_back_to_1_0_2(tmp_path, monkeypatch):
    """1.0.2 on Windows (in WSL) can install this version by itself, and it doesn't run there. Going back to 1.0.2
    must stick: 1.0.2 reads the same settings, so its update checks are switched off, and its old tab says how."""
    from decompnet import hostenv

    kernel = tmp_path / "osrelease"
    kernel.write_text("6.6.87.2-microsoft-standard-WSL2\n")
    monkeypatch.setattr(hostenv, "KERNEL_RELEASE", kernel)
    monkeypatch.setenv("WSL_DISTRO_NAME", hostenv.WSL_DISTRO)  # the distribution 1.0.2's installer made
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    (home / ".decomp" / "settings.json").write_text(json.dumps({"auto_update": True}))
    net = RomNetwork(home / ".decomp" / "decomp.db", home)
    mcp, _, security, _ = build(net, home / ".decomp", PORT, SECRET)
    saved = json.loads((home / ".decomp" / "settings.json").read_text())
    assert saved["auto_update"] is False and saved["check_updates"] is False
    anon = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                      base_url=f"http://127.0.0.1:{PORT}")
    page = anon.get("/").text
    assert "doesn't run on Windows" in page and "v1.0.2-alpha.tar.gz" in page and "DECOMP_TRAY=0" in page
    kernel.write_text("6.12.0-generic\n")
    assert "doesn't run on Windows" not in anon.get("/").text


def test_in_a_wsl_distribution_of_your_own_it_keeps_updating(tmp_path, monkeypatch):
    """1.0.4 supports WSL 2 (the Linux install, in a distribution of the user's own), and every start there switched
    update checks off and its old tab said Windows wasn't supported: that's for 1.0.2's own distribution only."""
    from decompnet import hostenv

    kernel = tmp_path / "osrelease"
    kernel.write_text("6.6.87.2-microsoft-standard-WSL2\n")
    monkeypatch.setattr(hostenv, "KERNEL_RELEASE", kernel)
    monkeypatch.setenv("WSL_DISTRO_NAME", "Ubuntu")
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    (home / ".decomp" / "settings.json").write_text(json.dumps({"auto_update": True}))
    build(RomNetwork(home / ".decomp" / "decomp.db", home), home / ".decomp", PORT, SECRET)
    assert json.loads((home / ".decomp" / "settings.json").read_text()) == {"auto_update": True}

def test_only_the_apps_own_window_gets_the_gui(app):
    """The page and its API answer only the app's window, whose user agent carries the per-launch secret: the
    address alone, pasted in a browser, opens nothing (the old ?k= link and its cookie are gone)."""
    client, _, _ = app
    anon = TestClient(client.app, base_url=f"http://127.0.0.1:{PORT}")
    assert anon.get("/api/state").status_code == 401
    assert anon.get("/").status_code == 401
    assert anon.get(f"/?k={SECRET}", follow_redirects=False).status_code == 401
    wrong = TestClient(client.app, base_url=f"http://127.0.0.1:{PORT}",
                       headers={"User-Agent": f"Mozilla/5.0 {window.TOKEN_AGENT}not-the-secret"})
    assert wrong.get("/api/state").status_code == 401
    assert client.get("/").status_code == 200
    evil = TestClient(client.app, base_url="http://evil.example:6499", headers=WINDOW)
    assert evil.get("/api/state").status_code == 403
    # writes need the custom header too (a cross-site form can't send it)
    assert client.post("/api/settings", json={"per_session": 3}).status_code == 403
    assert client.post("/api/settings", json={"per_session": 3}, headers={"X-Decomp": "1"}).status_code == 200
    # these tests script the agents themselves: no autopilot after the import
    assert client.post("/api/settings", json={"autopilot": False}, headers={"X-Decomp": "1"}).json()["autopilot"] is False


def test_the_app_opens_a_new_window_when_the_windows_browser_dies(app, monkeypatch):
    """#154: WebView2's browser process dying ended the window, and the app quit with it (`window closed; quitting`)
    when nothing was running. A new window opens instead, and the app keeps its projects and agents."""
    _, _, _ = app
    quits, reopened = [], []
    monkeypatch.setattr(os, "_exit", lambda code=0: quits.append(code))
    monkeypatch.setattr(window.WINDOW, "reopen_after_browser_failure", lambda: reopened.append(1) or True)
    monkeypatch.setattr(window.WINDOW, "exit_code", window.BROWSER_FAILED, raising=False)
    window.WINDOW.on_close()  # what Window._watch calls when the window program ends by itself
    assert reopened == [1] and quits == []


def test_a_window_that_keeps_dying_leaves_the_app_up_without_one(app, monkeypatch):
    """A crash loop no window can fix: the app stays up (its jobs and agents keep working), and says so."""
    _, _, _ = app
    quits, told = [], []
    monkeypatch.setattr(os, "_exit", lambda code=0: quits.append(code))
    monkeypatch.setattr(window.WINDOW, "reopen_after_browser_failure", lambda: False)
    monkeypatch.setattr(window.WINDOW, "exit_code", window.BROWSER_FAILED, raising=False)
    monkeypatch.setattr(window, "tell_desktop", lambda title, text: told.append(title))
    window.WINDOW.on_close()
    assert quits == [] and told and "crash" in told[0]


def test_reimport_runs_as_a_background_project_job(app, tmp_path, monkeypatch):
    client, net, manager = app
    from types import SimpleNamespace

    monkeypatch.setattr("decompnet.app.routes.projects.consoles.identify", lambda _: SimpleNamespace(id="n64"))
    root = tmp_path / "reimport-game"
    root.mkdir()
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)",
                   ("reimport-game", "Game", "mips", str(root),
                    json.dumps({"kind": "rom", "platform": "n64", "collab": {"open": True}})))
    game = tmp_path / "game.z64"
    game.write_bytes(b"own game")
    stopped = []
    monkeypatch.setattr(manager, "stop_project", lambda slug: stopped.append(slug))
    calls = []

    def reimport(slug, path, confirmed, name, log):
        calls.append((slug, path, confirmed, name))
        log("reimport finished")
        return {"slug": slug, "functions": 10, "matched": 4}

    monkeypatch.setattr(net, "reimport_rom", reimport)
    headers = {"X-Decomp": "1"}
    assert client.post("/api/reimport", json={"slug": "reimport-game", "path": str(game)},
                       headers=headers).status_code == 400
    response = client.post("/api/reimport", json={
        "slug": "reimport-game", "path": str(game), "confirmed": True,
    }, headers=headers)
    assert response.status_code == 200
    job_id = response.json()["job"]
    for _ in range(100):
        result = client.get(f"/api/job?id={job_id}").json()
        if result["state"] != "running":
            break
        time.sleep(0.01)
    assert result["state"] == "done"
    assert result["result"] == {"slug": "reimport-game", "functions": 10, "matched": 4}
    assert calls == [("reimport-game", game, True, "game.z64")]
    assert stopped == ["reimport-game"]
    net.rooms["reimport-game"] = object()
    blocked = client.post("/api/reimport", json={
        "slug": "reimport-game", "path": str(game), "confirmed": True,
    }, headers=headers)
    assert blocked.status_code == 400
    assert "leave the shared room" in blocked.json()["error"]
    net.rooms.pop("reimport-game")
    with net.store.tx() as db:
        db.execute("DELETE FROM projects WHERE slug='reimport-game'")


@needs_demo
def test_import_demo_and_follow_it_live(app):
    client, net, _ = app
    h = {"X-Decomp": "1"}
    assert client.post("/api/import?confirmed=0", content=b"x" * 10, headers=h).status_code == 400
    job = client.post("/api/import?demo=1", content=b"", headers=h).json()["job"]
    for _ in range(200):
        j = client.get(f"/api/job?id={job}").json()
        if j["state"] != "running":
            break
        time.sleep(0.1)
    assert j["state"] == "done", j
    slug = j["result"]["slug"]
    st = client.get("/api/state").json()
    assert any(a["id"] == "api" for a in st["agents"])
    listed = client.get("/api/projects").json()[0]
    assert listed["slug"] == slug and listed["functions"] >= 95 and listed["compiler"]["name"]
    full = client.get(f"/api/map?slug={slug}").json()
    assert len(full["rows"]) >= 95 and "name" in full["keys"]
    assert client.get(f"/api/map?slug={slug}&since={full['sig']}").json() == {"sig": full["sig"], "same": True}
    live = client.get(f"/api/live?slug={slug}").json()
    assert live["overview"]["functions"] >= 95 and live["events"][0]["kind"] == "import"
    detail = client.get(f"/api/function?slug={slug}&name=func_80000460").json()
    assert "glabel" in detail["asm"]


def test_the_home_page_waits_for_no_agent_and_no_projects_files(tmp_path, monkeypatch):
    """The first /api/state ran every agent's --version and `agy models` (3.7 s before the home page showed), and the
    project list built every project's whole overview every 5 s, a fork's files included (2.5-3.7 s with agents at
    work). The state says which agents are installed without running them; the list reads the database only."""
    import threading

    from .test_loading import tiny_game

    ran = []  # an agent's program run anywhere but the background search ("detect-agents", Manager.detected)
    quick_look = agents.detect
    monkeypatch.setattr(agents, "detect", lambda quick=False: (
        ran.append(threading.current_thread().name) if not quick and threading.current_thread().name != "detect-agents"
        else None) or quick_look(quick=True))
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, _, security, _ = build(net, tmp_path, PORT, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    monkeypatch.setattr(net, "overview", lambda slug: pytest.fail("built a whole overview for the list"))
    st = client.get("/api/state").json()
    assert {a["id"] for a in st["agents"]} == {a.id for a in kinds.AGENTS} and "projects" not in st
    assert ran == []
    (game,) = client.get("/api/projects").json()
    assert game["slug"] == "game" and game["functions"] == 4 and game["compiler"]["name"] and "broken" not in game
    # hundreds of projects: the sidebar's ask every 5 s gets just "the same" when nothing changed, and each project's
    # totals are counted again only when its functions change
    first = client.get("/api/projects?since=").json()
    assert first["projects"] == [game]
    assert client.get(f"/api/projects?since={first['sig']}").json() == {"sig": first["sig"], "same": True}
    counted = []
    real_one = net.store.one
    monkeypatch.setattr(net.store, "one", lambda sql, *a: (counted.append(sql) if "COUNT(*) AS total" in sql else None)
                        or real_one(sql, *a))
    client.get("/api/projects")
    assert counted == []
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE project_id=(SELECT id FROM projects WHERE slug='game') "
                   "AND id=(SELECT MIN(id) FROM functions)")
    again = client.get(f"/api/projects?since={first['sig']}").json()
    assert len(counted) == 1 and again["projects"][0]["matched"] == game["matched"] + 1


def test_helpers_started_to_polish_matched_code_get_that_task(tmp_path, monkeypatch):
    """The launcher's "Polish matched code" sends task=readable, and the start route kept only the model and the
    claims per session: the helpers got the decompile prompt instead. What else a page sends still stays out."""
    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, manager, security, _ = build(net, tmp_path, PORT, SECRET)
    started = []
    monkeypatch.setattr(manager, "start", lambda kind, slug, count=1, options=None: started.append(options) or ["1"])
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    r = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "options": {"model": "opus", "task": "readable", "base_url": "http://x"}})
    assert r.status_code == 200, r.text
    assert started == [{"model": "opus", "task": "readable", "per_session": agents.PER_SESSION}]


def test_restart_paused_restarts_only_paused_helpers_on_the_project(app, monkeypatch):
    from types import SimpleNamespace

    client, _, manager = app
    monkeypatch.setattr(manager, "sessions", {
        "paused-ok": SimpleNamespace(id="paused-ok", slug="game", state="paused", label="claude-1"),
        "paused-bad": SimpleNamespace(id="paused-bad", slug="game", state="paused", label="claude-2"),
        "stopped-here": SimpleNamespace(id="stopped-here", slug="game", state="stopped", label="claude-3"),
        "working-here": SimpleNamespace(id="working-here", slug="game", state="working", label="claude-4"),
        "paused-elsewhere": SimpleNamespace(id="paused-elsewhere", slug="other", state="paused", label="claude-5"),
    })
    restarted = []

    def fake_restart(sid):
        if sid == "paused-bad":
            raise ValueError("account removed")
        restarted.append(sid)

    monkeypatch.setattr(manager, "restart", fake_restart)

    refused = client.post("/api/agents/restart", json={"slug": "game", "restart_paused": True})
    assert refused.status_code == 403 and restarted == []

    response = client.post("/api/agents/restart", json={"slug": "game", "restart_paused": True},
                           headers={"X-Decomp": "1"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "restarted": 1, "errors": ["claude-2: account removed"]}
    assert restarted == ["paused-ok"]


def test_remove_paused_removes_only_paused_helpers_on_the_project(app, monkeypatch):
    from types import SimpleNamespace

    client, _, manager = app
    monkeypatch.setattr(manager, "sessions", {
        "paused-here": SimpleNamespace(id="paused-here", slug="game", state="paused"),
        "working-here": SimpleNamespace(id="working-here", slug="game", state="working"),
        "paused-elsewhere": SimpleNamespace(id="paused-elsewhere", slug="other", state="paused"),
    })
    removed = []
    monkeypatch.setattr(manager, "remove", lambda sid: removed.append(sid))

    response = client.post("/api/agents/stop", json={"slug": "game", "remove_paused": True},
                           headers={"X-Decomp": "1"})

    assert response.status_code == 200
    assert response.json() == {"ok": True, "removed": 1}
    assert removed == ["paused-here"]


def test_selected_models_start_only_the_chosen_models_within_the_helper_limit(tmp_path, monkeypatch):
    """Starting multiple models uses only the explicit selection, with `count` sessions for each model."""
    from .test_loading import tiny_game

    (tmp_path / "settings.json").write_text(json.dumps({
        "launcher": {"kind": "claude", "model": "opus", "count": 1},
    }))
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, manager, security, _ = build(net, tmp_path, PORT, SECRET)
    monkeypatch.setattr(manager, "detected", lambda: [{"id": "claude", "models": [
        {"id": "sonnet"}, {"id": "opus"}, {"id": "haiku"},
    ]}])
    started = []

    def start(kind, slug, count=1, options=None):
        started.append((kind, slug, count, options))
        return [f"{options['model']}-{i}" for i in range(count)]

    monkeypatch.setattr(manager, "start", start)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    many_models = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "count": 4,
        "options": {"models": ["sonnet", "opus", "haiku"], "effort": "high"},
    })
    assert many_models.status_code == 200, many_models.text
    assert many_models.json()["started"] == [f"{model}#high-{i}" for model in ("sonnet", "opus", "haiku") for i in range(4)]
    assert started == [
        ("claude", "game", 4, {"model": f"{model}#high", "effort": "high", "per_session": agents.PER_SESSION})
        for model in ("sonnet", "opus", "haiku")
    ]
    started.clear()

    unavailable = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "options": {"models": ["retired-model"]},
    })
    assert unavailable.status_code == 400
    assert started == []

    response = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "count": 2,
        "options": {"models": ["sonnet", "haiku"], "effort": "high"},
    })

    assert response.status_code == 200, response.text
    assert response.json()["started"] == [f"{model}#high-{i}" for model in ("sonnet", "haiku") for i in range(2)]
    assert started == [
        ("claude", "game", 2, {"model": f"{model}#high", "effort": "high", "per_session": agents.PER_SESSION})
        for model in ("sonnet", "haiku")
    ]
    saved = json.loads((tmp_path / "settings.json").read_text())["launcher"]
    assert saved["model"] == "" and saved["models"] == ["sonnet", "haiku"]


def test_one_start_refuses_more_than_24_helpers_and_allows_exactly_24(tmp_path, monkeypatch):
    """Each selected model starts `count` helpers: any number of models used to multiply without a total limit."""
    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, manager, security, _ = build(net, tmp_path, PORT, SECRET)
    names = [f"model-{i}" for i in range(7)]
    monkeypatch.setattr(manager, "detected", lambda: [{"id": "claude", "models": [{"id": name} for name in names]}])
    started = []

    def start(kind, slug, count=1, options=None):
        started.append((kind, slug, count, options))
        return [f"{options['model']}-{i}" for i in range(count)]

    monkeypatch.setattr(manager, "start", start)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    too_many = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "count": 4, "options": {"models": names},
    })
    assert too_many.status_code == 400
    assert too_many.json()["error"] == (
        "that's 28 helpers at once; one start can begin at most 24: pick fewer models or fewer of each")
    assert started == []

    exactly = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "count": 4, "options": {"models": names[:6]},
    })
    assert exactly.status_code == 200, exactly.text
    assert exactly.json()["started"] == [f"{name}-{i}" for name in names[:6] for i in range(4)]
    assert started == [
        ("claude", "game", 4, {"model": name, "per_session": agents.PER_SESSION}) for name in names[:6]
    ]


def test_api_models_are_discovered_and_started_only_on_their_saved_endpoint(tmp_path, monkeypatch):
    """Each API model uses the saved endpoint that listed it, and its key never reaches another endpoint."""
    from decompnet.app import support
    from decompnet.app.routes import setup

    from .test_loading import tiny_game

    settings = support.Settings(tmp_path / "settings.json")
    first = settings.save_endpoint({"provider": "custom", "name": "first", "base_url": "http://one.test/v1",
                                    "model": "fallback-one", "api_key": "secret-one", "max_sessions": 2})
    second = settings.save_endpoint({"provider": "custom", "name": "second", "base_url": "http://two.test/v1",
                                     "model": "fallback-two", "api_key": "secret-two", "max_sessions": 1})
    settings.save()
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, manager, security, _ = build(net, tmp_path, PORT, SECRET)
    requests = []

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": "model-a", "name": "Model A"}, {"id": "model-b"}]}

    def get(url, **kwargs):
        requests.append((url, kwargs["headers"]))
        return Response()

    monkeypatch.setattr(setup.httpx, "get", get)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    listed = client.get(f"/api/endpoints/models?id={first['id']}")
    assert listed.json() == {"models": [{"id": "model-a", "name": "Model A"}, {"id": "model-b", "name": "model-b"}]}
    assert requests == [("http://one.test/v1/models", {"Authorization": "Bearer secret-one"})]
    assert "secret-one" not in listed.text

    started = []

    def start(kind, slug, count=1, options=None):
        started.append((count, options))
        return [f"{options['endpoint']}:{options['model']}:{i}" for i in range(count)]

    monkeypatch.setattr(manager, "start", start)
    common = {"kind": "api", "slug": "game", "options": {"multiple_models": True, "models": [
        {"endpoint": first["id"], "model": "model-a"}, {"endpoint": first["id"], "model": "model-b"},
    ]}}
    malformed = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "api", "slug": "game", "options": {"models": [{"endpoint": first["id"], "model": "x", "extra": []}]},
    })
    assert malformed.status_code == 400 and started == []
    client.post("/api/settings", headers={"X-Decomp": "1"}, json={
        "endpoint": {"id": first["id"], "max_sessions": 4},
    })
    over_endpoint_limit = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json=common | {"count": 3})
    assert over_endpoint_limit.status_code == 400 and started == []
    assert "allows 4 sessions" in over_endpoint_limit.json()["error"]

    client.post("/api/settings", headers={"X-Decomp": "1"}, json={
        "endpoint": {"id": first["id"], "max_sessions": 10},
    })
    response = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json=common | {"count": 5})
    assert response.status_code == 200, response.text
    assert response.json()["started"] == [f"{first['id']}:model-a:{i}" for i in range(5)] + [
        f"{first['id']}:model-b:{i}" for i in range(5)]
    assert [(n, options["endpoint"], options["model"], options["api_key"]) for n, options in started] == [
        (5, first["id"], "model-a", "secret-one"), (5, first["id"], "model-b", "secret-one")]
    started.clear()
    common["options"]["models"] = [{"endpoint": first["id"], "model": "model-a"},
                                    {"endpoint": second["id"], "model": "model-b"}]
    response = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json=common | {"count": 1})
    assert response.status_code == 200, response.text
    assert [(n, options["endpoint"], options["model"], options["api_key"]) for n, options in started] == [
        (1, first["id"], "model-a", "secret-one"), (1, second["id"], "model-b", "secret-two")]
    saved = json.loads((tmp_path / "settings.json").read_text())["launcher"]
    assert saved["multiple"] and saved["models"] == common["options"]["models"]
    assert "secret-one" not in json.dumps(saved) and "secret-two" not in json.dumps(saved)


def test_an_endpoint_lists_at_most_100_models(tmp_path, monkeypatch):
    """An OpenAI-compatible server may list hundreds of models; the launcher's picker shows this many at most."""
    from decompnet.app import support
    from decompnet.app.routes import setup

    from .test_loading import tiny_game

    settings = support.Settings(tmp_path / "settings.json")
    entry = settings.save_endpoint({"provider": "custom", "name": "many", "base_url": "http://many.test/v1",
                                    "model": "fallback"})
    settings.save()
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, _, security, _ = build(net, tmp_path, PORT, SECRET)

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"id": f"model-{i}"} for i in range(setup.MAX_ENDPOINT_MODELS + 1)]}

    monkeypatch.setattr(setup.httpx, "get", lambda url, **kwargs: Response())
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    models = client.get(f"/api/endpoints/models?id={entry['id']}").json()["models"]
    assert len(models) == setup.MAX_ENDPOINT_MODELS
    assert models[0]["id"] == "model-0" and models[-1]["id"] == f"model-{setup.MAX_ENDPOINT_MODELS - 1}"


def test_anthropic_endpoint_lists_its_models_with_its_own_headers(tmp_path, monkeypatch):
    """The launcher's Model choice offered only the default for Anthropic: the list was asked for with OpenAI's Bearer
    token, which Anthropic refuses, and a Custom address typed with /messages asked .../messages/models."""
    from decompnet.app import support
    from decompnet.app.routes import setup

    from .test_loading import tiny_game

    settings = support.Settings(tmp_path / "settings.json")
    entry = settings.save_endpoint({"provider": "custom", "name": "claude", "api_key": "sk-test",
                                    "base_url": "https://api.anthropic.com/v1/messages", "model": "claude-opus-5-5"})
    settings.save()
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, _, security, _ = build(net, tmp_path, PORT, SECRET)
    asked = {}

    class Response:
        def raise_for_status(self):
            pass

        def json(self):
            return {"data": [{"type": "model", "id": "claude-sonnet-5-5", "display_name": "Claude Sonnet 5.5"}],
                    "has_more": False}

    def get(url, **kwargs):
        asked.update(url=url, headers=kwargs["headers"])
        return Response()

    monkeypatch.setattr(setup.httpx, "get", get)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    models = client.get(f"/api/endpoints/models?id={entry['id']}").json()["models"]
    assert models == [{"id": "claude-sonnet-5-5", "name": "Claude Sonnet 5.5"}]
    assert asked["url"] == "https://api.anthropic.com/v1/models?limit=1000"
    assert asked["headers"]["x-api-key"] == "sk-test" and asked["headers"]["anthropic-version"]
    assert "Authorization" not in asked["headers"]


def test_a_picked_api_model_survives_restart_and_resume(tmp_path, monkeypatch):
    """A helper started on the endpoint's second model came back on its default after a restart, which recorded its
    costs against the wrong model."""
    from decompnet.app import support

    from .test_loading import tiny_game

    settings = support.Settings(tmp_path / "settings.json")
    entry = settings.save_endpoint({"provider": "custom", "name": "one", "base_url": "http://one.test/v1",
                                    "model": "endpoint-default"})
    settings.save()
    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, manager, security, _ = build(net, tmp_path, PORT, SECRET)
    monkeypatch.setattr(manager, "_prepare", lambda slug: None)
    monkeypatch.setattr(manager, "_run", lambda session: None)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    started = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "api", "slug": "game", "options": {"endpoints": [entry["id"]], "model": "picked-single"},
    })
    assert started.status_code == 200, started.text
    selected = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "api", "slug": "game", "options": {
            "multiple_models": True, "models": [{"endpoint": entry["id"], "model": "picked-multiple"}],
        },
    })
    assert selected.status_code == 200, selected.text
    picked = dict(zip(started.json()["started"] + selected.json()["started"], ["picked-single", "picked-multiple"]))
    for sid, model in picked.items():
        assert manager.sessions[sid].options["model"] == model

    client.post("/api/settings", headers={"X-Decomp": "1"}, json={
        "endpoint": {"id": entry["id"], "model": "endpoint-default-changed"},
    })
    for sid, model in picked.items():
        manager.stop(sid)
        restarted = client.post("/api/agents/restart", headers={"X-Decomp": "1"}, json={"id": sid})
        assert restarted.status_code == 200, restarted.text
        assert manager.sessions[sid].options["model"] == model
        assert manager.sessions[sid].state == "starting"

        manager.stop(sid)
        session = manager.sessions[sid]
        session.state, session.stopped_by = "stopped", agents.BY_QUIT
        manager._save(session)
    assert set(manager.resume()) == set(picked)
    for sid, model in picked.items():
        assert manager.sessions[sid].options["model"] == model


def test_multiple_model_mode_requires_a_selection(tmp_path):
    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, _, security, _ = build(net, tmp_path, PORT, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    response = client.post("/api/agents/start", headers={"X-Decomp": "1"}, json={
        "kind": "claude", "slug": "game", "options": {"multiple_models": True},
    })
    assert response.status_code == 400 and response.json()["error"] == "choose at least one model"


def test_settings_never_echo_the_api_key(app):
    client, _, _ = app
    out = client.post("/api/settings", json={"api": {"provider": "deepseek", "api_key": "sk-abcdef123456"}},
                      headers={"X-Decomp": "1"}).json()
    assert "sk-abcdef" not in json.dumps(out) and out["api"]["has_key"]
    assert "sk-abcdef" not in json.dumps(client.get("/api/state").json())


def test_windows_installer_route_uses_the_native_installer(app, monkeypatch):
    from types import SimpleNamespace

    from decompnet.app.routes import setup

    client, _, manager = app
    calls = []
    monkeypatch.setattr(kinds.sys, "platform", "win32")
    monkeypatch.setattr(manager, "refresh_detected", lambda **kwargs: None)
    proc = SimpleNamespace(stdout=["installed\n"], wait=lambda: 0, returncode=0)
    monkeypatch.setattr(setup.subprocess, "Popen", lambda argv, **kwargs: calls.append(argv) or proc)
    response = client.post("/api/agents/install", json={"kind": "claude"}, headers={"X-Decomp": "1"})
    assert response.status_code == 200
    for _ in range(200):
        job = client.get("/api/job", params={"id": response.json()["job"]}).json()
        if job["state"] != "running":
            break
        time.sleep(0.01)
    assert job["state"] == "done", job
    assert calls[0][0] == "powershell.exe" and "claude.ai/install.ps1" in calls[0][-1]


def test_the_notice_of_the_removed_bridge_stays_dismissed(app):
    """The home page says once which old `decomp mcp` entries the first start removed; Dismiss is remembered."""
    client, _, _ = app
    assert client.get("/api/state").json()["settings"]["bridges_removed_seen"] is False
    out = client.post("/api/settings", json={"bridges_removed_seen": True}, headers={"X-Decomp": "1"}).json()
    assert out["bridges_removed_seen"] is True
    assert client.get("/api/state").json()["settings"]["bridges_removed_seen"] is True


def test_parse_agent_output():
    claude = json.dumps({"type": "assistant", "message": {"content": [
        {"type": "text", "text": "Matched it."},
        {"type": "tool_use", "name": "mcp__decomp__compile_and_diff", "input": {"function": "f", "source": "a\nb"}}]}})
    assert kinds.get("claude").parse_line(claude) == [("text", "Matched it."), ("tool", "compile_and_diff(f, 2 lines of C)")]
    codex = json.dumps({"type": "item.started", "item": {"type": "mcp_tool_call", "server": "decomp", "tool": "claim_function",
                                                        "arguments": {"strategy": "easiest"}}})
    assert kinds.get("codex").parse_line(codex) == [("tool", "claim_function(easiest)")]
    opencode = json.dumps({"type": "text", "part": {"text": "done"}})
    assert kinds.get("opencode").parse_line(opencode) == [("text", "done")]
    assert kinds.get("claude").parse_line("not json at all") == [("info", "not json at all")]


@needs_demo
def test_builtin_api_agent_matches_a_function(app, monkeypatch):
    """A scripted OpenAI-compatible model: claim, compile the right C, stop. The tool loop must do the rest."""
    client, net, manager = app
    slug = net.store.one("SELECT slug FROM projects")["slug"]
    script = iter([
        {"tool_calls": [{"id": "1", "type": "function", "function": {"name": "claim_function", "arguments": json.dumps({"function": "func_800007F4"})}}]},
        {"tool_calls": [{"id": "2", "type": "function", "function": {"name": "compile_and_diff", "arguments": json.dumps(
            {"function": "func_800007F4", "source": "s32 func_800007F4(s32 v) { return v < 0 ? -v : v; }"})}}]},
        {"content": "Matched."},
    ])
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        assert request.headers["authorization"] == "Bearer test-key" and body["tools"]
        msg = {"role": "assistant", "content": None} | next(script)
        return httpx.Response(200, json={"choices": [{"message": msg}]})

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    s = agents.Session("api-t", "api", "Test", slug, "api-test", {"base_url": "http://mock/v1", "model": "m", "api_key": "test-key"})
    agent, _ = net.local_agent("api-test")
    assert api.API.run(manager, s, agent) is True
    assert net._function("func_800007F4", slug)["status"] == "matched"
    assert "byte-identical" in seen[-1]["messages"][-1]["content"]


@needs_demo
def test_builtin_api_agent_matches_a_function_through_anthropics_own_api(app, monkeypatch):
    """The same scripted match through Anthropic's Messages API (agents/api_anthropic.py): the loop's conversation is
    translated at the edge, the prefix is cached, and the model's thinking goes back with its calls."""
    client, net, manager = app
    slug = net.store.one("SELECT slug FROM projects")["slug"]
    source = "s32 func_800007F4(s32 v) { return v < 0 ? -v : v; }"
    script = iter([
        [{"type": "thinking", "thinking": "Claim it first.", "signature": "sig1"},
         {"type": "tool_use", "id": "toolu_1", "name": "claim_function", "input": {"function": "func_800007F4"}}],
        [{"type": "tool_use", "id": "toolu_2", "name": "compile_and_diff", "input": {"function": "func_800007F4", "source": source}}],
        [{"type": "text", "text": "Matched."}],
    ])
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        assert request.url.path == "/v1/messages" and request.headers["x-api-key"] == "test-key"
        assert "authorization" not in request.headers and body["tools"] and body["system"][0]["cache_control"]
        blocks = next(script)
        stop = "tool_use" if any(b["type"] == "tool_use" for b in blocks) else "end_turn"
        return httpx.Response(200, json={"id": "msg", "model": body["model"], "content": blocks, "stop_reason": stop,
                                         "usage": {"input_tokens": 5, "cache_read_input_tokens": 100, "output_tokens": 3}})

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    s = agents.Session("api-a", "api", "Test", slug, "api-anthropic", {
        "provider": "anthropic", "base_url": "https://api.anthropic.com/v1/messages", "model": "claude-opus-5-5",
        "api_key": "test-key", "effort": "high"})
    agent, _ = net.local_agent("api-anthropic")
    # the module's app is shared: the OpenAI-compatible test before this one matched the same function
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='open' WHERE name='func_800007F4'")
    net.claim(agent, slug, "func_800007F4")
    manager._session_begin(s)
    assert api.API.run(manager, s, agent) is True
    assert net._function("func_800007F4", slug)["status"] == "matched"
    assert all(b["output_config"] == {"effort": "high"} for b in seen)
    assert seen[1]["messages"][1]["content"][0] == {"type": "thinking", "thinking": "Claim it first.", "signature": "sig1"}
    last = seen[-1]["messages"][-1]
    assert last["role"] == "user" and "byte-identical" in last["content"][0]["content"]
    assert s.usage["cache_read"] >= 300


def test_an_agent_nobody_signed_in_to_stops_and_says_so(tmp_path, monkeypatch):
    """Claude Code without a sign-in exits at once: say that (not "exited with code 1") and don't keep retrying."""
    manager = agents.Manager(RomNetwork(tmp_path / "app.db", tmp_path), tmp_path, "http://127.0.0.1:9/mcp")
    code = "print('Not logged in \\u00b7 Please run /login'); raise SystemExit(1)"
    monkeypatch.setattr(manager, "_command", lambda s, token, workdir: ([sys.executable, "-c", code], dict(os.environ), ""))
    s = agents.Session("claude-1", "claude", "Claude Code #1", "game", "claude-1", {})
    assert manager._run_cli(s, "token", tmp_path) is False
    assert s.signed_out and "isn't signed in" in s.error and "/login" in s.error


def test_an_agent_out_of_credit_stops_and_says_so(tmp_path, monkeypatch):
    """DeepSeek's "Insufficient Balance" (here through opencode): stop at once and say what to do. "Too many
    requests" is the provider's limit of requests at once: not a failure, the session waits and tries again."""
    manager = agents.Manager(RomNetwork(tmp_path / "app.db", tmp_path), tmp_path, "http://127.0.0.1:9/mcp")
    s = agents.Session("opencode-1", "opencode", "opencode #1", "game", "opencode-1", {})

    def says(text: str) -> None:
        code = f"print({text!r}); raise SystemExit(1)"
        monkeypatch.setattr(manager, "_command", lambda s, token, workdir: ([sys.executable, "-c", code], dict(os.environ), ""))

    says("AI_APICallError: Insufficient Balance (request_id: 3e759c3b)")
    with pytest.raises(agents.Fatal, match="out of credit .*Insufficient Balance.*top it up"):
        manager._run_cli(s, "token", tmp_path)
    says("AI_APICallError: Too many requests. Your current concurrency is 5, which exceeds your concurrency limit of 5")
    assert manager._run_cli(s, "token", tmp_path) is False and s.throttled


@needs_demo
def test_builtin_api_agent_out_of_credit(app, monkeypatch):
    client, net, manager = app
    slug = net.store.one("SELECT slug FROM projects")["slug"]
    answers = iter([httpx.Response(429, json={"error": {"message": "Rate limit reached for requests"}}),
                    httpx.Response(402, json={"error": {"message": "Insufficient Balance"}})])
    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(lambda r: next(answers)), **kw))
    s = agents.Session("api-c", "api", "Test", slug, "api-credit", {"base_url": "http://mock/v1", "model": "m",
                                                                    "context_tokens": 32768})
    agent, _ = net.local_agent("api-credit")
    assert api.API.run(manager, s, agent) is False and s.throttled
    with pytest.raises(agents.Fatal, match="out of credit"):
        api.API.run(manager, s, agent)


def test_agent_spend_is_read_from_their_output():
    """What each session spent, its tokens (those served from the provider's cache apart) and turns, as each agent
    reports them: recorded per session and model, to compare models on cost per match."""
    def usage(kind, obj):
        return [json.loads(text) for k, text in kinds.get(kind).parse_line(json.dumps(obj)) if k == "usage"]
    claude = {"type": "result", "total_cost_usd": 0.42, "num_turns": 9, "usage": {
        "input_tokens": 30, "output_tokens": 900, "cache_read_input_tokens": 50000, "cache_creation_input_tokens": 4000}}
    assert usage("claude", claude) == [{"usd": 0.42, "input": 30, "output": 900, "cache_read": 50000,
                                        "cache_write": 4000, "turns": 9}]
    codex = {"type": "turn.completed", "usage": {"input_tokens": 900, "cached_input_tokens": 600, "output_tokens": 100}}
    assert usage("codex", codex) == [{"input": 300, "cache_read": 600, "output": 100, "turns": 1}]
    opencode = {"type": "step_finish", "part": {"cost": 0.01, "tokens": {"input": 10, "output": 5, "reasoning": 7,
                                                                         "cache": {"read": 400, "write": 0}}}}
    assert usage("opencode", opencode) == [{"usd": 0.01, "input": 10, "output": 12, "cache_read": 400, "turns": 1}]
    assert api.api_usage({"prompt_tokens": 1000, "completion_tokens": 50, "prompt_cache_hit_tokens": 700}) == \
        {"input": 300, "cache_read": 700, "output": 50, "turns": 1}


def test_an_older_app_still_running_after_an_upgrade_is_replaced(tmp_path):
    """After an upgrade the old version may still be running: `decomp` stops it and starts the new one, instead of
    talking to an app that doesn't know the new endpoints."""
    import http.server
    import threading

    from decompnet.app.cli import replace_older

    quit_called = threading.Event()

    class Old(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            body = json.dumps({"ok": True, "app": "decomp-wtf", "version": "0.4.2"}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            quit_called.set()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(b"{}")
            threading.Thread(target=server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Old)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    state = tmp_path / "server.json"
    state.write_text(json.dumps({"port": server.server_address[1], "secret": "s"}))
    assert replace_older(state, log=lambda *_: None) is None and quit_called.is_set()
    server.server_close()


def test_an_older_copy_never_stops_a_newer_app(tmp_path, monkeypatch):
    """`decomp` from an older install brings the newer running app's window up instead of replacing it."""
    from decompnet.app import cli

    monkeypatch.setattr(cli, "_running_version", lambda port: "99.0.0")
    state = tmp_path / "server.json"
    state.write_text(json.dumps({"port": 1234, "secret": "s"}))
    assert cli.replace_older(state, log=lambda *_: None) == {"port": 1234, "secret": "s"}
    assert cli._version_key("0.10.0") > cli._version_key("0.9.4")


def test_a_job_always_ends_and_says_why(tmp_path):
    """Whatever goes wrong in an import, the job ends with words the user can act on and the log has the whole
    story: before, an error of a kind nobody caught left the GUI on "Analysing…" forever."""
    import subprocess

    from decompnet.app.support import Jobs

    jobs = Jobs(tmp_path / "logs" / "decomp.log")

    def wait(jid):
        for _ in range(200):
            if jobs.jobs[jid]["state"] != "running":
                return jobs.jobs[jid]
            time.sleep(0.01)
        raise AssertionError("the job never ended")

    def bug(log):
        log("reading the ROM")
        return {}["missing"]

    def slow(log):
        raise subprocess.TimeoutExpired(["/usr/bin/systemd-run", "--user", "--", "/x/dtk", "dol", "split"], 1800)

    def failed(log):
        raise subprocess.CalledProcessError(2, ["ninja"], stderr=b"ld: undefined symbol foo")

    job = wait(jobs.start("import", bug))
    assert job["state"] == "error" and "KeyError" in job["error"] and "report" in job["error"]
    assert "Traceback" in job["trace"]
    assert "dtk took longer than 30 minutes" in wait(jobs.start("import", slow))["error"]
    assert wait(jobs.start("build", failed))["error"] == "ninja failed (2): ld: undefined symbol foo"
    logged = (tmp_path / "logs" / "decomp.log").read_text()
    assert "reading the ROM" in logged and "KeyError" in logged and "Traceback" in logged


@pytest.mark.parametrize("platform, home", [("linux", "~"), ("win32", "%USERPROFILE%")])
def test_a_bug_names_the_log_by_a_path_that_can_be_pasted(tmp_path, monkeypatch, platform, home):
    """#387: Explorer doesn't take a path that starts with ~. The user's own name stays out of it either way."""
    import subprocess

    from decompnet.app import support

    monkeypatch.setattr(support.hostenv.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(support.sys, "platform", platform)
    where = os.path.join(home, "logs", "decomp.log")
    for error in (TypeError("'NoneType' object is not subscriptable"), subprocess.TimeoutExpired(["dtk"], 60)):
        assert support.job_error(error, tmp_path / "logs" / "decomp.log").endswith(
            f"please report it with the log ({where})")


def test_a_cancelled_job_stops_when_it_reports_progress():
    from decompnet.app.support import Jobs

    jobs = Jobs()
    entered, cancelled = threading.Event(), threading.Event()
    went_on = []

    def work(log):
        entered.set()
        assert cancelled.wait(2)
        log.progress({"done": 1})
        went_on.append(True)

    jid = jobs.start("compiler test", work)
    assert entered.wait(1)
    assert jobs.cancel(jid)
    cancelled.set()
    for _ in range(100):
        if jobs.jobs[jid]["state"] != "running":
            break
        time.sleep(0.01)
    assert jobs.jobs[jid]["state"] == "cancelled"
    assert not went_on and jobs.jobs[jid]["progress"] is None


def test_a_cancelled_job_stops_at_its_next_checkpoint(tmp_path):
    from decompnet.app.support import Jobs

    jobs = Jobs()
    at_step = threading.Event()
    finish_step = threading.Event()

    def work(log):
        at_step.set()
        finish_step.wait(2)
        log.check_cancel()

    jid = jobs.start("restore", work)
    assert at_step.wait(1)
    assert jobs.cancel(jid)
    finish_step.set()
    for _ in range(100):
        if jobs.jobs[jid]["state"] != "running":
            break
        time.sleep(0.01)
    assert jobs.jobs[jid]["state"] == "cancelled"


def test_cancellation_accepted_before_a_job_returns_cannot_report_success():
    from decompnet.app.support import Jobs

    jobs = Jobs()
    entered, finish = threading.Event(), threading.Event()

    def work(log):
        entered.set()
        assert finish.wait(2)
        return {"slug": "must-not-open"}

    jid = jobs.start("restore", work)
    assert entered.wait(1)
    assert jobs.cancel(jid)
    finish.set()
    for _ in range(100):
        if jobs.jobs[jid]["state"] != "running":
            break
        time.sleep(0.01)
    assert jobs.jobs[jid]["state"] == "cancelled"
    assert jobs.jobs[jid]["result"] is None


def test_the_log_can_be_read_from_the_gui(app):
    client, _, _ = app
    res = client.get("/api/log")
    assert res.status_code == 200 and res.headers["content-type"].startswith("text/plain")
    anon = TestClient(client.app, base_url=f"http://127.0.0.1:{PORT}")
    assert anon.get("/api/log").status_code == 401


def test_a_project_that_cant_be_read_is_listed_with_the_reason(app, monkeypatch):
    """One odd project used to empty the whole sidebar (or quietly vanish from it)."""
    client, net, _ = app
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,description,arch,big_endian,root,config) VALUES(?,?,?,?,?,?,?)",
                   ("odd-game", "Odd Game", "", "mips", 1, "/nowhere", "{}"))
    real = net.summary

    def summary(slug, *a, **k):
        if slug == "odd-game":
            raise TypeError("'NoneType' object is not subscriptable")
        return real(slug, *a, **k)

    monkeypatch.setattr(net, "summary", summary)
    listed = {p["slug"]: p for p in client.get("/api/projects").json()}
    assert "TypeError" in listed["odd-game"]["broken"] and listed["odd-game"]["title"] == "Odd Game"
    assert any("broken" not in p for p in listed.values()) or len(listed) == 1
    assert client.get("/api/state").status_code == 200
    with net.store.tx() as db:
        db.execute("DELETE FROM projects WHERE slug='odd-game'")


@needs_demo  # works on the demo project an earlier test imports
def test_the_api_agent_stays_within_a_small_local_context(app, monkeypatch):
    """A local llama.cpp model with a small context: the agent learns it from /props, trims older tool output to
    fit, and when the server still says the request is too long, trims harder and sends it again."""
    client, net, manager = app
    slug = net.store.one("SELECT slug FROM projects")["slug"]
    names = [r["name"] for r in net.store.all("SELECT name FROM functions WHERE project_id=(SELECT id FROM projects "
                                                 "WHERE slug=?) ORDER BY n_insns DESC LIMIT 6", slug)]
    script = iter([{"tool_calls": [{"id": str(k), "type": "function", "function": {
        "name": "get_function", "arguments": json.dumps({"function": n})}}]} for k, n in enumerate(names)]
        + [{"content": "done looking"}])
    sizes, refused = [], []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/props":
            return httpx.Response(200, json={"default_generation_settings": {"n_ctx": 16384}})
        size = len(request.content)
        if size > 30000 and not refused:  # once: the server counts tokens its own way
            refused.append(size)
            return httpx.Response(400, json={"error": {"message": "the request exceeds the available context size"}})
        sizes.append(size)
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": None} | next(script)}]})

    real = httpx.Client
    monkeypatch.setattr(httpx, "Client", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    s = agents.Session("api-c", "api", "Test", slug, "api-ctx", {"base_url": "http://127.0.0.1:8080/v1", "model": "m"})
    agent, _ = net.local_agent("api-ctx")
    assert api.API.run(manager, s, agent) is True
    assert len(sizes) == len(names) + 1 and max(sizes) < 16384 * 3  # all of it, each within the context
    assert refused  # and it got past a refusal


def test_fit_keeps_the_task_and_the_latest_exchange():
    msgs = [{"role": "system", "content": "rules " * 100}, {"role": "user", "content": "task " * 100}]
    for k in range(6):
        msgs += [{"role": "assistant", "content": f"thinking {k} " * 50},
                 {"role": "tool", "tool_call_id": str(k), "content": f"assembly {k} " * 400}]
    api.fit(msgs, 3000)
    assert msgs[0]["content"] == "rules " * 100 and msgs[1]["content"] == "task " * 100
    assert msgs[-1]["content"] == "assembly 5 " * 400  # the latest result, whole
    assert "trimmed" in msgs[3]["content"]


def test_settings_saved_from_many_threads_stay_whole(tmp_path):
    """Helpers' threads and the page save the settings at once while the app reads them: a file caught half-written
    came back as empty settings, and with them the helpers to resume."""
    import threading

    from decompnet.app.support import Settings

    st = Settings(tmp_path / "settings.json")
    st.save()
    broken = []

    def write(n):
        for k in range(150):
            st.data["running_agents"] = [{"kind": "opencode", "slug": "king-king", "options": {}}] * ((n * k) % 60 + 1)
            st.save()

    def read():
        for _ in range(600):
            try:
                json.loads((tmp_path / "settings.json").read_text(encoding="utf-8"))
            except ValueError:
                broken.append(1)

    threads = [threading.Thread(target=write, args=(n,)) for n in range(1, 5)] + [threading.Thread(target=read)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert not broken


def test_a_page_error_lands_in_the_apps_log(app, caplog):
    client, _, _ = app
    with caplog.at_level(logging.WARNING, logger="decompdecomp.page"):
        r = client.post("/api/log", json={"message": "x is undefined", "where": "base.js:12:3", "stack": "at f"},
                        headers={"X-Decomp": "1"})
    assert r.status_code == 200 and "page: x is undefined (base.js:12:3)" in caplog.text


def test_decomp_stop_stops_a_running_1_0_2_and_says_so_only_when_it_has(tmp_path, monkeypatch):
    """A running 1.0.2 took the secret only in its cookie: the new `decomp stop` (and the installer, which runs it)
    said "stopped" while the old app kept serving the user's projects."""
    import http.server
    import threading

    from decompnet.app import cli

    class Old(http.server.BaseHTTPRequestHandler):
        def do_GET(self):  # /health
            body = json.dumps({"ok": True, "app": "decomp-wtf", "version": "1.0.2-alpha"}).encode()
            self.send_response(200)
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):  # /api/quit: only with the old cookie
            ok = "decomp_live=s3cret" in (self.headers.get("Cookie") or "")
            self.send_response(200 if ok else 401)
            self.end_headers()
            self.wfile.write(b"{}")
            if ok:
                threading.Thread(target=server.shutdown, daemon=True).start()

        def log_message(self, *args):
            pass

    server = http.server.HTTPServer(("127.0.0.1", 0), Old)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    home = tmp_path / "home"
    (home / ".decomp").mkdir(parents=True)
    (home / ".decomp" / "server.json").write_text(json.dumps({"port": server.server_address[1], "secret": "s3cret",
                                                              "pid": 1}))
    monkeypatch.setenv("DECOMP_HOME", str(home))
    server_alive = cli.stop(None)
    server.server_close()
    assert server_alive == 0


def test_paths_are_picked_in_the_systems_own_chooser(app, tmp_path, monkeypatch):
    """"Open a saved project" asked for two typed paths: the window shows files' contents to the page, never where
    they are. The system's chooser (picker.py, run like the window by the system's python3) answers with the path."""
    import subprocess

    from decompnet.app import picker, window

    monkeypatch.setattr(window, "IS_WINDOWS", False)
    monkeypatch.setattr(window, "IS_MACOS", False)
    monkeypatch.setattr(window, "SYSTEM_PYTHON", str(tmp_path / "python3"))
    monkeypatch.setattr(picker.subprocess, "run", lambda argv, **kwargs:
                        subprocess.CompletedProcess(argv, 0 if argv[3] == "folder" else 1,
                                                    stdout="/home/you/saves/mario\n", stderr=""))
    client, _, _ = app
    pick = lambda d: client.post("/api/pick", json=d, headers={"X-Decomp": "1"})  # noqa: E731
    assert pick({"kind": "folder", "title": "The save"}).json() == {"path": "/home/you/saves/mario"}
    assert pick({"kind": "file"}).json() == {"path": ""}
    assert pick({"kind": "/etc/passwd"}).status_code == 400


def test_windows_path_picker_uses_the_apps_python(app, monkeypatch):
    """Windows has no /usr/bin/python3: run the native chooser with the app's own Python."""
    import subprocess
    import sys

    from decompnet.app import picker, window

    calls = []

    def run(argv, **kwargs):
        calls.append((argv, kwargs))
        return subprocess.CompletedProcess(argv, 0, stdout="C:\\Users\\you\\save\n", stderr="")

    monkeypatch.setattr(window, "IS_WINDOWS", True)
    monkeypatch.setattr(picker, "subprocess", type("Subprocess", (), {
        "run": staticmethod(run), "TimeoutExpired": subprocess.TimeoutExpired,
        "CREATE_NO_WINDOW": 0x08000000,
    }))
    client, _, _ = app
    response = client.post("/api/pick", json={"kind": "folder"}, headers={"X-Decomp": "1"})

    assert response.json() == {"path": "C:\\Users\\you\\save"}
    assert calls[0][0][0] == sys.executable
    assert calls[0][1]["creationflags"] == 0x08000000


def test_the_map_brings_polished_and_set_aside_and_changes_when_a_function_is_polished(tmp_path):
    """The map's route sent a fixed list of fields: polished and not_c never reached the page, so the Functions tab's
    Polished filter stayed empty while agents polished. Its signature left polishing out too, so no refetch."""
    from .test_loading import tiny_game

    net = RomNetwork(tmp_path / "decomp.db", tmp_path)
    tiny_game(net)
    mcp, _, security, _ = build(net, tmp_path, PORT, SECRET)
    client = TestClient(mcp.streamable_http_app(transport_security=security, host="127.0.0.1"),
                        base_url=f"http://127.0.0.1:{PORT}", headers=WINDOW)
    with net.store.tx() as db:
        db.execute("UPDATE functions SET status='matched' WHERE name='func_0'")
    before = client.get("/api/map?slug=game").json()
    with net.store.tx() as db:
        db.execute("UPDATE functions SET readable=1 WHERE name='func_0'")
    after = client.get(f"/api/map?slug=game&since={before['sig']}").json()
    assert {"polished", "not_c"} <= set(after["keys"]) and "same" not in after
    rows = {r[after["keys"].index("name")]: dict(zip(after["keys"], r)) for r in after["rows"]}
    assert rows["func_0"]["polished"] and not rows["func_1"]["polished"]
    same = client.get(f"/api/map?slug=game&since={after['sig']}").json()
    assert same.get("same") is True and same.get("sig") == after["sig"]


def test_rom_library_setting_and_background_lookup(app, tmp_path, monkeypatch):
    client, net, _ = app
    from types import SimpleNamespace

    from decompnet.app import romlibrary

    library = tmp_path / 'library'
    library.mkdir()
    response = client.post('/api/settings', json={'rom_library': str(library)}, headers={'X-Decomp': '1'})
    assert response.json()['rom_library'] == str(library)
    assert client.get('/api/state').json()['settings']['rom_library'] == str(library)
    monkeypatch.setattr(net, 'fork_slug', lambda slug: True)
    monkeypatch.setattr(net, 'project_row', lambda slug: {'slug': slug})
    p = SimpleNamespace(root=tmp_path)
    monkeypatch.setattr(net.forks, 'get', lambda slug: (None, p, {}))
    monkeypatch.setattr(net.forks, 'needs', lambda slug: {'sha1': 'a' * 40})
    seen = []
    def find(project, needs, folder, log):
        seen.append((project, needs, folder))
        return {'path': str(library / 'game.z64'), 'in_project': False}
    monkeypatch.setattr(romlibrary, 'find', find)
    assert client.post('/api/fork/find-rom', json={'slug': 'demo'}).status_code == 403
    job = client.post('/api/fork/find-rom', json={'slug': 'demo'}, headers={'X-Decomp': '1'}).json()['job']
    for _ in range(100):
        result = client.get('/api/job', params={'id': job}).json()
        if result['state'] in ('done', 'error'):
            break
        time.sleep(.01)
    assert result['state'] == 'done' and result['result']['path'].endswith('game.z64')
    assert seen == [(p, {'sha1': 'a' * 40}, str(library))]
    assert client.post('/api/settings', json={'rom_library': ''}, headers={'X-Decomp': '1'}).json()['rom_library'] == ''


def test_compile_folder_setting_round_trip_and_compiles_follow_it(app, tmp_path, monkeypatch):
    """Settings -> Compile folder: typed as a user pastes it (quotes, spaces, ~), saved and shown as a path, used
    by compiles in this process at once (the route configures them), and cleared back to the system's temp
    folder."""
    client, net, _ = app
    from decompnet import compiler
    from decompnet.compiler import CompilerConfig

    where = [sys.executable, "-c", "import os; open('func.o', 'wb').write(os.getcwd().encode())"]
    monkeypatch.setattr(compiler, "_SHM", str(tmp_path / "no-dev-shm"))  # Linux's default
    own = Path(net.workspace) / ".decomp" / "tmp"
    assert own.is_dir() and compiler._OWN  # made and used from the app's start
    monkeypatch.setattr(compiler, "_OWN", str(own.resolve()))  # (other tests here start apps in this process too)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("USERPROFILE", str(tmp_path))  # (what ~ is on Windows)
    (tmp_path / "ram disk").mkdir()
    posted = client.post("/api/settings", json={"compile_dir": ' "~/ram disk" '}, headers={"X-Decomp": "1"})
    assert posted.json()["compile_dir"] == str(tmp_path / "ram disk")
    assert client.get("/api/state").json()["settings"]["compile_dir"] == str(tmp_path / "ram disk")
    saved = json.loads((Path(net.workspace) / ".decomp" / "settings.json").read_text())
    assert saved["compile_dir"] == str(tmp_path / "ram disk")
    result = compiler.compile_source(CompilerConfig(cmd=where, sandbox="none"), "", "int f(void) { return 1; }")
    assert result.ok, result.log
    assert Path(result.obj.decode()).parent == tmp_path / "ram disk"
    assert posted.json()["compile_dir_problem"] == ""
    gone = client.post("/api/settings", json={"compile_dir": str(tmp_path / "gone")}, headers={"X-Decomp": "1"})
    assert "isn't there" in gone.json()["compile_dir_problem"]  # saved (a RAM disk may be made later), and said
    monkeypatch.setenv("DECOMP_COMPILE_DIR", str(tmp_path / "ram disk"))
    assert "takes this setting's place" in client.get("/api/state").json()["settings"]["compile_dir_problem"]
    monkeypatch.delenv("DECOMP_COMPILE_DIR")
    cleared = client.post("/api/settings", json={"compile_dir": ""}, headers={"X-Decomp": "1"})
    assert cleared.json()["compile_dir"] == ""
    result = compiler.compile_source(CompilerConfig(cmd=where, sandbox="none"), "", "int f(void) { return 1; }")
    assert result.ok, result.log
    assert Path(result.obj.decode()).parent == own.resolve()  # the app's own folder again


def test_compiler_profile_jobs_stream_progress_and_reuse_active_task(app, monkeypatch, tmp_path):
    from decompnet.app import compiler_default_test

    client, net, _ = app
    with net.store.tx() as db:
        db.execute('INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)',
                   ('profile-api', 'Profile API', str(tmp_path), json.dumps({'kind': 'rom', 'platform': 'n64'})))
    release = threading.Event()
    entered = threading.Event()
    def run(net, slug, profile, log, **kwargs):
        log.progress({'total': 2, 'checked': 1, 'passed': 1, 'failed': 0})
        entered.set()
        release.wait(3)
        return {'compatible': True}
    monkeypatch.setattr(compiler_default_test, 'run', run)
    data = {'slug': 'profile-api', 'profile': {'toolchain': 'ido-5.3', 'flags': ['-O1']}, 'action': 'nonmatches'}
    try:
        first = client.post('/api/compiler/test-default', headers={'X-Decomp': '1'}, json=data)
        assert first.status_code == 200, first.text
        assert entered.wait(2)
        second = client.post('/api/compiler/test-default', headers={'X-Decomp': '1'}, json=data)
        assert second.json()['job'] == first.json()['job']
        snapshot = client.get('/api/job', params={'id': first.json()['job']}).json()
        assert snapshot['progress']['checked'] == 1 and snapshot['state'] == 'running'
    finally:
        release.set()
    bad = client.post('/api/compiler/test-default', headers={'X-Decomp': '1'}, json={**data, 'action': 'unsupported'})
    assert bad.status_code == 400


def test_your_own_try_in_the_gui_is_not_held_to_an_agents_compile_limit(app, monkeypatch):
    """#286: the claim's compile limit is for agents spending a plan's tokens. Try claims the function as "you", so
    past a small function's limit every Try came back "Not compiled: … Call release_function now …", which the GUI
    showed as a bare "It didn't compile:"."""
    from decompnet import network
    from decompnet.network import compile_limit, stall_budget

    from .test_loading import tiny_game

    client, net, _ = app
    slug = "try-limit"
    tiny_game(net, slug)
    you, _ = net.local_agent("you")
    net.claim_row(you, slug, "func_0")
    fn = net._function("func_0", slug)
    with net.store.tx() as db:  # a claim past an agent's limit: none of its compiles built
        for _ in range(compile_limit(stall_budget(fn["n_insns"]))):
            db.execute("INSERT INTO attempts(function_id,agent_id,score,compiled,context_version,source,created_at) "
                       "VALUES(?,?,NULL,0,1,'int func_0(){}',?)", (fn["id"], you.id, time.time()))
    built = []
    monkeypatch.setattr(network.Network, "attempt", lambda self, agent, name, source, project=None: (
        built.append((agent.name, name)) or {"text": "❌ COMPILE ERROR (context v1)\nfunc_0.c:1: error",
                                            "score": None, "matched": False}))
    response = client.post("/api/try", headers={"X-Decomp": "1"},
                           json={"slug": slug, "name": "func_0", "source": "int func_0(void) { return 0; }"})
    assert response.status_code == 200, response.text
    assert built == [("you", "func_0")]  # it was built
    assert "Not compiled" not in response.json()["text"]
    # and your compile results don't count down a limit you don't have
    assert "left on this claim" not in net.stall_note(fn["id"], you.id)
    assert "last compile without a better score" not in net.stall_note(fn["id"], you.id)
    net.remove_project(slug)
