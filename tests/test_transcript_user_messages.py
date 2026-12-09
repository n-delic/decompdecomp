"""Mid-session user messages are recorded in transcripts and delivered to API and CLI helpers."""
from __future__ import annotations

import json
from types import SimpleNamespace

import anyio
import pytest

from decompnet.app import tools
from decompnet.app.agents import Manager, Session
from decompnet.app.engine import RomNetwork
from decompnet.network import NetworkError


@pytest.fixture
def setup(tmp_path):
    net = RomNetwork(tmp_path / "app.db", tmp_path)
    with net.store.tx() as db:
        db.execute(
            "INSERT INTO projects(slug,name,arch,root,config) VALUES(?,?,?,?,?)",
            ("demo", "Transcript message project", "mips", str(tmp_path), "{}"),
        )
    manager = Manager(net, tmp_path, "http://127.0.0.1/mcp")
    session = Session("1", "codex", "Codex helper", "demo", "helper", {"model": "gpt-5"}, state="working")
    manager.sessions["1"] = session
    row = manager._session_begin(session)
    return net, manager, session, row


def test_send_user_message_records_immediately_and_updates_metadata(setup):
    net, manager, session, row = setup
    with pytest.raises(NetworkError, match="Enter a message"):
        manager.send_user_message("demo", 1, "   ")
    with pytest.raises(NetworkError, match="Helper not found"):
        manager.send_user_message("other", 1, "Hello")

    sent = manager.send_user_message("demo", 1, "Try option (b) from the title screen")
    assert sent["ok"] is True
    assert sent["delivery"] == "live"
    assert sent["pending"] == 1

    data = manager.transcript("demo", 1)
    assert data["helper_state"] == "working"
    assert data["helper_label"] == "Codex helper"
    assert data["helper_model"] == "gpt-5"
    assert data["pending_messages"] == 1
    assert any(
        ev["kind"] == "user_message" and ev["text"] == "Try option (b) from the title screen"
        for ev in data["events"]
    )


def test_user_messages_survive_restart_and_deliver_via_prompt(setup, tmp_path, monkeypatch):
    net, manager, session, row = setup
    session.state = "stopped"
    session.record = None
    sent = manager.send_user_message("demo", 1, "Skip scene 5 and try menu item 2")
    assert sent["delivery"] == "queued"
    assert manager.pending_user_message_count("demo", 1) == 1

    # Simulate app restart: a fresh Manager picks up undelivered messages from SQLite.
    restarted = Manager(net, tmp_path, "http://127.0.0.1/mcp")
    assert restarted.pending_user_message_count("demo", 1) == 1

    playthrough_session = Session("1", "codex", "Playthrough", "demo", "helper", {"task": "playthrough"})
    monkeypatch.setattr(restarted, "_build_prompt", lambda s: "Base playthrough prompt")
    prompt = restarted.prompt(playthrough_session)
    assert "Base playthrough prompt" in prompt
    assert "Skip scene 5 and try menu item 2" in prompt
    assert restarted.pending_user_message_count("demo", 1) == 0
    # Second prompt does not redeliver already-consumed messages.
    assert "Skip scene 5" not in restarted.prompt(playthrough_session)


def test_cli_mcp_tool_delivers_mid_session_user_message(setup, monkeypatch):
    net, manager, session, row = setup
    agent = SimpleNamespace(id=1, name="helper")
    monkeypatch.setitem(tools.HANDLERS, "get_function", lambda *a, **kw: "int f(void) { return 1; }")
    monkeypatch.setattr(tools, "_named", lambda net, agent, slug, args, tool="": args)
    mcp = tools.build_mcp(
        net,
        lambda context: (agent, "demo"),
        observe=manager.record_agent,
        deliver=manager.deliver_user_messages,
    )

    manager.send_user_message("demo", 1, "Focus on the title screen transition")
    result = anyio.run(mcp.call_tool, "get_function", {"function": "target"})
    text = "".join(getattr(block, "text", str(block)) for block in result.content)
    assert "int f(void) { return 1; }" in text
    assert "Message from the user during this session" in text
    assert "Focus on the title screen transition" in text
    assert manager.pending_user_message_count("demo", 1) == 0

    # Transcript records the user message separately and keeps the tool response clean.
    events = manager.transcript("demo", 1)["events"]
    kinds = [ev["kind"] for ev in events]
    assert "user_message" in kinds
    tool_resp = [ev for ev in events if ev["kind"] == "tool_response"][-1]
    assert "Message from the user" not in json.loads(tool_resp["text"])["content"]


def test_api_helper_delivers_mid_session_user_message_and_continues(setup, monkeypatch):
    from decompnet.agents import api as api_mod

    net, manager, session, row = setup
    session.kind = "api"
    session.options = {"base_url": "http://127.0.0.1:9999/v1", "model": "test-model", "max_steps": 5}
    agent = SimpleNamespace(id=1, name="helper")

    seen_requests: list[list[dict]] = []

    class FakeResponse:
        def __init__(self, payload: dict):
            self.status_code = 200
            self._payload = payload
            self.text = json.dumps(payload)

        def json(self):
            return self._payload

    def fake_complete(client, base, headers, request, stop, native=False, responses=False):
        seen_requests.append(json.loads(json.dumps(request["messages"])))
        if len(seen_requests) == 1:
            # User sends a message while the model is producing its first reply (with no tool calls).
            manager.send_user_message("demo", 1, "Please pick option (b)")
            return FakeResponse({"choices": [{"message": {"role": "assistant", "content": "Should I do (a) or (b)?"}}]})
        return FakeResponse({"choices": [{"message": {"role": "assistant", "content": "Going with option (b)!"}}]})

    monkeypatch.setattr(api_mod, "_complete", fake_complete)
    monkeypatch.setattr(api_mod, "context_window", lambda *a, **kw: 32000)
    monkeypatch.setattr(manager, "prepare_session", lambda s, a: None)
    monkeypatch.setattr(manager, "app_instructions", lambda s: "System instructions")
    monkeypatch.setattr(manager, "_build_prompt", lambda s: "Start working")

    api_mod.API.run(manager, session, agent)
    assert len(seen_requests) == 2
    assert seen_requests[1][-1] == {"role": "user", "content": "Please pick option (b)"}
    events = manager.transcript("demo", 1)["events"]
    texts = [ev["text"] for ev in events if ev["kind"] == "text"]
    assert "Going with option (b)!" in texts


def test_capture_playthrough_frames_snapshots_image_for_transcript(setup, tmp_path, monkeypatch):
    net, manager, session, row = setup
    sheet_dir = tmp_path / "build" / "screenshots"
    sheet_dir.mkdir(parents=True)
    png_bytes = b"\x89PNG\r\n\x1a\nfake-sheet"
    (sheet_dir / "sheet.png").write_bytes(png_bytes)

    agent = SimpleNamespace(id=1, name="helper")
    monkeypatch.setitem(
        tools.HANDLERS,
        "capture_playthrough_frames",
        lambda *a, **kw: f"Captured 4 frame(s) into `{sheet_dir / 'sheet.png'}`.",
    )
    mcp = tools.build_mcp(net, lambda context: (agent, "demo"), observe=manager.record_agent)
    anyio.run(mcp.call_tool, "capture_playthrough_frames", {"count": 4})

    events = manager.transcript("demo", 1)["events"]
    resp = json.loads([ev for ev in events if ev["kind"] == "tool_response"][-1]["text"])
    assert resp["image"].startswith("transcript/") and resp["image"].endswith(".png")
    saved = sheet_dir / resp["image"]
    assert saved.is_file() and saved.read_bytes() == png_bytes

