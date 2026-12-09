"""Tests for the console-extensible SDK globals catalog (app/sdk_globals.py)."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from decompnet import consoles
from decompnet.app import global_polish, global_types, globals_view, sdk_globals
from tests.test_data_units import DATA, build


@pytest.fixture
def project(tmp_path):
    net = build(tmp_path)
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    with store.tx() as db:
        # Case A: fixed N64 boot global at 0x80000300 with auto D_ name
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000300', ?, 0, 'data')",
            (proj["id"], 0x80000300),
        )
        # Case C: already-named SDK global
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, '__osRunningThread', ?, 0, 'bss')",
            (proj["id"], DATA),
        )
        # Case B targets: relocatable SDK globals with auto D_ names
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000510', ?, 0, 'bss')",
            (proj["id"], DATA + 0x10),
        )
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000520', ?, 0, 'bss')",
            (proj["id"], DATA + 0x20),
        )
        # Non-SDK game global
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000540', ?, 4, 'bss')",
            (proj["id"], DATA + 0x40),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,vram,size,status,relocs) VALUES(?, 'game_loop', ?, 16, 'open', ?)",
            (
                proj["id"],
                0x80000480,
                json.dumps([
                    [0, 0, 0x80000300],
                    [4, 0, DATA],
                    [8, 0, DATA + 0x10],
                    [12, 0, DATA + 0x40],
                ]),
            ),
        )
    net._syms.pop(proj["id"], None)
    yield net
    if hasattr(net, "autosave"):
        net.autosave.close()


def test_every_console_sdk_globals_catalog_is_valid():
    checked = 0
    for console in consoles.CONSOLES:
        if not getattr(console, "sdk_globals_table", ""):
            continue
        catalog = sdk_globals.load_catalog(console)
        assert catalog is not None
        assert catalog.fixed or catalog.by_name
        for addr, entry in catalog.fixed.items():
            assert isinstance(addr, int) and addr > 0
            assert globals_view.C_TYPE.match(entry.c_type), f"{entry.name}: invalid c_type {entry.c_type!r}"
            assert not globals_view.is_placeholder_type(entry.c_type), f"{entry.name}: placeholder c_type {entry.c_type!r}"
            assert len(entry.description) >= 10
        for name, entry in catalog.by_name.items():
            assert name
            assert globals_view.C_TYPE.match(entry.c_type), f"{entry.name}: invalid c_type {entry.c_type!r}"
            assert not globals_view.is_placeholder_type(entry.c_type), f"{entry.name}: placeholder c_type {entry.c_type!r}"
            assert len(entry.description) >= 10
        checked += 1
    assert checked >= 3


def test_cases_a_b_c_precedence_idempotency_and_polish_skip(project, monkeypatch):
    net = project
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    fn = store.one("SELECT id, size FROM functions WHERE project_id=? AND name='game_loop'", proj["id"])

    # Stub rename_symbols so the synthetic project doesn't need a real compiler.
    def fake_rename_symbols(_agent, _slug, pairs, _msg=""):
        with store.tx() as db:
            for old, new in pairs:
                db.execute("UPDATE symbols SET name=? WHERE project_id=? AND name=?", (new, proj["id"], old))
        net._syms.pop(proj["id"], None)

    monkeypatch.setattr(net, "rename_symbols", fake_rename_symbols)
    monkeypatch.setattr(
        "decompnet.app.sdk_identity.naming_prints",
        lambda _net, _proj: {fn["id"]: SimpleNamespace(key="fakefp", size=fn["size"])},
    )

    # reloc_index=2 in game_loop points to DATA+0x10 -> unanimous match for __osViCurr.
    # Conflicting votes on DATA+0x20 (two different names) must be rejected.
    reloc_table = {
        ("fakefp", fn["size"]): [
            (2, 0, "__osViCurr"),
        ],
    }

    with net.progress.view():
        res = sdk_globals.apply_project(net, "game", allow_rename=True, reloc_table=reloc_table)
        assert res["matched"] == 3  # osTvType (A), __osRunningThread (C), __osViCurr (B)
        assert res["renamed"] == 2  # D_80000300 -> osTvType, D_80000510 -> __osViCurr
        assert res["updated"] == 3

        listing = globals_view.globals_list(net, "game")
        by_addr = {r[1]: dict(zip(listing["keys"], r)) for r in listing["rows"]}
        assert by_addr[0x80000300]["name"] == "osTvType"
        assert by_addr[0x80000300]["type"] == "s32" and by_addr[0x80000300]["type_source"] == "sdk"
        assert by_addr[0x80000300]["polished"] is True and "IPL3" in by_addr[0x80000300]["description"]

        assert by_addr[DATA]["name"] == "__osRunningThread"
        assert by_addr[DATA]["type"] == "OSThread *" and by_addr[DATA]["polished"] is True

        assert by_addr[DATA + 0x10]["name"] == "__osViCurr"
        assert by_addr[DATA + 0x10]["type"] == "__OSViContext *" and by_addr[DATA + 0x10]["polished"] is True

        # Idempotent on second run.
        again = sdk_globals.apply_project(net, "game", allow_rename=True, reloc_table=reloc_table)
        assert again["renamed"] == 0 and again["updated"] == 0

        # global_types.record() must not overwrite type_source='sdk'.
        assert global_types.record(store, proj["id"], {"__osRunningThread": ("u32", 4)}) == 0
        assert store.one("SELECT c_type FROM symbols WHERE project_id=? AND address=?", proj["id"], DATA)["c_type"] == "OSThread *"

        # Polished SDK globals are automatically skipped by global_polish.queue(); only the game global remains.
        assert global_polish.queue(net, proj) == [DATA + 0x40]


def test_unanimous_filter_rejects_conflicting_reloc_votes():
    e1 = sdk_globals.Entry("__osViCurr", "__OSViContext *", 4, "libultra", "active VI context")
    e2 = sdk_globals.Entry("__osViNext", "__OSViContext *", 4, "libultra", "pending VI context")
    # Same address mapped to two different names -> rejected.
    assert sdk_globals._resolve_unanimous([(0x80001000, e1), (0x80001000, e2)]) == {}
    # Same name mapped to two different addresses -> rejected.
    assert sdk_globals._resolve_unanimous([(0x80001000, e1), (0x80002000, e1)]) == {}
    # Clean 1-to-1 pair -> accepted.
    assert sdk_globals._resolve_unanimous([(0x80001000, e1), (0x80001000, e1), (0x80002000, e2)]) == {
        0x80001000: e1,
        0x80002000: e2,
    }
