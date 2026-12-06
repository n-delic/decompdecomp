"""A joined room can be stopped and started again without leaving it (RoomMixin.stop_room and start_room)."""
import json
import threading

import httpx
import pytest

from decompnet.app import cli, collab, room_matches
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError

INFO = {"url": "https://host.example", "room": "room-a", "token": "member-token", "member": "guest",
        "host_title": "Game", "cursor": {"e": 12, "a": 3, "v": 1}, "cached": True, "head": "abc"}
OTHER = {"url": "https://other.example", "room": "room-b", "token": "other-token", "member": "guest"}
QUEUE = [{"name": name, "vram": 0x80000000 + i, "size": 8, "status": "matched", "matched_source": f"int {name};",
          "best_score": None, "best_source": None} for i, name in enumerate(("first", "second"))]


@pytest.fixture
def joined(tmp_path):
    net = RomNetwork(tmp_path / "test.db", tmp_path)
    with net.store.tx() as db:
        db.execute("INSERT INTO projects(slug,name,root,config) VALUES(?,?,?,?)",
                   ("game", "Game", str(tmp_path), json.dumps({"keep": 1, "link": INFO})))
    sent = []

    def answer(request):
        sent.append(request.url.path)
        return httpx.Response(200, json={})

    with httpx.Client(transport=httpx.MockTransport(answer)) as client:
        link = net.link_project("game", INFO, client=client, start=False)
        link.saved_progress = (QUEUE, True)
        link._save_saved_progress()
        yield net, link, client, sent
        for opened in net.links.values():
            opened.stop()


def config(net):
    return json.loads(net.store.one("SELECT config FROM projects WHERE slug='game'")["config"])


def queue(net):
    return [tuple(row) for row in net.store.all("SELECT * FROM saved_progress ORDER BY name")]


def test_stop_and_start_keep_everything_and_tell_the_host_nothing(joined):
    net, link, client, sent = joined
    before, queued = config(net), queue(net)
    assert len(queued) == 2
    net.stop_room("game")
    assert "game" not in net.links and link._stop.is_set()
    assert config(net) == {"keep": 1, "paused_link": before["link"]}
    with pytest.raises(NetworkError, match="stopped"):
        link._req("POST", "/collab/leave", {})
    with pytest.raises(NetworkError, match="stopped"):
        link._raw("/collab/bundle", {})
    assert sent == []

    again = net.start_room("game", client=client, start=False)
    assert config(net) == before and queue(net) == queued
    assert again.cursor == INFO["cursor"] and again.cached and again.token == INFO["token"] and again.head == "abc"
    assert again.saved_progress == (QUEUE, True)
    assert not net.store.all("SELECT key FROM settings WHERE key LIKE 'paused-room-queue:%'")
    assert sent == []


def test_stopping_ends_the_links_threads(joined):
    net, _, client, _ = joined
    net.stop_room("game")
    link = net.start_room("game", client=client, start=False)
    link.sync = lambda: None
    link.run(every=0.01)
    net.stop_room("game")
    for thread in link._threads:
        thread.join(5)
        assert not thread.is_alive()
    net.start_room("game", client=client, start=False)


def test_a_restart_leaves_a_stopped_room_stopped(joined, tmp_path):
    net, *_ = joined
    net.stop_room("game")
    restarted = RomNetwork(tmp_path / "test.db", tmp_path)
    restarted.restore_links()
    assert restarted.links == {}
    assert config(restarted)["paused_link"]["token"] == INFO["token"]
    with httpx.Client(transport=httpx.MockTransport(lambda _: httpx.Response(200, json={}))) as client:
        assert restarted.start_room("game", client=client, start=False).saved_progress == (QUEUE, True)


def test_late_writes_follow_the_stopped_room(joined):
    net, link, client, _ = joined
    net.stop_room("game")
    link.cursor["e"] = 99
    link._save_cursor()
    link._forget_saved_progress("first")
    assert "link" not in config(net) and config(net)["paused_link"]["cursor"]["e"] == 99
    again = net.start_room("game", client=client, start=False)
    assert again.cursor["e"] == 99 and again.saved_progress == (QUEUE[1:], True)


def test_a_queue_first_saved_after_the_stop_is_kept(joined):
    net, link, client, _ = joined
    link.saved_progress = None
    link._save_saved_progress()
    net.stop_room("game")
    link.saved_progress = (QUEUE, False)
    link._save_saved_progress()
    assert queue(net) == []
    assert net.start_room("game", client=client, start=False).saved_progress == (QUEUE, False)


def test_an_answer_that_arrives_after_the_stop_is_not_applied(joined, monkeypatch):
    net, link, client, _ = joined
    asked, stopped, applied, errors = threading.Event(), threading.Event(), [], []
    monkeypatch.setattr(room_matches, "recover_client", lambda *a: None)

    def answer(*_args):
        asked.set()
        assert stopped.wait(5)
        return {"e": 50, "events": []}

    link._req, link.apply = answer, applied.append

    def sync():
        try:
            link.sync()
        except NetworkError as error:
            errors.append(str(error))

    thread = threading.Thread(target=sync)
    thread.start()
    assert asked.wait(5)
    net.stop_room("game")
    with pytest.raises(NetworkError, match="still finishing"):
        net.start_room("game", client=client, start=False)
    assert "paused_link" in config(net)
    stopped.set()
    thread.join(5)
    assert applied == [] and "stopped" in errors[0]
    assert net.start_room("game", client=client, start=False).saved_progress == (QUEUE, True)


def test_another_room_joined_since_keeps_both(joined):
    net, link, client, _ = joined
    net.stop_room("game")
    other = net.link_project("game", OTHER, client=client, start=False)
    other.saved_progress = (QUEUE[:1], False)
    other._save_saved_progress()
    link._forget_saved_progress("first")  # a late one: the other room has a candidate of that name
    link._save_cursor()
    before, queued = config(net), queue(net)
    assert len(queued) == 1 and before["link"]["token"] == OTHER["token"] and "cursor" not in before["link"]
    with pytest.raises(NetworkError, match="another room"):
        net.start_room("game", client=client, start=False)
    with pytest.raises(NetworkError, match="already has a stopped room"):
        net.stop_room("game")
    assert config(net) == before and queue(net) == queued and net.links["game"] is other
    net.unlink("game")
    assert config(net) == {"keep": 1, "paused_link": before["paused_link"]}
    again = net.start_room("game", client=client, start=False)
    assert again.saved_progress == (QUEUE[1:], True)


def test_nothing_to_stop_or_start_is_refused(joined):
    net, _, client, _ = joined
    with pytest.raises(NetworkError, match="no stopped room"):
        net.start_room("game", client=client, start=False)
    net.stop_room("game")
    with pytest.raises(NetworkError, match="already has a stopped room"):
        net.stop_room("game")
    net.start_room("game", client=client, start=False)
    net.unlink("game")
    with pytest.raises(NetworkError, match="nothing to stop"):
        net.stop_room("game")


def test_a_stop_that_cannot_be_saved_leaves_the_room_joined(joined, monkeypatch):
    net, link, _, _ = joined
    before, queued = config(net), queue(net)

    def fail(*_args):
        raise OSError("disk full")

    monkeypatch.setattr(collab, "pause_queue", fail)
    with pytest.raises(OSError):
        net.stop_room("game")
    assert config(net) == before and queue(net) == queued
    assert net.links["game"] is not link and not net.links["game"]._paused.is_set()


def test_joining_the_stopped_room_again_is_refused(joined, monkeypatch):
    net, _, client, sent = joined
    net.stop_room("game")
    hello = {"title": "Game", "room": "room-a", "sha1": "same"}
    monkeypatch.setattr(collab, "_hello", lambda *_: (INFO["url"], "code", hello))
    monkeypatch.setattr(collab.forkroom, "project_identity", lambda _: "same")
    for join in (lambda: collab.reconnect(net, "game", "invite", log=lambda *_: None, client=client),
                 lambda: collab.join_room(net, "invite", "guest", b"", log=lambda *_: None, client=client)):
        with pytest.raises(NetworkError, match="decomp room start game"):
            join()
    assert sent == [] and "paused_link" in config(net)


def test_a_stopped_rooms_token_is_not_exported(joined):
    from decompnet.hosted_pack import judge_settings

    net, *_ = joined
    net.stop_room("game")
    assert "paused_link" not in judge_settings(config(net))


@pytest.mark.parametrize("action, route", [("stop", "pause"), ("start", "resume")])
def test_the_command_asks_the_app_and_prints_nothing_about_the_room(capsys, monkeypatch, action, route):
    asked = []
    monkeypatch.setattr(cli, "_running_app", lambda: {"port": 1})
    monkeypatch.setattr(cli, "_ask", lambda running, path, data: asked.append((path, data)) or {"ok": True})
    assert cli.main(["room", action, "a-game"]) == 0
    assert asked == [(f"/api/collab/{route}", {"slug": "a-game"})]
    assert "a-game" in capsys.readouterr().out


def test_the_command_prints_the_apps_refusal(capsys, monkeypatch):
    def refuse(*_args):
        raise SystemExit("decompdecomp refused: there is nothing to stop")

    monkeypatch.setattr(cli, "_running_app", lambda: {"port": 1})
    monkeypatch.setattr(cli, "_ask", refuse)
    assert cli.main(["room", "stop", "a-game"]) == 1
    assert "nothing to stop" in capsys.readouterr().err


def test_the_command_needs_the_running_app(capsys, monkeypatch):
    monkeypatch.setattr(cli, "_running_app", lambda: None)
    assert cli.main(["room", "stop", "a-game"]) == 1
    assert "isn't running" in capsys.readouterr().err
