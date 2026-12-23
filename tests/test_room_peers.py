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
    assert room_peers.mine(None) == {"tailscale": False, "name": "", "computers": []}


def test_asking_a_computer_that_says_nothing_gives_no_rooms(monkeypatch):
    import httpx
    def refuse(url, timeout):
        raise httpx.ConnectError("no")
    monkeypatch.setattr(room_peers.httpx, "get", refuse)
    assert room_peers.ask("studio.ts.net") == []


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
