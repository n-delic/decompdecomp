"""WorkBuddy, Tencent's agent app, and the CodeBuddy Code CLI (`codebuddy`) that runs its sessions. WorkBuddy ships
the CLI inside its app bundle (macOS: WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy), and npm
installs it on its own (@tencent-ai/codebuddy-code); either is found (`places`).

Its headless mode follows Claude Code's: `codebuddy -p --output-format stream-json`, the prompt on stdin, the app's
MCP server as its only one (--mcp-config with --strict-mcp-config) and only decompdecomp's tools allowed. It prints
the same events as Claude Code (`system` init, `assistant` content blocks, `result`), so they are read the same way.
Its models are the ones `codebuddy --help` lists after `--model` ("Currently supported: (...)"): the user's sign-in
(international or China edition) decides which, so they are read from there rather than kept here."""

from __future__ import annotations

import json
import re
from pathlib import Path

from . import Agent, read_json
from .claude import ClaudeCode

# Everything but decompdecomp's tools: a session works on the user's computer and starts in its own folder, not the
# project's (agents/claude.py says why the readers are off too).
DISALLOWED = "Bash,PowerShell,Edit,Write,NotebookEdit,WebFetch,WebSearch,Read,Grep,Glob,ComputerUse,REPL,ImageGen,VideoGen"
SUPPORTED = re.compile(r"Currently supported:\s*\(([^)]*)\)")
# codebuddy's own names for "whatever the account's default/strongest is": shown first, with what they mean
ALIASES = {"default-model": "the account's default", "deep-model": "the strongest", "primary-model": "strong",
           "balanced-model": "balanced", "fast-model": "fastest, cheapest"}


# Signed out, it answers this as an ordinary reply, not an error: the session would end with no tool call and start
# again forever. It becomes an error that pauses the helper with the sign-in instructions.
SIGNED_OUT = re.compile(r"authentication required|use /login", re.I)


# CodeBuddy defers MCP tools: the model calls them through DeferExecuteTool({"tool": "mcp__decomp__...", ...}), so a
# session allowed only mcp__decomp had every call denied ("requires approval") and never reached project_info.
# DeferExecuteTool is allowed; the built-ins it could reach stay in DISALLOWED.
DEFERRED = "DeferExecuteTool"
ALLOWED = ["mcp__decomp", DEFERRED, "ToolSearch"]


class WorkBuddy(ClaudeCode):
    id = "workbuddy"
    name = "WorkBuddy (CodeBuddy Code)"
    command = "codebuddy"
    vendor = "Tencent"
    install = "npm install -g @tencent-ai/codebuddy-code"
    windows_install = ""
    signin = "Open a terminal, run `codebuddy` and sign in with /login (or sign in to the WorkBuddy app)."
    docs = "https://www.codebuddy.ai/docs/cli/headless"
    family = ""  # it runs Hunyuan, GPT, Gemini, GLM, Kimi and DeepSeek models: the model's name says whose
    models_args = ("--help",)
    uses_accounts = False
    takes_effort = True  # `codebuddy --effort`
    efforts = ("low", "medium", "high", "xhigh", "max")
    focus_model = "deep-model"
    focus_effort = "max"
    places = ("/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy",
              "~/Applications/WorkBuddy.app/Contents/Resources/app.asar.unpacked/cli/bin/codebuddy")

    def models(self, path: str | None, run: bool = True) -> list[dict]:
        return Agent.models(self, path, run)

    def read_models(self, lines: list[str]) -> list[dict]:
        found = SUPPORTED.search(" ".join(lines))
        ids = [m.strip() for m in found.group(1).split(",") if m.strip()] if found else []
        return [{"id": i, "name": i, "note": ALIASES.get(i, "")}
                for i in sorted(ids, key=lambda i: (i not in ALIASES, ids.index(i)))]

    def config_model(self) -> str | None:
        return read_json(Path.home() / ".codebuddy" / "settings.json").get("model") or None

    def default_model(self, options: dict) -> str | None:
        return self.config_model()

    def session_environment(self, options: dict, env: dict) -> dict:
        return env

    def account_signin(self, config_dir: str) -> str:
        return ""

    def signin_for(self, options: dict) -> str:
        return self.signin

    def parse(self, event: dict, state: dict) -> list[tuple[str, str] | None]:
        """As Claude Code's, but a DeferExecuteTool call shows as the decompdecomp tool it runs, and a signed-out
        reply is an error."""
        if event.get("type") == "assistant" and isinstance(event.get("message"), dict):
            for c in event["message"].get("content", []):
                if isinstance(c, dict) and c.get("type") == "tool_use" and c.get("name") == DEFERRED:
                    args = c.get("input") if isinstance(c.get("input"), dict) else {}
                    inner = next((v for v in args.values() if isinstance(v, str) and v.startswith("mcp__")), "")
                    if inner:
                        params = next((v for v in args.values() if isinstance(v, dict)), {})
                        c.update(name=inner, input=params)
        return [("error", f"Not signed in to CodeBuddy. {self.signin}")
                if item and item[0] == "text" and SIGNED_OUT.search(item[1]) else item
                for item in super().parse(event, state)]

    def fatal(self, error: str) -> bool:
        return bool(SIGNED_OUT.search(error) or re.search(r"not signed in|invalid model|unknown model", error, re.I))

    def session_command(self, exe: str, workdir: Path, mcp_url: str, token: str, model: str) -> tuple[list[str], dict]:
        cfg = workdir / "mcp.json"
        cfg.write_text(json.dumps({"mcpServers": {"decomp": {"type": "http", "url": mcp_url,
                                                              "headers": {"Authorization": f"Bearer {token}"}}}}),
                       encoding="utf-8")
        cmd = [exe, "-p", "--output-format", "stream-json", "--verbose", "--mcp-config", str(cfg),
               "--strict-mcp-config", "--permission-mode", "dontAsk", "--allowedTools", *ALLOWED,
               "--disallowedTools", DISALLOWED]
        model, _, effort = (model or "").partition("#")
        return cmd + (["--model", model] if model else []) + (["--effort", effort] if effort else []), {}


WORKBUDDY = WorkBuddy()
