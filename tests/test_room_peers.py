"""Sharing a room with your own computers: the host lists its rooms for computers of the same Tailscale account
(/collab/mine) and the Join dialog's "My computers" list reads them (room_peers.py)."""

import json
import subprocess
from types import SimpleNamespace

import pytest
from starlette.testclient import TestClient

from decompnet.app import collab, room_peers
from decompnet.network import NetworkError


def whois(monkeypatch, account, owner="7"):
    """A Tailscale that says `owner` is this computer's account and `account` is the caller's."""
    monkeypatch.setattr(collab, "_accounts", {})
    monkeypatch.setattr(collab, "tailscale_program", lambda: "/bin/tailscale")
    monkeypatch.setattr(collab, "tailscale_owner", lambda: owner)
    monkeypatch.setattr(collab.subprocess, "run", lambda cmd, **kw: subprocess.CompletedProcess(
        cmd, 0, json.dumps({"UserProfile": {"ID": account}}), ""))


def test_only_a_tailnet_address_of_your_own_account_counts(monkeypatch):
    whois(monkeypatch, 7)
    assert collab.same_account("100.101.102.103")
    assert not collab.same_account("192.168.1.20")  # a LAN address is never trusted, whatever whois says
    assert not collab.same_account("127.0.0.1")  # nor is what comes through a tunnel
    assert not collab.same_account("not an address")
    whois(monkeypatch, 8)  # another person's computer on the same tailnet
    assert not collab.same_account("100.101.102.103")
    whois(monkeypatch, 7, owner="")  # this computer doesn't know its own account
    assert not collab.same_account("100.101.102.103")


class FakeRoom:
    """The parts of a Room that /collab/mine and hello read, so these tests need no game."""
    fork = False
    settings = {"visibility": "private", "approve": False}

    def __init__(self, slug, collab_cfg):
        self.slug = slug
        self.cfg = {"rom": {"title": "Demo Quest", "game_code": "NDQ", "region": "U", "sha1": "ab12"},
                    "compiler": {"toolchain": "gcc", "flags": []}, "collab": collab_cfg}

    def invite_ok(self, code):
        return bool(self.cfg["collab"].get("open")) and code == self.cfg["collab"]["code"]

    def members(self):
        return []


def host_client(rooms, own=True, ip="100.64.0.9"):
    net = SimpleNamespace(overview=lambda slug: {"functions": 10, "matched": 3}, shutting_down=False)
    return TestClient(collab.host_app(net, rooms, own_computers=own), client=(ip, 5000))


def test_the_host_lists_an_open_address_room_for_your_own_computers_only(monkeypatch):
    rooms = {"demo": FakeRoom("demo", {"open": True, "mode": "address", "address": "http://studio.ts.net:6481/",
                                       "code": "secretcode", "visibility": "private"})}
    monkeypatch.setattr(collab, "same_account", lambda ip: ip == "100.64.0.9")
    answer = host_client(rooms).get("/collab/mine")
    assert answer.status_code == 200
    (item,) = answer.json()["rooms"]
    assert item["room"] == "demo" and item["invite"] == "secretcode" and item["address"] == "http://studio.ts.net:6481"
    assert item["sha1"] == "ab12" and item["title"] == "Demo Quest" and item["functions"] == 10
    assert host_client(rooms, ip="100.64.0.77").get("/collab/mine").status_code == 403  # someone else's computer
    assert host_client(rooms, own=False).get("/collab/mine").status_code == 403  # a tunnel's server lists nothing


def test_a_room_that_is_closed_or_behind_a_tunnel_is_not_listed(monkeypatch):
    monkeypatch.setattr(collab, "same_account", lambda ip: True)
    room = FakeRoom("demo", {"open": True, "mode": "tunnel", "code": "c"})
    client = host_client({"demo": room})
    assert client.get("/collab/mine").json()["rooms"] == []
    room.cfg["collab"].update(mode="address", address="http://studio:6481")
    assert len(client.get("/collab/mine").json()["rooms"]) == 1
    room.cfg["collab"]["open"] = False
    assert client.get("/collab/mine").json()["rooms"] == []


def status():
    return {"Self": {"UserID": 7, "DNSName": "work.mac.ts.net."}, "Peer": {
        "a": {"DNSName": "studio.tail.ts.net.", "Online": True, "UserID": 7, "OS": "macOS"},
        "b": {"DNSName": "mini.tail.ts.net.", "Online": True, "UserID": 7, "OS": "macOS"},
        "c": {"DNSName": "phone.tail.ts.net.", "Online": True, "UserID": 7, "OS": "iOS"},
        "d": {"DNSName": "sleepy.tail.ts.net.", "Online": False, "UserID": 7, "OS": "linux"},
        "e": {"DNSName": "friend.tail.ts.net.", "Online": True, "UserID": 9, "OS": "windows"}}}


def test_the_join_list_has_one_entry_per_shared_room_with_its_link():
    net = SimpleNamespace(store=SimpleNamespace(all=lambda sql: []))
    asked = []
    def ask(address):
        asked.append(address)
        return [{"room": "demo", "title": "Demo Quest", "sha1": "ab", "kind": "rom", "address": "http://studio.tail.ts.net:6481",
                 "invite": "secretcode"}] if address.startswith("studio") else []
    found = room_peers.mine(net, status=status(), ask=ask)
    assert sorted(asked) == ["mini.tail.ts.net", "studio.tail.ts.net"]  # no phone, no sleeping or other person's computer
    assert found["tailscale"] and found["name"] == "work"
    (computer,) = found["computers"]
    assert computer["name"] == "studio"
    (room,) = computer["rooms"]
    assert room["link"] == "http://studio.tail.ts.net:6481/join/secretcode#room=demo"
    assert room["have"] is None and room["joined"] is False


def test_a_game_this_computer_has_is_used_and_a_room_it_is_in_is_marked():
    configs = {1: {"rom": {"sha1": "ab12"}, "link": {"room": "joined-one"}}, 2: {"rom": {"sha1": "cd34"}}, 3: {}}
    net = SimpleNamespace(store=SimpleNamespace(all=lambda sql: [{"id": i, "slug": f"p{i}"} for i in configs]),
                          peek_project=lambda pid, sql, *args: {"config": json.dumps(configs[pid])})
    rooms = [{"room": "other", "title": "Demo", "sha1": "ab12", "address": "http://studio:6481", "invite": "c"},
             {"room": "joined-one", "title": "Demo", "sha1": "ab12", "address": "http://studio:6481", "invite": "c"},
             {"room": "new", "title": "New", "sha1": "ff00", "address": "http://studio:6481", "invite": "c"}]
    found = room_peers.mine(net, status=status(), ask=lambda address: rooms if address.startswith("studio") else [])
    assert [(r["have"], r["joined"]) for r in found["computers"][0]["rooms"]] == [("p1", False), ("p1", True), (None, False)]


def test_without_tailscale_the_list_is_empty(tmp_path, monkeypatch):
    monkeypatch.setattr(collab, "tailscale_status", lambda: None)
    assert room_peers.mine(None) == {"tailscale": False, "name": "", "computers": [], "quiet": []}


def test_asking_a_computer_that_says_nothing_gives_no_rooms(monkeypatch):
    import httpx
    def refuse(url, timeout):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(room_peers.httpx, "get", refuse)
    assert room_peers.ask("studio.ts.net") is None  # didn't answer: not the same as sharing nothing


def test_a_room_s_game_is_copied_only_to_your_own_computers(tmp_path, monkeypatch):
    rom = tmp_path / "host" / "demo.z64"
    rom.parent.mkdir()
    rom.write_bytes(b"GAMEBYTES" * 1000)
    monkeypatch.setattr(collab, "project_game", lambda net, slug: rom)
    rooms = {"demo": FakeRoom("demo", {"open": True, "mode": "address", "address": "http://studio:6481", "code": "secretcode"})}
    monkeypatch.setattr(collab, "same_account", lambda ip: ip == "100.64.0.9")
    shown = []
    got = collab.fetch_game("http://studio:6481/join/secretcode#room=demo", tmp_path / "guest", log=shown.append,
                            client=host_client(rooms))
    assert got == tmp_path / "guest" / "demo.z64" and got.read_bytes() == rom.read_bytes()
    stranger = host_client(rooms, ip="100.64.0.77")
    with pytest.raises(NetworkError, match="your own computers"):
        collab.fetch_game("http://studio:6481/join/secretcode#room=demo", tmp_path / "x", client=stranger)
    assert stranger.get("/collab/game?room=demo").status_code == 403
    assert host_client(rooms, own=False).get("/collab/game?room=demo").status_code == 403
    rooms["demo"].cfg["collab"]["open"] = False
    assert host_client(rooms).get("/collab/game?room=demo").status_code == 400  # a closed room sends nothing


class FakeNet:
    """A catalog of projects as /collab/mine reads it (summary_batch, summary, peek_project)."""
    shutting_down = False

    def __init__(self, summaries):
        self.items = {s["slug"]: s for s in summaries}

    def overview(self, slug):
        return {"functions": 10, "matched": 3}

    def summary_batch(self):
        from contextlib import nullcontext
        return nullcontext([{"slug": slug, "id": i} for i, slug in enumerate(self.items)])

    def summary(self, slug):
        return self.items[slug]

    def peek_project(self, pid, sql, *args):
        return {"config": json.dumps({"rom": {"sha1": f"sha-{pid}"}})}


def project(slug, **more):
    return {"slug": slug, "title": slug.title(), "kind": "rom", "functions": 50, "matched": 5, "room": None,
            "rom": {"game_code": "NQ", "region": "U"}} | more


def test_every_project_is_listed_only_when_the_computer_shows_them_and_a_click_opens_its_room(monkeypatch):
    net = FakeNet([project("alpha"), project("beta", room="guest"), project("gamma", broken="x"),
                   project("delta", kind="fork", ready=False), project("empty", functions=0), project("open")])
    room = FakeRoom("open", {"open": True, "mode": "address", "address": "http://studio:6481", "code": "c"})
    shown = {"on": False}
    opened = []
    monkeypatch.setattr(collab, "same_account", lambda ip: ip == "100.64.0.9")

    def client(ip="100.64.0.9"):
        app = collab.host_app(net, {"open": room}, own_computers=True, everything=lambda: shown["on"],
                              share_room=lambda slug: opened.append(slug) or f"http://studio:6481/join/new#room={slug}")
        return TestClient(app, client=(ip, 5000))

    only = client().get("/collab/mine").json()["rooms"]
    assert [r["room"] for r in only] == ["open"] and only[0]["shared"] is True  # off: just the open rooms
    assert client().post("/collab/share?room=alpha").status_code == 403
    shown["on"] = True
    everything = client().get("/collab/mine").json()["rooms"]
    assert [r["room"] for r in everything] == ["open", "alpha"]  # not a joined, broken, unbuilt or empty one
    alpha = everything[1]
    assert alpha["shared"] is False and alpha["invite"] is None and alpha["sha1"] == "sha-0" and alpha["title"] == "Alpha"
    assert client().post("/collab/share?room=alpha").json() == {"link": "http://studio:6481/join/new#room=alpha"}
    assert opened == ["alpha"]
    assert client().post("/collab/share?room=beta").status_code == 400  # one that isn't listed can't be opened
    assert client("100.64.0.77").post("/collab/share?room=alpha").status_code == 403  # someone else's computer
    assert opened == ["alpha"]


def test_a_project_that_is_not_shared_yet_has_no_link_until_its_computer_shares_it():
    net = SimpleNamespace(store=SimpleNamespace(all=lambda sql: []))
    rooms = [{"room": "alpha", "title": "Alpha", "sha1": "x", "shared": False, "address": None, "invite": None}]
    found = room_peers.mine(net, status=status(), ask=lambda address: rooms if address.startswith("studio") else [])
    (room,) = found["computers"][0]["rooms"]
    assert room["link"] is None and room["shared"] is False and room["computer_address"] == "studio.tail.ts.net"


def test_asking_a_computer_to_share_returns_its_link_or_its_reason(monkeypatch):
    monkeypatch.setattr(collab, "same_account", lambda ip: True)
    def ask(everything):
        app = collab.host_app(FakeNet([project("alpha")]), {}, own_computers=True, everything=lambda: everything,
                              share_room=lambda slug: f"http://studio:6481/join/c#room={slug}")
        return collab.request_share("http://studio:6481", "alpha", client=TestClient(app, client=("100.64.0.9", 5)))
    assert ask(True) == "http://studio:6481/join/c#room=alpha"
    with pytest.raises(NetworkError, match="isn't sharing its projects"):
        ask(False)


def test_a_computer_that_lists_nothing_is_named_with_why():
    net = SimpleNamespace(store=SimpleNamespace(all=lambda sql: []))
    answers = {"studio.tail.ts.net": None, "mini.tail.ts.net": []}
    found = room_peers.mine(net, status=status(), ask=lambda address: answers[address])
    assert found["computers"] == []
    assert found["quiet"] == [{"name": "mini", "answered": True}, {"name": "studio", "answered": False}]


def test_the_projects_are_listed_once_for_a_while(monkeypatch):
    net = FakeNet([project("alpha")])
    calls = []
    real = net.summary_batch
    net.summary_batch = lambda: calls.append(1) or real()
    assert len(collab.own_projects(net)) == 1 and len(collab.own_projects(net)) == 1
    assert len(calls) == 1  # the second ask, a few seconds later, is answered from the first


def two_computers(monkeypatch, configs, items, tmp_path):
    """open_project's surroundings: this computer's project configs and what `studio` answers; records what is called."""
    did = []
    net = SimpleNamespace(store=SimpleNamespace(all=lambda sql: [{"id": i, "slug": f"p{i}"} for i in configs]),
                          peek_project=lambda pid, sql, *args: {"config": json.dumps(configs[pid])})
    monkeypatch.setattr(collab, "request_share", lambda address, room: did.append(("share", address, room)) or
                        f"{address}/join/fresh#room={room}")

    def fetch(link, folder, log=print):
        did.append(("copy", link))
        folder.mkdir(parents=True)
        (folder / "game.z64").write_bytes(b"GAME")
        return folder / "game.z64"

    monkeypatch.setattr(collab, "fetch_game", fetch)
    monkeypatch.setattr(collab, "project_game", lambda net, slug: did.append(("own copy", slug)) or tmp_path / "own.z64")
    monkeypatch.setattr(collab, "join_room", lambda net, link, name, rom, log=print: did.append(("join", link, name)) or "opened")

    def open_it(room="demo", computer="studio.tail.ts.net", **more):
        return room_peers.open_project(net, tmp_path / "uploads", computer, room, log=lambda *_: None, status=status(),
                                       ask=lambda address: items, **more)
    return open_it, did


def test_opening_another_computers_project_shares_it_copies_the_game_and_joins(tmp_path, monkeypatch):
    items = [{"room": "demo", "sha1": "ab", "kind": "rom", "shared": False},
             {"room": "open", "sha1": "cd", "kind": "rom", "shared": True, "invite": "code", "address": "http://192.168.1.9:7000"}]
    open_it, did = two_computers(monkeypatch, {}, items, tmp_path)
    assert open_it() == "opened"
    link = "http://studio.tail.ts.net:6481/join/fresh#room=demo"
    assert did == [("share", "http://studio.tail.ts.net:6481", "demo"), ("copy", link), ("join", link, "work")]
    assert not list((tmp_path / "uploads").iterdir())  # the copied game is not left behind
    did.clear()
    open_it("open")  # shared already: not shared again (its invite would change), and reached over the tailnet
    assert [d[0] for d in did] == ["copy", "join"] and did[0][1] == "http://studio.tail.ts.net:6481/join/code#room=open"
    with pytest.raises(NetworkError, match="isn't online"):
        open_it(computer="evil.example.org")
    with pytest.raises(NetworkError, match="isn't showing"):
        open_it("gone")


def test_a_project_of_the_same_game_here_is_only_joined_when_the_user_agreed(tmp_path, monkeypatch):
    items = [{"room": "demo", "sha1": "ab", "kind": "rom", "shared": False}]
    open_it, did = two_computers(monkeypatch, {1: {"rom": {"sha1": "ab"}}}, items, tmp_path)
    with pytest.raises(NetworkError, match="its own project"):
        open_it()
    assert did == []  # nothing shared, copied or joined
    assert open_it(merge=True) == "opened"
    assert [d[0] for d in did] == ["share", "own copy", "join"]


def test_a_project_already_joined_is_recognised_by_the_computer_it_is_on(tmp_path, monkeypatch):
    """A source project may not know its game (no sha1), and two computers can have a room of the same name."""
    items = [{"room": "tree", "sha1": None, "kind": "fork", "shared": False}]
    link = {"room": "tree", "url": "http://studio.tail.ts.net:6481"}
    open_it, did = two_computers(monkeypatch, {4: {"kind": "fork", "link": link}}, items, tmp_path)
    assert open_it("tree") == "p4" and did == []
    assert open_it("tree", computer="mini.tail.ts.net") == "opened"  # the mini's own project of that name is another


def test_a_listed_project_carries_what_its_row_in_the_list_shows(monkeypatch):
    monkeypatch.setattr(collab, "same_account", lambda ip: True)
    net = FakeNet([project("alpha", platform_short="N64", bytes=400, matched_bytes=100, set_aside_bytes=0)])
    app = collab.host_app(net, {}, own_computers=True, everything=lambda: True)
    (row,) = TestClient(app, client=("100.64.0.9", 5)).get("/collab/mine").json()["rooms"]
    assert (row["platform_short"], row["bytes"], row["matched_bytes"], row["set_aside_bytes"]) == ("N64", 400, 100, 0)
    found = room_peers.mine(SimpleNamespace(store=SimpleNamespace(all=lambda sql: [])), status=status(),
                            ask=lambda address: [row] if address.startswith("studio") else [])
    assert found["computers"][0]["rooms"][0]["platform_short"] == "N64"
