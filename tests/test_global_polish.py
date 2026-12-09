"""Global-polishing agents (app/global_polish.py): queue priority, leases, tool scope, polishing, and persistence."""

from __future__ import annotations

import json
from types import SimpleNamespace

import pytest

from decompnet.app import global_polish, globals_view, tool_policy
from decompnet.app.tools import HANDLERS, _dispatch, _invoke_once, tool_names
from decompnet.network import NetworkError
from tests.test_data_units import DATA, build


@pytest.fixture
def project(tmp_path):
    net = build(tmp_path)
    # Add a second function referencing DATA+0x10 so DATA+0x10 has 2 referencing functions vs 1 for DATA.
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    with store.tx() as db:
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000500', ?, 16, 'data')",
            (proj["id"], DATA),
        )
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000510', ?, 4, 'data')",
            (proj["id"], DATA + 0x10),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,vram,size,status,relocs,matched_source) "
            "VALUES(?, 'update_count', ?, 16, 'matched', ?, ?)",
            (
                proj["id"],
                0x80000480,
                json.dumps([[0, 0, DATA + 0x10]]),
                "extern s32 D_80000510;\nvoid update_count(void) {\n    D_80000510++;\n}\n",
            ),
        )
    net._syms.pop(proj["id"], None)
    yield net
    if hasattr(net, "autosave"):
        net.autosave.close()


def start(net, name: str):
    agent, _ = net.local_agent(name)
    global_polish.bind(net, SimpleNamespace(options={"task": "globals", "per_session": 5}, slug="game"), agent)
    return agent


def test_queue_orders_most_referenced_first_and_tracks_leases_and_notes(project):
    net = project
    with net.progress.view():
        proj = net.project_row("game")
        # DATA+0x10 has 2 referencing functions (`boot`, `update_count`), DATA has 1 (`boot`).
        assert global_polish.queue(net, proj) == [DATA + 0x10, DATA]
        assert global_polish.left(net, "game") == 2

        first, second = start(net, "one"), start(net, "two")
        brief = global_polish.claim(net, first, "game")
        assert brief.startswith("Claimed D_80000510")
        assert "Referenced by 2 function(s):" in brief
        assert "update_count" in brief
        assert "D_80000510++;" in brief  # matched snippet included

        # Re-claiming returns the held global; a second agent gets the next one.
        assert global_polish.claim(net, first, "game").startswith("Claimed D_80000510")
        assert global_polish.claim(net, second, "game").startswith("Claimed D_80000500")
        assert global_polish.claim(net, second, "game", "D_80000510") == "Another agent holds that global."

        # Releasing moves it behind untried globals and preserves the handoff note.
        global_polish.release(net, first, "game", "D_80000510", "incremented every frame in update_count")
        assert global_polish.queue(net, proj) == [DATA, DATA + 0x10]
        global_polish.release(net, second, "game", "D_80000500")

        third = start(net, "three")
        again = global_polish.claim(net, third, "game", "D_80000510")
        assert "A previous try left this note:\nincremented every frame in update_count" in again


def test_jump_tables_are_excluded_from_global_polish_queue(project):
    net = project
    with net.store.tx() as db:
        db.execute("UPDATE symbols SET kind='jtbl', name='jtbl_boot' WHERE project_id=1 AND address=?", (DATA,))
    with net.progress.view():
        assert global_polish.queue(net, net.project_row("game")) == [DATA + 0x10]


def test_tool_scope_and_guard(project):
    net = project
    with net.progress.view():
        agent = start(net, "polisher")
        visible = set(tool_policy.visible(net, "game", list(HANDLERS), agent))
        assert visible <= global_polish.TOOLS and global_polish.REQUIRED <= visible
        assert tool_policy.connection_required(net, agent) == global_polish.REQUIRED

        with pytest.raises(NetworkError, match="isn't one of their tools"):
            _dispatch(net, agent, "game", "claim_function", {})

        with pytest.raises(NetworkError, match="Claim this global first"):
            global_polish.guard(net, agent, "game", "polish_global", {
                "name": "D_80000510",
                "description": "Frame counter incremented each tick",
            })

        global_polish.claim(net, agent, "game")
        global_polish.guard(net, agent, "game", "polish_global", {
            "name": "D_80000510",
            "description": "Frame counter incremented each tick",
        })

        # Unrelated task agents aren't constrained by global_polish.guard.
        other, _ = net.local_agent("matcher")
        global_polish.guard(net, other, "game", "claim_function", {})


def test_polish_global_records_type_description_and_clears_queue(project, monkeypatch):
    net = project
    with net.progress.view():
        agent = start(net, "polisher")
        global_polish.claim(net, agent, "game")

        with pytest.raises(NetworkError, match="at least 8 characters"):
            HANDLERS["polish_global"](net, agent, "game", "D_80000510", "short", "gFrameCounter")

        # Auto-generated address names (D_*, gUnknown_*, etc.) cannot be marked polished without a human-readable name.
        with pytest.raises(NetworkError, match="auto-generated address name"):
            HANDLERS["polish_global"](
                net,
                agent,
                "game",
                "D_80000510",
                "Global frame counter incremented once per tick in update_count.",
                "",
                "s32",
            )
        with pytest.raises(NetworkError, match="auto-generated address name"):
            HANDLERS["polish_global"](
                net,
                agent,
                "game",
                "D_80000510",
                "Global frame counter incremented once per tick in update_count.",
                "gUnknown_80000510",
                "s32",
            )

        # Stub rename_symbol in this synthetic fixture (no compiler needed) so we verify the rename path cleanly.
        def fake_rename(_agent, _slug, old, new, _msg=""):
            proj = net.project_row("game")
            with net.project_store(proj["id"]).tx() as db:
                db.execute("UPDATE symbols SET name=? WHERE project_id=? AND name=?", (new, proj["id"], old))
            net._syms.pop(proj["id"], None)
            return f"Renamed {old} -> {new}"

        monkeypatch.setattr(net, "rename_symbol", fake_rename)

        res = HANDLERS["polish_global"](
            net,
            agent,
            "game",
            "D_80000510",
            "Global frame counter incremented once per tick in update_count.",
            "gFrameCounter",
            "s32",
            False,
        )
        assert "Polished gFrameCounter" in res
        assert res.endswith("claim_global() for the next global.")
        assert "Size note:" not in res
        assert net._session_diagnostic_compiles[agent.id] == 1

        proj = net.project_row("game")
        assert global_polish.queue(net, proj) == [DATA]
        assert global_polish._held(net, proj, agent) == set()

        listing = globals_view.globals_list(net, "game")
        assert listing["polished"] == 1
        by_addr = {r[1]: dict(zip(listing["keys"], r)) for r in listing["rows"]}
        assert by_addr[DATA + 0x10]["name"] == "gFrameCounter"
        assert by_addr[DATA + 0x10]["polished"] is True
        assert by_addr[DATA + 0x10]["type"] == "s32"
        assert "frame counter" in by_addr[DATA + 0x10]["description"]


def test_optimizations_autoclaim_priority_nearby_context_and_size_warn(project, monkeypatch):
    net = project
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    with store.tx() as db:
        # Already-named global referenced by game code (should come after unnamed D_* globals).
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'osTvType', ?, 4, 'data')",
            (proj["id"], DATA + 0x20),
        )
        # SDK-only global referenced only by a set-aside SDK function (should come last).
        db.execute(
            "INSERT OR IGNORE INTO symbols(project_id,name,address,size,kind) VALUES(?, 'D_80000530', ?, 4, 'data')",
            (proj["id"], DATA + 0x30),
        )
        db.execute(
            "INSERT INTO functions(project_id,name,vram,size,status,relocs,meta) "
            "VALUES(?, 'sdk_init', ?, 16, 'asm', ?, '{\"set_aside\":\"sdk\"}')",
            (proj["id"], 0x80000490, json.dumps([[0, 0, DATA + 0x30]])),
        )
        # Make update_count also reference osTvType (so osTvType has 1 game ref, same as DATA).
        db.execute(
            "UPDATE functions SET relocs=? WHERE project_id=? AND name='update_count'",
            (json.dumps([[0, 0, DATA + 0x10], [4, 0, DATA + 0x20]]), proj["id"]),
        )
        # Add a context.h declaration for D_80000510.
        db.execute(
            "INSERT INTO context_versions(project_id, version, header, unit, created_at) "
            "VALUES(?, 99, 'extern s32 D_80000510;\n', '', 0)",
            (proj["id"],),
        )
    net._syms.pop(proj["id"], None)

    def fake_rename(_agent, _slug, old, new, _msg=""):
        with store.tx() as db:
            db.execute("UPDATE symbols SET name=? WHERE project_id=? AND name=?", (new, proj["id"], old))
        net._syms.pop(proj["id"], None)
        return f"Renamed {old} -> {new}"

    monkeypatch.setattr(net, "rename_symbol", fake_rename)

    with net.progress.view():
        # Priority: game-code unnamed (DATA+0x10 with 2 refs, DATA with 1 ref), then already-named (osTvType), then SDK-only (DATA+0x30).
        assert global_polish.queue(net, proj) == [DATA + 0x10, DATA, DATA + 0x20, DATA + 0x30]

        agent = start(net, "polisher")
        brief = global_polish.claim(net, agent, "game")
        # Brief includes existing context.h declaration and nearby globals within ±0x40.
        assert "Existing context.h declaration:" in brief
        assert "extern s32 D_80000510;" in brief
        assert "Nearby globals" in brief
        assert "`D_80000500`" in brief and "`osTvType`" in brief

        # Default claim_next=True auto-claims DATA and appends its brief; mismatched c_type warns on size.
        res = HANDLERS["polish_global"](
            net,
            agent,
            "game",
            "D_80000510",
            "Global frame counter incremented once per tick.",
            "gFrameCounter",
            "u8",
        )
        assert "Polished gFrameCounter" in res
        assert "Size note: recorded symbol size is 4 bytes, but `u8` is 1 bytes" in res
        assert "Claimed D_80000500" in res
        assert global_polish._held(net, proj, agent) == {DATA}


def test_rom_only_tools_prompt_and_configure(project):
    assert {"claim_global", "polish_global", "release_global"} <= set(tool_names(fork=False))
    assert not {"claim_global", "polish_global", "release_global"} & set(tool_names(fork=True))
    net = project
    assert global_polish.configure(net, "game", {"task": "globals"}, 1) == {"task": "globals"}
    with net.progress.view():
        text = global_polish.prompt(net, SimpleNamespace(options={"per_session": 5}, slug="game"))
    assert "claim_global()" in text and "polish_global(" in text and "up to 5 globals" in text


def test_claim_does_not_force_progress_sync(project, monkeypatch):
    net = project
    monkeypatch.setattr(net.progress, "sync", lambda *a, **k: pytest.fail("claim_global must not sync saved progress"))
    assert global_polish.configure(net, "game", {"task": "globals"}, 1) == {"task": "globals"}
    assert global_polish.left(net, "game") == 2
    agent = start(net, "polisher")
    assert _invoke_once(net, agent, "game", "claim_global", {}).startswith("Claimed D_80000510")


def test_polish_global_requires_real_non_placeholder_c_type(project, monkeypatch):
    net = project
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    renamed: list[tuple[str, str]] = []

    def fake_rename(_agent, _slug, old, new, _msg=""):
        renamed.append((old, new))
        with store.tx() as db:
            db.execute("UPDATE symbols SET name=? WHERE project_id=? AND name=?", (new, proj["id"], old))
        net._syms.pop(proj["id"], None)
        return f"Renamed {old} -> {new}"

    monkeypatch.setattr(net, "rename_symbol", fake_rename)

    with net.progress.view():
        agent = start(net, "polisher")
        global_polish.claim(net, agent, "game")

        # Missing c_type when symbols.c_type is empty is refused without renaming.
        with pytest.raises(NetworkError, match="no C type yet"):
            HANDLERS["polish_global"](
                net, agent, "game", "D_80000510",
                "Global frame counter incremented once per tick.", "gFrameCounter", "", False,
            )
        assert renamed == []

        # Placeholder types passed directly are refused without renaming.
        for bad in ("M2C_UNK", "M2C_UNK *", "M2C_UNK[4]", "UNK_TYPE", "UNK_PTR", "UNK_RET", "UNK_ARGS"):
            with pytest.raises(NetworkError, match="m2c placeholder"):
                HANDLERS["polish_global"](
                    net, agent, "game", "D_80000510",
                    "Global frame counter incremented once per tick.", "gFrameCounter", bad, False,
                )
        assert renamed == []

        # A pre-existing legacy M2C_UNK in symbols.c_type cannot be kept as polished without passing a real c_type.
        with store.tx() as db:
            db.execute("UPDATE symbols SET c_type='M2C_UNK', type_source='match' WHERE project_id=? AND address=?",
                       (proj["id"], DATA + 0x10))
        brief = global_polish.claim(net, agent, "game", "D_80000510")
        assert "m2c placeholder, replace with a real C type" in brief
        with pytest.raises(NetworkError, match="m2c placeholder"):
            HANDLERS["polish_global"](
                net, agent, "game", "D_80000510",
                "Global frame counter incremented once per tick.", "gFrameCounter", "", False,
            )
        assert renamed == []

        # Passing a real c_type replaces the legacy M2C_UNK and succeeds.
        res = HANDLERS["polish_global"](
            net, agent, "game", "D_80000510",
            "Global frame counter incremented once per tick.", "gFrameCounter", "s32", False,
        )
        assert "Polished gFrameCounter" in res
        row = globals_view.resolve_global(store, proj["id"], "gFrameCounter")
        assert row["c_type"] == "s32" and bool(row["polished"]) is True

        # An existing real non-placeholder symbols.c_type lets polish_global omit c_type.
        with store.tx() as db:
            db.execute("UPDATE symbols SET c_type='f32', type_source='match' WHERE project_id=? AND address=?",
                       (proj["id"], DATA))
        global_polish.claim(net, agent, "game", "D_80000500")
        res2 = HANDLERS["polish_global"](
            net, agent, "game", "D_80000500",
            "Camera pitch angle stored in radians.", "gCameraPitch", "", False,
        )
        assert "Polished gCameraPitch" in res2
        row2 = globals_view.resolve_global(store, proj["id"], "gCameraPitch")
        assert row2["c_type"] == "f32" and bool(row2["polished"]) is True
