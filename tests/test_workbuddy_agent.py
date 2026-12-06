"""WorkBuddy's CodeBuddy Code CLI: its models come from `--help`, a session allows only decompdecomp's tools, and the
copy inside WorkBuddy.app is found when npm's isn't on PATH."""

from decompnet import agents
from decompnet.app import agents as helpers

HELP = """  --model <model>   Model for the current session. Please provide the model ID. Currently supported: (default-model,
 fast-model, deep-model, hy3, glm-5.3, kimi-k3)
  --effort <level>  Reasoning effort level"""


def test_models_are_read_from_help_aliases_first():
    found = agents.get("workbuddy").read_models(HELP.splitlines())
    assert [m["id"] for m in found] == ["default-model", "fast-model", "deep-model", "hy3", "glm-5.3", "kimi-k3"]
    assert found[2]["note"] == "the strongest"
    assert agents.get("workbuddy").read_models(["no list here"]) == []


def test_a_session_has_only_decomps_tools_and_takes_model_and_effort(tmp_path):
    cmd, env = agents.get("workbuddy").session_command("codebuddy", tmp_path, "http://127.0.0.1:1/mcp", "tok", "hy3#high")
    assert cmd[:4] == ["codebuddy", "-p", "--output-format", "stream-json"] and env == {}
    assert "--strict-mcp-config" in cmd and cmd[cmd.index("--allowedTools") + 1] == "mcp__decomp"
    assert {"Bash", "Edit", "Write", "Read"} <= set(cmd[cmd.index("--disallowedTools") + 1].split(","))
    assert cmd[-4:] == ["--model", "hy3", "--effort", "high"]
    assert "tok" in (tmp_path / "mcp.json").read_text() and not any("tok" in a for a in cmd)


def test_the_cli_inside_the_app_bundle_is_found(tmp_path, monkeypatch):
    exe = tmp_path / "WorkBuddy.app" / "codebuddy"
    exe.parent.mkdir()
    exe.write_text("#!/bin/sh\n")
    exe.chmod(0o755)
    monkeypatch.setenv("PATH", str(tmp_path / "empty"))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    monkeypatch.setenv("NVM_DIR", str(tmp_path / "nvm"))
    monkeypatch.setattr(agents.get("workbuddy"), "places", (str(exe),))
    assert helpers._which("codebuddy") == str(exe)


def test_its_events_read_like_claude_codes():
    line = '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"mcp__decomp__claim","input":{}}]}}'
    assert any(kind == "tool" for kind, _ in agents.get("workbuddy").parse_line(line, {}))


def test_signed_out_is_a_fatal_error_with_the_signin():
    w = agents.get("workbuddy")
    line = '{"type":"assistant","message":{"content":[{"type":"text","text":"Authentication required. Please use /login command to sign in to your account"}]}}'
    [(kind, said)] = w.parse_line(line, {})
    assert kind == "error" and "/login" in said and w.fatal(said)
    assert not w.fatal("rate limited, try again")


def test_deferred_mcp_calls_are_allowed_and_shown_as_the_tool_they_run(tmp_path):
    """CodeBuddy calls MCP tools through DeferExecuteTool: denied, a helper never reached project_info."""
    w = agents.get("workbuddy")
    cmd, _ = w.session_command("codebuddy", tmp_path, "http://127.0.0.1:1/mcp", "tok", "")
    allowed = cmd[cmd.index("--allowedTools") + 1:cmd.index("--disallowedTools")]
    assert "DeferExecuteTool" in allowed and "mcp__decomp" in allowed and "Bash" not in allowed
    line = ('{"type":"assistant","message":{"content":[{"type":"tool_use","name":"DeferExecuteTool",'
            '"input":{"params":{"detail":false},"toolName":"mcp__decomp__project_info"}}]}}')
    assert ("tool", "project_info(False)") in w.parse_line(line, {})
