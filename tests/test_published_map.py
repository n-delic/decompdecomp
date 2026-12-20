"""What the ROM library and a new import take from decompile.wtf: each game's progress (read from the page's games
table, by the ROM's SHA-1) and the function names its map has, which the split starts with."""
from types import SimpleNamespace

import pytest

from decompnet.app import public_progress
from decompnet.app.engine import RomNetwork
from decompnet.app.engine.importing import names_from
from decompnet.network import NetworkError
from decompnet.rom import Picked, RomError

A, B = "a" * 40, "b" * 40
PAGE = ("<table><tbody>"
        f'<tr><td><a href="/g/{A}">A Game&#39;s Title</a></td><td>N64</td><td>41.0%</td><td>2288 of 2816</td><td>1 day</td></tr>'
        f'<tr><td><a href="/g/{B}">Another</a></td><td>PS1</td><td>100.0%</td><td>12 of 12</td><td>today</td></tr>'
        '<tr><td><a href="/g/not-a-sha1">Broken</a></td><td>N64</td><td>5%</td><td>1 of 2</td></tr>'
        "</tbody></table>")


def test_the_games_list_gives_each_games_progress_by_its_sha1(monkeypatch):
    monkeypatch.setitem(public_progress._games_kept, "at", 0.0)
    asked, clock = [], [1000.0]
    listed = {"version": 1, "games": [
        {"id": A, "title": "A Game's Title", "console": "N64", "percent": 41.0, "matched": 2288, "functions": 2816},
        {"id": B.upper(), "title": "Another", "console": "PS1", "percent": 100, "matched": 12, "functions": 12},
        {"id": "0123456789abcdef0123456789abcdef", "title": "Old id", "percent": 5, "matched": 1, "functions": 2},
        {"id": "c" * 40, "title": "No figures"},
        "not a game",
    ]}

    def get(url):
        asked.append(url)
        return listed

    def fetch(url):
        raise AssertionError("the table isn't read when the list is there")
    games = public_progress.published_games("https://page.test", get=get, fetch=fetch, now=lambda: clock[0])
    assert set(games) == {A, B}
    assert games[A] == {"title": "A Game's Title", "console": "N64", "percent": 41.0, "matched": 2288,
                        "functions": 2816, "page": f"https://page.test/g/{A}"}
    # kept a few minutes: listing the library again doesn't ask the page again
    clock[0] += 60
    public_progress.published_games("https://page.test", get=get, fetch=fetch, now=lambda: clock[0])
    clock[0] += public_progress.GAMES_KEPT_SECONDS
    public_progress.published_games("https://page.test", get=get, fetch=fetch, now=lambda: clock[0])
    assert asked == ["https://page.test/api/games", "https://page.test/api/games"]


def test_a_page_without_the_list_has_its_games_table_read(monkeypatch):
    monkeypatch.setitem(public_progress._games_kept, "at", 0.0)
    fetched = []

    def fetch(url):
        fetched.append(url)
        return PAGE
    games = public_progress.published_games("https://old.test", get=lambda url: None, fetch=fetch)
    assert fetched == ["https://old.test/"] and set(games) == {A, B}
    assert games[A]["title"] == "A Game's Title" and games[A]["percent"] == 41.0 and games[B]["functions"] == 12


def test_only_names_a_split_can_use_come_from_the_map():
    rows = [
        ["m", 0x80000460, 20, "main", -1, 0, "k1"],
        [".", 0x80001000, 9, "func_80001000", -1, 0, ""],           # a placeholder: splat names it anyway
        ["m", None, 30, "arc_procMain", -1, 0, "k2"],               # no address (a fork's map)
        ["m", 0x80002000, 5, "Class::method", -1, 0, "k3"],          # no C file can carry it
        ["m", 0x80400000, 5, "overlay_a", -1, 0, "k4"],              # two overlays at one address
        ["m", 0x80400000, 5, "overlay_b", -1, 0, "k5"],
        ["m", 0x80003000, 5, "twice", -1, 0, "k6"],                  # one name at two addresses
        ["m", 0x80004000, 5, "twice", -1, 0, "k7"],
        ["p", 0x80005000, 7, "osCreateThread", -1, 0, "k8"],
        "not a row",
    ]
    asked = []

    def get(url):
        asked.append(url)
        return {"compilers": [], "rows": rows}
    assert public_progress.published_names("https://page.test", A, get=get) == [
        "main = 0x80000460; // type:func", "osCreateThread = 0x80005000; // type:func"]
    assert asked == [f"https://page.test/g/{A}/data/functions"]
    assert public_progress.published_names("https://page.test", A, get=lambda url: None) == []


def _fixture(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    debug = SimpleNamespace(named=["own_name"], summary=lambda: "debug symbols",
                            symbol_addrs=lambda: ["own_name = 0x1000;"])
    console = SimpleNamespace(id="ps2", name="Synthetic console", debug_info=lambda *args: debug)
    picked = Picked("ps2", b"synthetic program", "game.bin", dict(title="Synthetic", size=17, game_code="TEST",
                    region="test", compiler_guess="test", sha1=A), False)
    return net, console, picked


def test_a_new_import_splits_with_the_maps_names_after_the_games_own(tmp_path, monkeypatch):
    net, console, picked = _fixture(tmp_path)
    calls, messages, asked = [], [], []
    stop = RuntimeError("split reached")

    def split_game(workdir, picked, *, log, **kwargs):
        calls.append(kwargs.get("symbols"))
        raise stop
    monkeypatch.setattr(console, "split_game", split_game, raising=False)
    with pytest.raises(RuntimeError):  # without a lookup: only the game's own names, and nothing is asked
        net.import_split(console, picked, log=messages.append)
    with names_from(lambda sha1: asked.append(sha1) or ["main = 0x80000460; // type:func"]):
        with pytest.raises(RuntimeError):
            net.import_split(console, picked, log=messages.append)
    assert asked == [A]
    assert calls == [["own_name = 0x1000;"], ["own_name = 0x1000;", "main = 0x80000460; // type:func"]]
    assert any("decompile.wtf's map of this game names 1 functions" in m for m in messages)


def test_the_maps_names_never_stop_an_import(tmp_path, monkeypatch):
    net, console, picked = _fixture(tmp_path)
    console.debug_info = lambda *args: None
    calls, messages = [], []
    stop = RuntimeError("split reached")

    def refuse_names(workdir, picked, *, log, **kwargs):
        calls.append(kwargs.get("symbols"))
        if kwargs.get("symbols"):
            raise RomError("splat refused a name")
        raise stop
    monkeypatch.setattr(console, "split_game", refuse_names, raising=False)
    with names_from(lambda sha1: ["bad = 0x80000460; // type:func"]):
        with pytest.raises(RuntimeError) as caught:
            net.import_split(console, picked, log=messages.append)
    assert caught.value is stop and calls == [["bad = 0x80000460; // type:func"], None]
    assert any("splitting without them" in m for m in messages)

    def page_down(sha1):
        raise NetworkError("the page is down")
    calls.clear()
    monkeypatch.setattr(console, "split_game", refuse_names, raising=False)
    with names_from(page_down):
        with pytest.raises(RuntimeError) as caught:
            net.import_split(console, picked, log=messages.append)
    assert caught.value is stop and calls == [None]
    assert any("Couldn't read this game's map on decompile.wtf" in m for m in messages)
