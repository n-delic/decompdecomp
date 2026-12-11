"""RAM-guided playthrough scripting (port/playthrough.py and app/playthrough_agents.py)."""

from __future__ import annotations

import struct
from types import SimpleNamespace

import pytest

from decompnet.app import playthrough_agents, tool_policy
from decompnet.app.tools import HANDLERS, _dispatch, _invoke_once, tool_names
from decompnet.network import NetworkError
from decompnet.port import playthrough
from tests.test_data_units import DATA, build


@pytest.fixture
def project(tmp_path):
    net = build(tmp_path)
    proj = net.project_row("game")
    store = net.project_store(proj["id"])
    with store.tx() as db:
        db.execute(
            "INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind,c_type,type_source,description,polished) "
            "VALUES(?, 'gGameMode', ?, 4, 'data', 's32', 'agent', 'Current mode: 0=title, 1=menu, 2=gameplay', 1)",
            (proj["id"], DATA),
        )
        db.execute(
            "INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind,c_type,type_source,description,polished) "
            "VALUES(?, 'gPlayerX', ?, 4, 'data', 'f32', 'agent', 'Player X coordinate in world units', 1)",
            (proj["id"], DATA + 0x10),
        )
        db.execute(
            "INSERT OR REPLACE INTO symbols(project_id,name,address,size,kind) "
            "VALUES(?, 'D_80000520', ?, 4, 'data')",
            (proj["id"], DATA + 0x20),
        )
    net._syms.pop(proj["id"], None)
    yield net
    if hasattr(net, "autosave"):
        net.autosave.close()


def _ram_with(values: dict) -> bytes:
    buf = bytearray(0x1000)
    for addr, spec in values.items():
        offset = addr & 0x00FFFFFF
        kind, val = spec
        if kind == "f32":
            struct.pack_into(">f", buf, offset, float(val))
        elif kind == "s32":
            struct.pack_into(">i", buf, offset, int(val))
        elif kind == "u8":
            struct.pack_into(">B", buf, offset, int(val))
    return bytes(buf)


def start(net, name: str):
    agent, _ = net.local_agent(name)
    playthrough_agents.bind(net, SimpleNamespace(options={"task": "playthrough", "per_session": 5}, slug="game"), agent)
    return agent


def test_list_polished_globals_and_search(project):
    net = project
    rows = playthrough.list_globals(net, "game", polished_only=True)
    assert [r["name"] for r in rows] == ["gGameMode", "gPlayerX"]
    assert rows[0]["width"] == "s32" and rows[1]["width"] == "f32"

    hits = playthrough.list_globals(net, "game", query="coordinate")
    assert [r["name"] for r in hits] == ["gPlayerX"]

    # Space-separated multi-keyword OR search finds both globals in one call.
    multi = playthrough.list_globals(net, "game", query="mode coordinate")
    assert {r["name"] for r in multi} == {"gGameMode", "gPlayerX"}

    table = playthrough_agents.list_globals(net, "game", query="mode")
    assert "`gGameMode`" in table and "0=title" in table and len(table) < 200


def test_script_sampling_and_milestone_verification(project):
    net = project
    agent = start(net, "player")

    def fake_run(inputs, points):
        out = {}
        for vi in points:
            if "START" in inputs and vi >= 240:
                out[vi] = _ram_with({DATA: ("s32", 2), DATA + 0x10: ("f32", 125.5)})
            elif "START" in inputs and vi >= 120:
                out[vi] = _ram_with({DATA: ("s32", 1), DATA + 0x10: ("f32", 0.0)})
            else:
                out[vi] = _ram_with({DATA: ("s32", 0), DATA + 0x10: ("f32", 0.0)})
        return out

    # Default watch_globals automatically tracks polished globals.
    report = playthrough_agents.test_script(net, agent, "game", "100:START,120:,200:A,220:", [60, 120, 240], run=fake_run)
    assert "`gGameMode`" in report and "`gPlayerX`" in report
    assert "| 0 | 1 | 2 | yes |" in report
    assert "125.5" in report
    assert net._session_diagnostic_compiles[agent.id] == 1

    # Refused when RAM assertion fails; nothing saved.
    refused = playthrough_agents.record_milestone(
        net,
        agent,
        "game",
        "Reached gameplay",
        "100:A,120:",
        240,
        [{"symbol": "gGameMode", "op": "==", "value": 2}],
        run=fake_run,
    )
    assert refused.startswith("Refused milestone")
    assert "expected == 2, got 0 (FAIL)" in refused
    assert playthrough.read(net, "game")["milestones"] == []

    # Accepted when all RAM checks pass; script + milestone persisted.
    accepted = playthrough_agents.record_milestone(
        net,
        agent,
        "game",
        "Reached gameplay",
        "100:START,120:,200:A,220:",
        240,
        [
            {"symbol": "gGameMode", "op": "==", "value": 2},
            {"symbol": "gPlayerX", "op": ">", "value": 100.0},
        ],
        note="START -> A enters Level 1",
        run=fake_run,
    )
    assert "Verified and saved milestone `Reached gameplay`" in accepted
    saved = playthrough.read(net, "game")
    assert saved["inputs"] == "100:START,120:,200:A,220:"
    assert len(saved["milestones"]) == 1 and saved["complete"] is False
    assert playthrough_agents.left(net, "game") == 1

    summary = playthrough_agents.get(net, "game")
    assert "Reached gameplay" in summary and "Polished RAM globals available: 2" in summary

    # Final milestone marks playthrough complete.
    final_res = playthrough_agents.record_milestone(
        net,
        agent,
        "game",
        "Beat game",
        "100:START,120:,200:A,220:",
        300,
        [{"symbol": f"0x{DATA:08X}", "op": ">=", "value": 2}],
        final=True,
        run=fake_run,
    )
    assert "Verified and saved milestone `Beat game`" in final_res
    assert playthrough_agents.left(net, "game") == 0
    with pytest.raises(ValueError, match="already marked complete"):
        playthrough_agents.configure(net, "game", {"task": "playthrough"}, 1)

    playthrough.reset(net, "game")
    assert playthrough_agents.left(net, "game") == 1


def test_tool_scope_rom_only_and_no_sync(project, monkeypatch):
    assert {"get_playthrough", "list_polished_globals", "test_controller_script", "record_playthrough_milestone"} <= set(
        tool_names(fork=False)
    )
    assert not {
        "get_playthrough",
        "list_polished_globals",
        "test_controller_script",
        "record_playthrough_milestone",
    } & set(tool_names(fork=True))

    net = project
    monkeypatch.setattr(net.progress, "sync", lambda *a, **k: pytest.fail("playthrough agents must not sync saved progress"))
    configured = playthrough_agents.configure(net, "game", {"task": "playthrough"}, 1)
    assert configured == {
        "task": "playthrough",
        "playthrough_id": "default",
        "compact_context": True,
        "session_tool_limit": playthrough_agents.SESSION_TOOL_LIMIT,
        "session_char_limit": playthrough_agents.SESSION_CHAR_LIMIT,
        "per_session": playthrough_agents.DEFAULT_PER_SESSION,
    }
    from decompnet.app import session_budget
    assert session_budget.start(net, 999, "game", configured) is None
    agent = start(net, "player")

    visible = set(tool_policy.visible(net, "game", list(HANDLERS), agent))
    assert visible <= playthrough_agents.TOOLS and playthrough_agents.REQUIRED <= visible
    assert tool_policy.connection_required(net, agent) == playthrough_agents.REQUIRED

    with pytest.raises(NetworkError, match="isn't one of their tools"):
        _dispatch(net, agent, "game", "claim_function", {})

    assert "Status: in progress" in _invoke_once(net, agent, "game", "get_playthrough", {})
    text = playthrough_agents.prompt(net, SimpleNamespace(options={"per_session": 4}, slug="game"))
    assert "list_polished_globals" in text and "record_playthrough_milestone" in text and "up to 4 milestones" in text
    assert "capture_playthrough_frames" in text


def test_capture_playthrough_frames_uses_saved_script_and_returns_path(project):
    net = project
    agent = start(net, "player")
    playthrough.store(net, "game", {"inputs": "120:START,150:", "target": "port", "milestones": [], "complete": False})
    seen = {}

    def fake_capture(_net, _slug, *, count, interval, cols, inputs, log=print):
        seen.update(count=count, interval=interval, cols=cols, inputs=inputs)
        return {"tiles": count, "cols": cols, "rows": 2, "width": 640, "height": 480}

    out = playthrough_agents.capture_frames(net, agent, "game", count=4, interval=1.5, cols=2, capture_fn=fake_capture)
    assert seen == {"count": 4, "interval": 1.5, "cols": 2, "inputs": "120:START,150:"}
    assert "Captured 4 frame(s)" in out and "sheet.png" in out
    assert net._session_diagnostic_compiles[agent.id] == 1


def test_controller_script_validation_rejects_literal_vi_and_bad_buttons():
    assert playthrough._normalize_inputs("10:start, 40: , 100:a+sx=60, 120:") == "10:START,40:,100:A+SX=60,120:"
    assert playthrough._normalize_inputs("") == ""
    with pytest.raises(NetworkError, match="numeric VI before"):
        playthrough._normalize_inputs("vi:START,vi:START")
    with pytest.raises(NetworkError, match="Unknown button"):
        playthrough._normalize_inputs("10:JUMP")
    with pytest.raises(NetworkError, match="non-decreasing order"):
        playthrough._normalize_inputs("100:START,50:")


def test_playthrough_notes_and_agent_metrics(project):
    net = project
    agent = start(net, "player")

    note_res = playthrough_agents.save_note(net, agent, "game", "START is bit 1 of gButtonsPressed")
    assert "1 total" in note_res
    assert "START is bit 1 of gButtonsPressed" in playthrough_agents.get(net, "game")
    # Saved findings are injected directly into subsequent sessions' startup prompt.
    startup = playthrough_agents.prompt(net, SimpleNamespace(options={"per_session": 6}, slug="game"))
    assert "Current saved playthrough state" in startup
    assert "START is bit 1 of gButtonsPressed" in startup

    def fake_run(_inputs, points):
        return {vi: _ram_with({DATA: ("s32", 2)}) for vi in points}

    playthrough_agents.test_script(net, agent, "game", "10:START,40:", [60, 120], run=fake_run)
    playthrough_agents.record_milestone(
        net,
        agent,
        "game",
        "Past title",
        "10:START,40:",
        120,
        [{"symbol": "gGameMode", "op": "==", "value": 2}],
        run=fake_run,
    )

    from decompnet.app import agent_metrics

    sess = SimpleNamespace(agent_name=agent.name, options={})
    board = agent_metrics.results(net, "game", [sess])
    row = board[agent.name]
    assert row["milestones"] == 1
    assert row["runs"] == 1
    assert row["furthest_vi"] == 120
    assert row["last_milestone"] is not None


def test_capture_playthrough_frames_returns_inline_mcp_image(project, monkeypatch):
    import base64
    from pathlib import Path

    import anyio

    from decompnet.app.tools import build_mcp
    from decompnet.port import screenshot_sheet

    net = project
    proj = net.project_row("game")
    agent = start(net, "player")
    png_bytes = b"\x89PNG\r\n\x1a\nfake-sheet"

    def fake_capture(_net, _slug, *, count, interval, cols, inputs, log=print):
        out = screenshot_sheet.folder(Path(proj["root"])) / "sheet.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(png_bytes)
        return {"tiles": count, "cols": cols, "rows": 2, "width": 640, "height": 480}

    monkeypatch.setattr(screenshot_sheet, "capture", fake_capture)
    server = build_mcp(net, lambda _ctx: (agent, "game"))

    async def call():
        return await server.call_tool("capture_playthrough_frames", {"inputs": "120:A,130:", "count": 4})

    result = anyio.run(call)
    assert len(result.content) == 2
    assert result.content[0].type == "text" and "Captured 4 frame(s)" in result.content[0].text
    assert result.content[1].type == "image"
    assert result.content[1].mime_type == "image/png"
    assert base64.b64decode(result.content[1].data) == png_bytes


def test_from_vi_tile_labels_600_char_notes_and_visual_issues(project):
    from pathlib import Path

    from decompnet.port import screenshot_sheet

    net = project
    proj = net.project_row("game")
    agent = start(net, "player")

    # 600-char notes keep longer factual findings intact without clipping at 300 chars.
    long_note = " ".join(f"fact{i}=ok" for i in range(45))
    assert 350 < len(long_note) < 600
    playthrough_agents.save_note(net, agent, "game", long_note)
    assert playthrough.read(net, "game")["notes"][0] == long_note

    # from_vi passes from_seconds to capture_fn and labels each tile's VI.
    seen = {}

    def fake_capture(_net, _slug, *, count, interval, cols, inputs, from_seconds=0.0, log=print):
        seen.update(from_seconds=from_seconds, count=count, interval=interval)
        out = screenshot_sheet.folder(Path(proj["root"])) / "sheet.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x89PNG\r\n\x1a\nbug-frame")
        return {"tiles": count, "cols": cols, "rows": 2, "width": 640, "height": 480}

    txt = playthrough_agents.capture_frames(
        net, agent, "game", inputs="900:A,930:", count=4, interval=3.0, cols=2, from_vi=1800, capture_fn=fake_capture
    )
    assert seen["from_seconds"] == 30.0
    assert "starting after VI 1800" in txt
    assert "tile 1 ≈ VI 1980 (33.0s)" in txt

    # report_visual_issue saves structured issue + preserves sheet.png snapshot.
    msg = playthrough_agents.report_issue(
        net,
        agent,
        "game",
        "Garbled logo palette",
        "THQ logo background shows wrong green palette tint on frame 4.",
        1920,
        severity="high",
    )
    assert "Logged visual issue `Garbled logo palette` at VI 1920 [high]" in msg
    assert "issue_vi1920.png" in msg
    saved = playthrough.read(net, "game")
    assert len(saved["issues"]) == 1
    assert (playthrough.folder(Path(proj["root"])) / "issue_vi1920.png").is_file()
    assert "Reported visual issues:" in playthrough_agents.get(net, "game")


def test_multiple_playthroughs_create_extend_rename_and_isolate(project):
    net = project
    # First playthrough created via configure(playthrough_new_name=...) becomes default.
    opt1 = playthrough_agents.configure(net, "game", {"task": "playthrough", "playthrough_new_name": "Main story"}, 1)
    assert opt1["playthrough_id"] == "default"
    assert playthrough.read(net, "game", "default")["name"] == "Main story"

    # Second playthrough gets its own id under build/playthrough/runs/<id>.json.
    opt2 = playthrough_agents.configure(net, "game", {"task": "playthrough", "playthrough_new_name": "Minigame 1"}, 1)
    assert opt2["playthrough_id"] == "minigame-1"
    all_pts = playthrough.list_playthroughs(net, "game")
    assert [(p["id"], p["name"]) for p in all_pts] == [("default", "Main story"), ("minigame-1", "Minigame 1")]

    # Bind two agents to separate playthroughs and verify complete isolation.
    a1, _ = net.local_agent("pt1")
    a2, _ = net.local_agent("pt2")
    playthrough_agents.bind(net, SimpleNamespace(options=opt1, slug="game"), a1)
    playthrough_agents.bind(net, SimpleNamespace(options=opt2, slug="game"), a2)

    playthrough_agents.save_note(net, a1, "game", "Main story note only")
    playthrough_agents.save_note(net, a2, "game", "Minigame 1 note only")
    assert "Main story note only" in playthrough_agents.get(net, "game", agent=a1)
    assert "Minigame 1 note only" not in playthrough_agents.get(net, "game", agent=a1)
    assert "Minigame 1 note only" in playthrough_agents.get(net, "game", agent=a2)

    # Rename keeps stable id and preserves notes.
    renamed = playthrough.rename(net, "game", "minigame-1", "EuroReptarland Run")
    assert renamed["id"] == "minigame-1" and renamed["name"] == "EuroReptarland Run"
    assert "EuroReptarland Run" in playthrough_agents.get(net, "game", agent=a2)
    assert "Minigame 1 note only" in playthrough_agents.get(net, "game", agent=a2)


def test_compact_context_persists_conversation_across_restarts(project):
    from decompnet.app import session_recovery

    net = project
    opts = playthrough_agents.configure(net, "game", {"task": "playthrough"}, 1)
    sess = SimpleNamespace(id="pt-helper-1", slug="game", options=opts)
    cid = "12345678-1234-5678-1234-567812345678"
    assert session_recovery.conversation(sess, cid) is True
    assert sess.options["focus_conversation"] == cid

    # Completing a turn or restarting keeps focus_conversation intact (unlike non-persistent tasks).
    session_recovery.completed(sess, net)
    assert sess.options["focus_conversation"] == cid


def test_parse_and_save_human_playthrough_recording(project, tmp_path):
    net = project
    # 1. Recording a new playthrough parses entries, deduplicates, and appends a trailing release.
    rec1 = tmp_path / "rec1.log"
    rec1.write_text(
        "900:A:1\n900:A+START:1\n920:A+START:1\n930:-:1\n1200:UP+SY=80:1\n",
        encoding="utf-8",
    )
    parsed = playthrough.parse_recording(rec1)
    assert parsed["inputs"] == "900:A+START,930:-,1200:UP+SY=80,1201:-"
    assert parsed["live_events"] == 4
    assert parsed["first_live_vi"] == 900
    assert parsed["max_vi"] == 1201

    created = playthrough.create(net, "game", "Human run")
    res = playthrough.save_recording(net, "game", rec1, playthrough_id=created["id"], extend=False)
    assert res["saved"] is True
    saved = playthrough.read(net, "game", created["id"])
    assert saved["inputs"] == "900:A+START,930:-,1200:UP+SY=80,1201:-"
    assert any(n.startswith("Human recorded 4 input changes up to VI 1201") for n in saved["notes"])

    # 2. Extending an existing playthrough without pressing any live buttons does NOT overwrite it.
    saved["milestones"] = [
        {"name": "past-modal", "vi": 950, "checks": []},
        {"name": "later-menu", "vi": 1500, "checks": []},
    ]
    playthrough.store(net, "game", saved, playthrough_id=created["id"])
    rec_replay_only = tmp_path / "rec_replay.log"
    rec_replay_only.write_text("900:A+START:0\n930:-:0\n", encoding="utf-8")
    no_live = playthrough.save_recording(net, "game", rec_replay_only, playthrough_id=created["id"], extend=True)
    assert no_live["saved"] is False
    assert playthrough.read(net, "game", created["id"])["inputs"] == "900:A+START,930:-,1200:UP+SY=80,1201:-"

    # 3. Extending with live input at VI 1300 preserves earlier milestones (VI 950) and trims later ones (VI 1500).
    rec_extend = tmp_path / "rec_extend.log"
    rec_extend.write_text(
        "900:A+START:0\n930:-:0\n1300:START:1\n1320:-:1\n",
        encoding="utf-8",
    )
    ext = playthrough.save_recording(net, "game", rec_extend, playthrough_id=created["id"], extend=True)
    assert ext["saved"] is True
    updated = playthrough.read(net, "game", created["id"])
    assert updated["inputs"] == "900:A+START,930:-,1300:START,1320:-"
    assert [m["name"] for m in updated["milestones"]] == ["past-modal"]
    assert sum(1 for n in updated["notes"] if n.startswith("Human recorded ")) == 1


def test_play_stop_with_recording_finalizes_and_cleans_up(project, tmp_path):
    from decompnet.port.wasm import play

    net = project
    created = playthrough.create(net, "game", "Live capture")
    rec_dir = tmp_path / "rec-session"
    rec_dir.mkdir()
    rec_file = rec_dir / "recording.log"
    rec_file.write_text("600:START:1\n615:-:1\n", encoding="utf-8")

    with play._lock:
        play._recordings["game"] = {
            "net": net,
            "playthrough_id": created["id"],
            "name": created["name"],
            "extend": False,
            "file": rec_file,
            "dir": rec_dir,
        }
    stopped, summary = play.stop_with_recording("game")
    assert stopped is False
    assert summary is not None and summary["saved"] is True
    assert not rec_dir.exists()
    assert playthrough.read(net, "game", created["id"])["inputs"] == "600:START,615:-"


def test_trim_inputs_before_and_start_vi_cutoff(project, tmp_path):
    net = project
    # Trims events at or after start_vi and releases any button still held across the boundary.
    assert playthrough.trim_inputs_before("900:A,930:-,1200:START,1230:-", 1000) == "900:A,930:-"
    assert playthrough.trim_inputs_before("900:A,930:-,1200:START,1230:-", 915) == "900:A,915:-"
    assert playthrough.trim_inputs_before("900:A,930:-", 0) == ""

    created = playthrough.create(net, "game", "Branch run")
    saved = playthrough.read(net, "game", created["id"])
    saved["inputs"] = "900:A,930:-,1500:B,1530:-"
    saved["milestones"] = [
        {"name": "m1", "vi": 950, "checks": []},
        {"name": "m2", "vi": 1400, "checks": []},
    ]
    playthrough.store(net, "game", saved, playthrough_id=created["id"])

    # Starting from VI 1000 and taking over at VI 1600 trims milestones after start_vi (1000).
    rec = tmp_path / "rec.log"
    rec.write_text("900:A:0\n930:-:0\n1600:START:1\n1620:-:1\n", encoding="utf-8")
    res = playthrough.save_recording(net, "game", rec, playthrough_id=created["id"], extend=True, start_vi=1000)
    assert res["saved"] is True
    updated = playthrough.read(net, "game", created["id"])
    assert [m["name"] for m in updated["milestones"]] == ["m1"]


def test_saved_prefix_shorthand_expands_across_tools(project):
    net = project
    # Seed a saved playthrough script on a named playthrough.
    created = playthrough.create(net, "game", "Story run")
    saved = playthrough.read(net, "game", created["id"])
    saved["inputs"] = "454:START,458:-,900:A,930:-"
    playthrough.store(net, "game", saved, playthrough_id=created["id"])

    pid = created["id"]
    assert playthrough.expand_saved_prefix(net, "game", "SAVED", playthrough_id=pid) == "454:START,458:-,900:A,930:-"
    assert (
        playthrough.expand_saved_prefix(net, "game", "SAVED,1200:B,1215:-", playthrough_id=pid)
        == "454:START,458:-,900:A,930:-,1200:B,1215:-"
    )
    assert (
        playthrough.expand_saved_prefix(net, "game", "SAVED@600,700:START,715:-", playthrough_id=pid)
        == "454:START,458:-,700:START,715:-"
    )
    # Relative +N entries after SAVED resolve against the last VI of the saved script (930).
    seen_scripts: list[str] = []

    def fake_run(inputs: str, points: list[int]) -> dict[int, bytes]:
        seen_scripts.append(inputs)
        return {p: b"\x00" * 0x1000 for p in points}

    res = playthrough.test_script(
        net, "game", "SAVED,+70:START,+15:-", [1050], ["0x80000500"],
        run=fake_run, playthrough_id=pid,
    )
    assert seen_scripts[-1] == "454:START,458:,900:A,930:,1000:START,1015:"
    assert "0x80000500" in res["text"]


def test_emulator_runner_resolves_cfg_rom_file_and_warns_on_midrun_freeze(project):
    from pathlib import Path

    net = project
    with net.progress.view():
        proj = net._project("game")
    cfg = net.cfg(proj)
    rom_rel = (cfg.get("rom") or {}).get("file")
    assert rom_rel
    rom_path = Path(proj["root"]) / rom_rel
    rom_path.parent.mkdir(parents=True, exist_ok=True)
    rom_path.write_bytes(b"\x80\x37\x12\x40" + b"\x00" * 60)

    assert playthrough._project_rom_path(net, proj) == rom_path

    # Mid-run freeze: RAM changes between VI 100 and 200, then freezes at VI 300 and 400.
    ram_a = b"\x01" * 0x1000
    ram_b = b"\x02" * 0x1000

    def fake_run(_inputs: str, points: list[int]) -> dict[int, bytes]:
        return {p: (ram_a if p <= 100 else ram_b) for p in points}

    res = playthrough.test_script(net, "game", "50:A,60:", [100, 200, 300, 400], ["0x80000500"], run=fake_run)
    assert any("save_playthrough_note(kind='softlock')" in w and "target='emulator'" in w for w in res["warnings"])


def test_freeze_surfaces_deduplicated_port_stderr_tail(project):
    net = project
    ram_a = b"\x01" * 0x1000
    ram_b = b"\x02" * 0x1000

    def fake_run(_inputs: str, points: list[int]) -> dict[int, bytes]:
        return {p: (ram_a if p <= 100 else ram_b) for p in points}

    fake_run.last_stderr = lambda: "\n".join([
        "DMA 1 (retrace 10): ROM 001000 -> 80001000, 100 bytes",
        "osPiStartDma to 846FFF00, outside the console's RAM",
        "atos -o game -l 0x1000 0x1004",
        "osPiStartDma to 846FFF00, outside the console's RAM",
        "interpreter pc: 00000000 (in C: 80120C10)",
        "running: thread 38",
        "running: thread 38",
    ])

    res = playthrough.test_script(net, "game", "50:A,60:", [100, 200, 300, 400], ["0x80000500"], run=fake_run)
    assert "Port stderr diagnostic tail:" in res["text"]
    assert "osPiStartDma to 846FFF00, outside the console's RAM (×2)" in res["text"]
    assert "interpreter pc: 00000000 (in C: 80120C10)" in res["text"]
    assert "running: thread 38 (×2)" in res["text"]
    assert "atos -o game" not in res["text"]


def test_setup_route_preserves_playthrough_options():
    from pathlib import Path
    setup_src = (Path(__file__).resolve().parents[1] / "src/decompnet/app/routes/setup.py").read_text(encoding="utf-8")
    for key in ('"playthrough_id"', '"playthrough_new_name"', '"playthrough_base_id"'):
        assert key in setup_src
    assert "NEVER pause to ask the user a question" in playthrough_agents.PROMPT
    assert "GRANULAR milestones" in playthrough_agents.PROMPT


def test_record_milestone_saves_screenshot_and_image_path_validates(project):
    from pathlib import Path

    from decompnet.port import screenshot_sheet

    net = project
    with net.progress.view():
        root = Path(net._project("game")["root"])

    created = playthrough.create(net, "game", "Visual run")
    pid = created["id"]

    def fake_run(_inputs: str, points: list[int]) -> dict[int, bytes]:
        return {p: _ram_with({DATA: ("s32", 42)}) for p in points}

    def fake_capture(_net, _slug, **_kw):
        out = screenshot_sheet.folder(root) / "sheet.png"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x89PNG\r\n\x1a\nfake")
        return {"tiles": 1}

    res = playthrough.record_milestone(
        net, "game", "Title screen", "120:START,130:", 300,
        [{"symbol": hex(DATA), "op": "==", "value": 42}],
        playthrough_id=pid, run=fake_run, capture_fn=fake_capture, verify_repeat=1,
    )
    assert res["accepted"] is True
    shot = res["milestone"]["screenshot"]
    assert shot == "milestone_vi300.png"
    assert playthrough.image_path(root, shot) is not None
    assert playthrough.image_path(root, "../secret.png") is None
    assert playthrough.image_path(root, "nope.txt") is None


def test_dead_end_note_stops_playthrough_agent_and_clears_on_human_recording(project, tmp_path):
    net = project
    assert playthrough_agents.left(net, "game") == 1
    msg = playthrough_agents.save_note(net, None, "game", "Every menu path leads to a black-screen softlock.", kind="dead_end")
    assert "dead end" in msg.lower()
    assert playthrough.read(net, "game")["dead_end"] is True
    assert playthrough_agents.left(net, "game") == 0

    # Human recording new input clears dead_end so an agent can continue from the human's progress.
    rec = tmp_path / "rec.log"
    rec.write_text("500:START:1\n510:-:1\n", encoding="utf-8")
    playthrough.save_recording(net, "game", rec, playthrough_id="default", extend=True)
    assert playthrough.read(net, "game")["dead_end"] is False
    assert playthrough_agents.left(net, "game") == 1

def _menu_game(press_vi_by_script=None):
    """A fake game: gGameMode becomes 1 at VI 130 once START is held at VI 100 (any script that has it)."""
    def run(inputs, points):
        out = {}
        for vi in points:
            mode = 1 if "100:START" in inputs and vi >= 130 else 0
            out[vi] = _ram_with({DATA: ("s32", mode), DATA + 0x10: ("f32", float(vi))})
        return out
    return run


def test_conditional_script_resolves_to_exact_vi(project):
    net = project
    run = _menu_game()
    script, notes = playthrough.expand_script(net, "game", "100:START,until(gGameMode==1;max=400):A,+20:", run)
    assert script == "100:START,130:A,150:"
    assert "VI 130" in notes[0]
    # a wait that never comes says what it saw
    with pytest.raises(NetworkError, match="not true by VI"):
        playthrough.expand_script(net, "game", "until(gGameMode==9;max=40):A", run)
    with pytest.raises(NetworkError, match="Invalid wait"):
        playthrough.expand_script(net, "game", "until(nonsense):A", run)


def test_script_and_milestone_take_conditional_inputs_and_sample_range(project):
    net = project
    agent = start(net, "player")
    run = _menu_game()
    report = playthrough_agents.test_script(
        net, agent, "game", "100:START,until(gGameMode==1;max=400):A", None, ["gGameMode"],
        sample_range="60-180/60", run=run)
    assert "until(gGameMode==1;max=400)` resolved to VI 130" in report
    assert "| 0 | 0 | 1 | yes |" in report
    assert "RAM activity" in report
    ok = playthrough_agents.record_milestone(
        net, agent, "game", "Menu", "100:START,until(gGameMode==1;max=400):A", 200,
        [{"symbol": "gGameMode", "op": "==", "value": 1}], run=run)
    assert "Verified and saved" in ok and "Deterministic over 2 runs" in ok
    assert playthrough.read(net, "game")["inputs"] == "100:START,130:A"
    with pytest.raises(NetworkError, match="at most 16"):
        playthrough.expand_sample_range("1-1000/10")


def test_stuck_game_is_reported(project):
    net = project
    agent = start(net, "player")
    frozen = lambda inputs, points: {vi: _ram_with({DATA: ("s32", 3)}) for vi in points}  # noqa: E731
    report = playthrough_agents.test_script(net, agent, "game", "10:A", [60, 120, 180], run=frozen)
    assert "RAM is identical at every sample" in report
    assert "No watched global changed" in report


def test_flaky_milestone_is_refused(project):
    net = project
    agent = start(net, "player")
    calls = []

    def flaky(inputs, points):
        calls.append(1)
        return {vi: _ram_with({DATA: ("s32", 2 if len(calls) == 1 else 5)}) for vi in points}

    res = playthrough_agents.record_milestone(
        net, agent, "game", "Flaky", "10:A", 60, [{"symbol": "gGameMode", "op": ">=", "value": 2}], run=flaky)
    assert "not deterministic" in res
    assert playthrough.read(net, "game")["milestones"] == []


def test_cross_check_records_mismatch(project):
    net = project
    agent = start(net, "player")
    good = lambda inputs, points: {vi: _ram_with({DATA: ("s32", 2)}) for vi in points}  # noqa: E731
    bad = lambda inputs, points: {vi: _ram_with({DATA: ("s32", 0)}) for vi in points}  # noqa: E731
    res = playthrough_agents.record_milestone(
        net, agent, "game", "Cross", "10:A", 60, [{"symbol": "gGameMode", "op": "==", "value": 2}],
        cross_check=True, run=good, cross_run=bad)
    assert "Verified and saved" in res and "differs" in res
    assert "Port vs emulator mismatches" in playthrough_agents.get(net, "game")
    ok = playthrough_agents.record_milestone(
        net, agent, "game", "Cross", "10:A", 60, [{"symbol": "gGameMode", "op": "==", "value": 2}],
        cross_check=True, run=good, cross_run=good)
    assert "reads the same" in ok


def test_probe_input_names_changed_globals(project):
    net = project

    def run(inputs, points):
        pressed = "100:A" in inputs
        return {vi: _ram_with({DATA: ("s32", 7 if pressed else 0), DATA + 0x20: ("s32", 9 if pressed else 0)})
                for vi in points}

    text = playthrough.probe_input(net, "game", "10:", "A", 100, run=run)["text"]
    assert "`gGameMode`" in text and "0 → 7" in text
    assert "D_80000520" in text
    nothing = playthrough.probe_input(net, "game", "10:", "A", 100, run=lambda i, p: {v: _ram_with({}) for v in p})
    assert "Nothing changed" in nothing["text"]
    with pytest.raises(NetworkError, match="Unknown button"):
        playthrough.probe_input(net, "game", "", "JUMP", 100, run=run)


def test_note_kinds_goal_replaces_and_blocked_survives(project):
    net = project
    agent = start(net, "player")
    playthrough_agents.save_note(net, agent, "game", "Reach level select next", "goal")
    playthrough_agents.save_note(net, agent, "game", "Boss door needs key; tried 6 ways", "blocked")
    playthrough_agents.save_note(net, agent, "game", "Now go for the boss room", "goal")
    for i in range(45):
        playthrough_agents.save_note(net, agent, "game", f"plain finding number {i}")
    summary = playthrough_agents.get(net, "game")
    assert summary.count("Now go for the boss room") == 1 and "Reach level select" not in summary
    assert "BLOCKED" in summary and "Boss door needs key" in summary
    with pytest.raises(NetworkError, match="kind"):
        playthrough_agents.save_note(net, agent, "game", "something", "weird")


def test_repeated_failures_tell_the_agent_to_log_blocked(project):
    net = project
    agent = start(net, "player")
    run = lambda inputs, points: {vi: _ram_with({DATA: ("s32", 0)}) for vi in points}  # noqa: E731
    msg = ""
    for _ in range(playthrough_agents.MAX_MILESTONE_FAILURES):
        msg = playthrough_agents.record_milestone(
            net, agent, "game", "Impossible", "10:A", 60, [{"symbol": "gGameMode", "op": "==", "value": 2}], run=run)
    assert "kind='blocked'" in msg


def test_probe_tool_is_registered():
    assert "probe_input_effect" in HANDLERS and "probe_input_effect" in playthrough_agents.TOOLS
    assert "probe_input_effect" in set(tool_names(fork=False))


def _store_dev_boot_recipe(net, slug: str = "game"):
    from decompnet.port import dev_boot

    recipe = dev_boot.parse({
        "state": "gameplay",
        "redirect": {"from": "0x80100000", "to": "0x80100100"},
        "writes": [{"address": "0x80020000", "size": 4, "value": "0x00000002", "at": 10}],
        "reach": {"vi": 120, "checks": [{"address": "0x80020000", "size": 4, "equals": "0x00000002"}]},
        "note": "skip title",
    })
    dev_boot.store(net, slug, recipe, {"status": "accepted", "vi": 120, "at": 1})
    return recipe


def test_dev_boot_playthrough_requires_recipe_and_persists(project):
    net = project
    with pytest.raises(NetworkError, match="no dev boot"):
        playthrough.create(net, "game", "Fast run", dev_boot=True)

    _store_dev_boot_recipe(net, "game")
    created = playthrough.create(net, "game", "Fast run", dev_boot=True)
    assert created["dev_boot"] is True
    loaded = playthrough.read(net, "game", created["id"])
    assert loaded["dev_boot"] is True

    opts = playthrough_agents.configure(
        net, "game",
        {"task": "playthrough", "playthrough_id": "__new__", "playthrough_new_name": "Agent dev boot", "playthrough_dev_boot": True},
        1,
    )
    assert "playthrough_dev_boot" not in opts
    agent_pt = playthrough.read(net, "game", opts["playthrough_id"])
    assert agent_pt["dev_boot"] is True

    summary = playthrough_agents.get(net, "game", playthrough_id=opts["playthrough_id"])
    assert "starts from dev boot" in summary
    assert "gameplay" in summary and "VI 120" in summary


def test_dev_boot_playthrough_threads_flag_into_runners_and_capture(project, monkeypatch):
    net = project
    _store_dev_boot_recipe(net, "game")
    pt = playthrough.create(net, "game", "Fast run", dev_boot=True)

    picked = []

    def fake_pick(net_, slug_, target_, expansion_pak=False, *, use_dev_boot=False, run=None, log=print):
        picked.append((target_, use_dev_boot))
        return lambda inputs, points: {vi: _ram_with({DATA: ("s32", 2)}) for vi in points}

    monkeypatch.setattr(playthrough, "_pick_runner", fake_pick)
    playthrough.test_script(net, "game", "10:A", [60], ["gGameMode"], playthrough_id=pt["id"])
    assert picked[-1] == ("port", True)

    captured = []

    def fake_capture(net_, slug_, **kwargs):
        captured.append(kwargs)
        return {"tiles": 1, "cols": 1, "rows": 1, "width": 320, "height": 240}

    playthrough.capture_frames(net, "game", inputs="10:A", count=1, playthrough_id=pt["id"], capture_fn=fake_capture)
    assert captured[-1].get("dev_boot") is True

    normal = playthrough.create(net, "game", "Normal run", dev_boot=False)
    playthrough.capture_frames(net, "game", inputs="10:A", count=1, playthrough_id=normal["id"], capture_fn=fake_capture)
    assert "dev_boot" not in captured[-1]


def test_playthrough_clock_persists_and_defaults_to_vi(project):
    net = project
    pt = playthrough.create(net, "game", "Swap clocked")
    assert pt["clock"] == "vi"
    pt["clock"] = "frames"
    playthrough.store(net, "game", pt, playthrough_id=pt["id"])
    assert playthrough.read(net, "game", pt["id"])["clock"] == "frames"
    pt["clock"] = "invalid"
    playthrough.store(net, "game", pt, playthrough_id=pt["id"])
    assert playthrough.read(net, "game", pt["id"])["clock"] == "vi"


def test_play_replay_sets_env_and_cleans_up_without_recording(project, monkeypatch, tmp_path):
    from decompnet.port.wasm import build as wasm_build
    from decompnet.port.wasm import play as wasm_play

    net = project
    rom = tmp_path / "game.z64"
    rom.write_bytes(b"\x00" * 64)
    prog = tmp_path / "out" / "game"
    prog.parent.mkdir()
    prog.write_text("#!/bin/sh\n", encoding="utf-8")

    monkeypatch.setattr(wasm_play, "game", lambda n, s: (tmp_path, {"rom": {"title": "Game"}}, rom))
    monkeypatch.setattr(wasm_play, "inputs", lambda n, s, log=print: {})
    monkeypatch.setattr(wasm_build, "build", lambda *a, **kw: prog)
    monkeypatch.setattr(wasm_play, "unlisted_entries", lambda n, s: [])
    monkeypatch.setattr(wasm_play, "_answers", lambda port: True)
    monkeypatch.setattr(wasm_play, "_open_window", lambda *a, **kw: False)

    seen_env = {}

    class FakeProc:
        pid = 12345
        def __init__(self, cmd, **kw):
            seen_env.update(kw["env"])
            self._alive = True
        def poll(self):
            return None if self._alive else 0
        def terminate(self):
            self._alive = False
        def wait(self, timeout=None):
            self._alive = False
            return 0
        def kill(self):
            self._alive = False

    monkeypatch.setattr(wasm_play.subprocess, "Popen", FakeProc)
    try:
        res = wasm_play.play(
            net, "game",
            replay_playthrough={"playthrough_id": "antigravity-progress", "name": "Antigravity Progress",
                                "inputs": "300:START,320:", "clock": "swaps", "vtime": True},
        )
        assert res["replaying"] == {"playthrough_id": "antigravity-progress", "name": "Antigravity Progress"}
        assert "recording" not in res
        assert seen_env["PORT_INPUT"] == "300:START,320:"
        assert "PORT_INPUT_CLOCK" not in seen_env
        assert seen_env["PORT_VTIME"] == "1"
        assert "PORT_FAST_FORWARD_UNTIL" not in seen_env
        assert "PORT_INPUT_RECORD" not in seen_env
        assert wasm_play.running_result("game")["replaying"]["name"] == "Antigravity Progress"
    finally:
        stopped, summary = wasm_play.stop_with_recording("game")
        assert stopped is True
        assert summary is None
        assert wasm_play.running_result("game") is None
