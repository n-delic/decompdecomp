"""opencode, an agent CLI for any provider's models (DeepSeek, Qwen, Kimi, OpenCode Zen's free ones...). Each session
runs `opencode run --format json` in a folder whose opencode.json names the app's MCP server and nothing else; it
prints one JSON event a line, and says what failed on stderr (--print-logs)."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import tempfile
from contextlib import closing
from pathlib import Path

from . import FREE_ALLOWANCE, SAID_CHARS, Agent, args_brief, error_text, number, read_json, tool_name, usage_item

ZEN = "opencode/"  # OpenCode Zen's models: their names start with it, and opencode's default is one of them
# opencode signs in to each provider separately, so a model's prefix is the account its usage belongs to.
# Zen's console account and Go's API account have separate allowances, and some models have their own
# allowance on top: a refusal on one must never pause helpers on the other account or on another model.
ACCOUNTS = {"opencode": "OpenCode Zen (console)", "opencode-go": "OpenCode Go (API)"}
GROUPS = {"opencode": "OpenCode", "opencode-go": "OpenCode Go"}
STANDALONE_FROM = 2  # the major version that runs sessions in a shared service unless told --standalone
PLACEHOLDER = "Unexpected server error"  # its JSON error when the log line says what failed
MCP_SERVER = "decompdecomp"  # the app's MCP server, in the config and in the plugin that waits for it
MCP_WAIT_SECONDS = 10  # how long opencode 2's first prompt waits for that server to connect (#24)
MCP_SETTLE_MS = 300  # then for the registry's 100 ms debounce to publish its tools
PLUGIN_DIR = "decompdecomp-wait"  # the plugin's folder in a helper's own folder, next to its opencode.json
_PLUGIN_SOURCE = Path(__file__).with_name("opencode_wait.js")


def _wait_plugin() -> str:
    """opencode 2's plugin for #24, with the app's server name and timings filled in. It waits before the first prompt
    until the app's MCP tools are registered, because opencode connects MCP in the background and its first request
    otherwise carries no tools (upstream #51812, fix #54942). Remove it once opencode waits itself."""
    source = _PLUGIN_SOURCE.read_text(encoding="utf-8")
    return (source.replace("__DECOMP_MCP_SERVER__", json.dumps(MCP_SERVER))
                  .replace("__DECOMP_MCP_DEADLINE_MS__", str(MCP_WAIT_SECONDS * 1000))
                  .replace("__DECOMP_MCP_SETTLE_MS__", str(MCP_SETTLE_MS)))


class Opencode(Agent):
    id = "opencode"
    name = "opencode"
    command = "opencode"
    vendor = "any provider (DeepSeek, Qwen, Kimi, ...)"
    install = "curl -fsSL https://opencode.ai/install | bash"
    windows_install = "npm install -g opencode-ai"
    signin = "Run `opencode auth login` once to add a provider (DeepSeek, OpenRouter, ...)."
    docs = "https://opencode.ai"
    models_args = ("models",)
    takes_effort = True  # stored as provider/model#high; the CLI syntax depends on its major version

    @staticmethod
    def _account(model: str) -> tuple[str, str]:
        """(provider, account label) of a model, from the provider prefix `opencode models` prints."""
        provider = model.split("/", 1)[0] if "/" in model else ""
        return provider, ACCOUNTS.get(provider, provider)

    def read_models(self, lines: list[str]) -> list[dict]:
        """`opencode models`: "<provider>/<model>" per model; the provider names the signed-in account."""
        rows = [r for r in lines if not self.validate_model(r) and r]
        out = []
        for r in rows:
            provider, account = self._account(r)
            group = GROUPS.get(provider, provider)
            out.append({"id": r, "name": r.split("/", 1)[1], "note": account or group,
                        "group": group, "account": account or group})
        return out

    def limit_scope(self, model: str) -> tuple[str, ...]:
        # A separate account (provider) and a separate allowance (model). Keep both in the cooldown key.
        provider, _ = self._account(model)
        return (provider, model) if provider else (model,)

    def account_label(self, model: str) -> str:
        _, label = self._account(model)
        return label

    def limit_wait_why(self) -> str:
        return "This provider account's usage limit is reached for this model"

    def limit_alternative(self, model: str, reason: str, known: list[dict]) -> dict | None:
        """A free OpenCode Zen model (opencode/...) out of its allowance: the same model on OpenCode Go
        (opencode-go/...), when the user's Go sign-in lists it. Its effort comes along."""
        base, separator, effort = model.partition("#")
        provider, _, name = base.partition("/")
        limited = re.search(r"provider\.free-limit|free usage limit|" + re.escape(FREE_ALLOWANCE) + r"|usage limit",
                            reason or "", re.I)
        if provider != "opencode" or not name or not limited:
            return None
        # (Go lists a free model under its own name, or without the free variant's "-free": deepseek-v4.1-flash-free
        # is deepseek-v4.1-flash there)
        names = [name] + ([name.removesuffix("-free")] if name.endswith("-free") else [])
        ids = {row.get("id") for row in known}
        other = next((f"opencode-go/{n}" for n in names if f"opencode-go/{n}" in ids), None)
        if other is None:
            return None
        return {"model": other + (separator + effort if separator else ""), "label": GROUPS["opencode-go"]}

    def resolve_known_model(self, model: str, known: list[dict]) -> str:
        model = model.strip()
        base, separator, effort = model.partition('#')
        if base and '/' not in base:
            matches = sorted({r['id'] for r in known if r.get('id','').split('/',1)[-1] == base})
            if len(matches) == 1:
                return matches[0]+(separator+effort if separator else '')
            choices = ' Choose one of: '+', '.join(matches[:8])+'.' if matches else ' Refresh models and select its full ID, for example provider/model.'
            raise ValueError('The opencode model needs a provider/model ID; this short name is ambiguous or was not discovered.'+choices)
        return model

    def validate_model(self, model: str) -> str | None:
        if not model:
            return None
        base, separator, effort = model.partition('#')
        if any(segment in {'.','..'} for segment in base.split('/')) or not re.fullmatch(r'[\w.-]+/[\w.:@+%~-]+(?:/[\w.:@+%~-]+)*',base) or (separator and not re.fullmatch(r'[\w.-]+',effort)):
            return 'The opencode model needs a provider/model ID with nonempty segments. Refresh models or enter the full ID.'
        return None

    def fatal(self, error: str) -> bool:
        # A provider privacy-policy refusal needs an account/model decision.
        # Repeating the same paid request cannot change that policy. An exhausted
        # free allowance needs a different model, not a wait on the account.
        # OpenCode 2 reports model/allowance failures with these typed errors, sometimes
        # exiting successfully before the first tool handshake.
        return bool(re.search(r'ProviderModelNotFoundError|\bModelUnavailableError\b|\bprovider\.no-route:'
                              r'|(?:^|\n)provider\.free-limit:'
                              r'|\bModel not found\b|opencode model needs a provider/model ID'
                              r'|This Go model trains on request data|Allow paid endpoints that train on request data'
                              r'|\bModel [^\n]{1,120} has been deprecated\b|' + re.escape(FREE_ALLOWANCE),error,re.I))

    def fatal_hint(self, error: str, model: str, command: list[str], env: dict) -> str:
        database = env.get('OPENCODE_DB')
        provider, _ = self._account(model)
        if (not database or '--standalone' not in command or not provider or provider == 'opencode'
                or not re.search(r'\bModelUnavailableError\b|\bprovider\.no-route:', error, re.I)):
            return ""
        folder = str(Path(database).parent)
        if os.name == 'nt':
            def quote(text):
                return "'" + text.replace("'", "''") + "'"

            enter = f"Set-Location -LiteralPath {quote(folder)}; $env:OPENCODE_DB = {quote(database)}"
            cli = f"& {quote(command[0])}"
        else:
            from shlex import quote

            enter = f"cd {quote(folder)} && export OPENCODE_DB={quote(database)}"
            cli = quote(command[0])
        return (f"This helper has its own OpenCode database. In a terminal, run `{enter}` and "
                f"`{cli} auth list --standalone` to check the available sign-ins. If the provider is missing, "
                f"run `{cli} auth login --standalone` and select {provider}. "
                f"Check the available models with `{cli} models --standalone` in the same terminal.")

    def config_model(self) -> str | None:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config")
        return read_json(base / "opencode" / "opencode.json").get("model") or None

    def standalone(self, exe: str) -> bool:
        """opencode 2 runs every `opencode run` in one background service, which connects the user's own MCP servers
        once, without a helper's session token: both GTA San Andreas helpers worked as the user's one chat agent, on
        one claim, whatever their folders said. --standalone gives each helper a server of its own, started from its
        own process (before 2.0 there's no such service, and the flag would stop it)."""
        text = self.version(exe, run=False) or self.version(exe)
        m = re.search(r"(\d+)\.\d+", text or "")
        return bool(m) and int(m.group(1)) >= STANDALONE_FROM

    def session_command(self, exe: str, workdir: Path, mcp_url: str, token: str, model: str) -> tuple[list[str], dict]:
        # "deny" takes the tools out of the request, and OpenCode Zen's free models then refuse it ("can only be
        # used from within OpenCode"). "ask" keeps the usual tools, and `opencode run` rejects every ask itself.
        standalone = self.standalone(exe)
        zen = (model or self.config_model() or ZEN).startswith(ZEN)
        never = "ask" if zen else "deny"
        headers = {"Authorization": f"Bearer {token}"}
        if standalone:
            # opencode 2: Mario Kart 64's helpers read the user's home and fetched a public decomp's code. Its own
            # format, since the old one loses `codemode`: off, the app's tools are the model's own, and `execute` (a
            # JavaScript runner whose fetch() reaches the internet, and which only "deny" removes) can go, with
            # subagents; nothing outside the helper's own folder either
            deny = {"execute", "subagent", "external_directory"}
            # #24: opencode 2 connects MCP servers asynchronously, so a helper's first model request could carry no
            # decompdecomp tools and the model guessed their names for ~18 s. This plugin waits for the server once,
            # before the first prompt; remove it once opencode waits itself (upstream #51812, fix #54942).
            (workdir / PLUGIN_DIR).mkdir(parents=True, exist_ok=True)
            (workdir / PLUGIN_DIR / "index.js").write_text(_wait_plugin(), encoding="utf-8")
            config = {"mcp": {"servers": {MCP_SERVER: {"type": "remote", "url": mcp_url, "headers": headers,
                                                       "codemode": False}}},
                      "plugins": [f"./{PLUGIN_DIR}"],
                      "permissions": [{"action": a, "resource": "*", "effect": "deny" if a in deny else never}
                                      for a in ("edit", "shell", "webfetch", "websearch", *sorted(deny))]}
        else:
            config = {"mcp": {MCP_SERVER: {"type": "remote", "url": mcp_url, "enabled": True, "headers": headers}},
                      "permission": {"edit": never, "bash": never, "webfetch": never}}
            if zen:  # a rejected ask ends the whole run unless this says otherwise: a free model reaching for `rg`
                # or `ls` on its third step ended every session of a PC game's helpers, 20 seconds in
                config["experimental"] = {"continue_loop_on_deny": True}
        config_file = workdir / "opencode.json"
        config_file.write_text(json.dumps({"$schema": "https://opencode.ai/config.json", **config}), encoding="utf-8")
        # --print-logs: opencode's JSON error only says "Unexpected server error"; the log line says what failed.
        # (No --dir: it runs in workdir, and OpenCode before 1.4 stops at the flag. No --log-level either: before
        # 2.0 it took only ERROR, from 2.0 only error, and either stops the other at once.)
        cmd = [exe, "run", *(["--standalone"] if standalone else []), "--format", "json", "--print-logs"]
        # Concurrent helpers otherwise write OpenCode's one user database: a busy writer can end a prompt with
        # "database is locked" before it calls an app tool. Reuse one database per helper across its sessions.
        # Override only the database, not HOME/XDG_DATA_HOME: provider sign-in and MCP auth stay in their usual place.
        model_args = ["-m", model] if model else []
        if model and '#' in model and not standalone:
            # OpenCode 1 interprets #high as part of the literal model ID. Keep
            # the saved selection, but pass effort through its separate flag.
            base, _, variant = model.partition('#')
            model_args = ["-m", base, "--variant", variant]
        database = (workdir / "opencode.db").resolve()
        if standalone:
            self.seed_database(database)
        else:
            _seed_legacy_database(self.user_database(), database)
        # #282: on Windows the npm package the app's install button runs is opencode 1.x, which didn't find the
        # helper's own opencode.json in the folder it started in, so the helper ran with no decompdecomp server;
        # pointing OPENCODE_CONFIG at the file fixed it. Naming it on every platform also keeps a user's own
        # OPENCODE_CONFIG from loading instead and shadowing the helper's server entry and token. opencode 2.x then
        # loads the file both explicitly and by discovery: its merge leaves one server and one plugin (2.1.4).
        return cmd + model_args, {"OPENCODE_DB": str(database), "OPENCODE_CONFIG": str(config_file.resolve())}

    @staticmethod
    def user_database() -> Path:
        if os.environ.get("OPENCODE_DB"):
            return Path(os.environ["OPENCODE_DB"])
        return Path(os.environ.get("XDG_DATA_HOME") or Path.home() / ".local" / "share") / "opencode" / "opencode.db"

    def seed_database(self, target: Path) -> None:
        """opencode 2 keeps provider sign-ins and API keys (OpenCode Go, NVIDIA, ...) in its database, not in
        auth.json as 1.x did, so a helper's own empty database knew no provider and every model failed at once with
        `provider.no-route: Model unavailable`. The first session of a helper starts from a copy of the user's."""
        source = self.user_database()
        if target.exists() or not source.is_file():
            return
        # A fresh name each time, and connections closed before the rename: `with sqlite3.connect()` only commits,
        # so on Windows the still-open copy could be neither renamed nor deleted, and every restart of the helper
        # failed on the fixed name's leftover with WinError 32.
        partial = None
        try:
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix=".opencode-seed-", delete=False) as temp:
                partial = Path(temp.name)
            with closing(sqlite3.connect(f"file:{source}?mode=ro", uri=True, timeout=30)) as src, \
                    closing(sqlite3.connect(partial, timeout=30)) as dst:
                src.backup(dst)
            partial.replace(target)
        except (sqlite3.Error, OSError):
            pass  # the session then starts empty, as before
        finally:
            if partial is not None:
                try:
                    partial.unlink(missing_ok=True)
                except OSError:
                    pass  # still held by another process: a leftover file, never a failed start

    def parse(self, event: dict, state: dict) -> list[tuple[str, str] | None]:
        t = event.get("type")
        out: list[tuple[str, str] | None] = []
        if t == "error":  # {"error": {"name", "data": {"message"}}}
            text = error_text(event.get("error") or event.get("message"))
            if not text.startswith(PLACEHOLDER):  # its log line on stderr says what failed
                out.append(("error", text[:SAID_CHARS]))
        elif t == "tool_use":
            part = event.get("part") if isinstance(event.get("part"), dict) else event
            name = part.get("tool_name") or part.get("tool") or part.get("name") or ""
            args = part.get("parameters") or (part.get("state") or {}).get("input") or part.get("input")
            out.append(("tool", f"{tool_name(name)}({args_brief(args)})"))
        elif t == "text" and isinstance(event.get("part"), dict):
            text = event["part"].get("text", "").strip()
            if text:
                out.append(("text", text))
        elif t in ("step_finish", "step-finish") and isinstance(event.get("part"), dict):  # one step of the model
            part = event["part"]
            # Keep categories only, never arbitrary provider text or request bodies.
            reason = part.get('reason')
            state['finish_reason'] = reason if reason in ('stop', 'length', 'tool-calls', 'content-filter', 'error', 'other', 'unknown') else 'not reported'
            tokens = part.get("tokens") if isinstance(part.get("tokens"), dict) else {}
            cache = tokens.get("cache") if isinstance(tokens.get("cache"), dict) else {}
            out.append(usage_item(usd=part.get("cost"), input=number(tokens, "input"),
                                  output=number(tokens, "output") + number(tokens, "reasoning"),
                                  cache_read=number(cache, "read"), cache_write=number(cache, "write"), turns=1))
        return out

    def exit_reason(self, state: dict) -> str:
        # The shared runner permits one fresh recovery for a truncated response.
        reason = state.get('finish_reason', 'not reported')
        return 'output_limit' if reason == 'length' else reason

    def stderr_failure(self, line: str, model: str = "") -> str:
        # --print-logs can report a rejected stream while `run` leaves stdout
        # open forever. Only its structured error record is authoritative here;
        # prompts, informational logs and transient retry errors are not failures.
        # Title/small-model failures may coexist with a healthy main request.
        # Route only the primary stream for this worker's explicitly selected model.
        if self._primary_error(line, model) and re.search(
                r'\bFree usage limit reached\b', self.clean_stderr(line), re.I):
            # The account is not limited: only this free model is. Do not say "usage limit" here, or
            # the shared runner reads it as the account's subscription limit and pauses every helper.
            return (f"{FREE_ALLOWANCE} for the selected model; choose an OpenCode Go model or wait for "
                    "the free allowance to reset.")
        return ""

    def stderr_retry(self, line: str, model: str = "") -> str:
        # Go can leave stdout open across repeated overload failures. Do not
        # classify arbitrary HTTP errors, title requests or other model routes.
        if self._primary_error(line, model) and re.search(
                r'\bThe inference service is overloaded\. Please try again later\.', self.clean_stderr(line), re.I):
            return "No capacity available for model at the provider; repeated inference service overload."
        return ""

    def stderr_connection(self, line: str) -> str:
        # OpenCode 1 can continue model turns after its MCP startup fails. Its
        # warning is otherwise discarded by clean_stderr, leaving only later
        # denied shell attempts in the app's final handshake diagnostic.
        metadata = re.split(r' error(?:\.error)?=', line, maxsplit=1)[0]
        fields = dict(re.findall(r'(?:^|\s)(\w+)=("[^"\n]*"|[^\s]+)', metadata))
        if (fields.get('level', '').upper() == 'WARN'
                and fields.get('message') == '"server unavailable"'
                and fields.get('key', '').strip('"') == MCP_SERVER
                and fields.get('type', '').strip('"') == 'remote'
                and fields.get('status', '').strip('"') == 'failed'):
            return 'OpenCode reported that the decompdecomp MCP server was unavailable during CLI startup.'
        return ''

    @staticmethod
    def _primary_error(line: str, model: str) -> bool:
        selected = model.split('#', 1)[0]
        if '/' not in selected:return False
        provider, selected_model = selected.split('/', 1)
        metadata = re.split(r' error(?:\.error)?=', line, maxsplit=1)[0]
        def field(name):
            match = re.search(r'(?:^|\s)'+name+r'=(?:"([^"\n]*)"|([^\s]+))', metadata)
            return (match[1] if match[1] is not None else match[2]) if match else None
        return (field('small') == 'false' and field('providerID') == provider
                and field('modelID') == selected_model and bool(re.search(r'\blevel=error\b', metadata, re.I)))

    def clean_stderr(self, line: str) -> str:
        """--print-logs: keep the error itself, drop the stack noise."""
        line = line.strip()
        if "level=" not in line:
            return line
        m = re.search(r'\berror="((?:[^"\\]|\\.)*)"', line)
        return m.group(1).replace('\\"', '"') if m and re.search(r"level=error\b", line, re.I) else ""


_LEGACY_AUTH_TABLES = ('account', 'control_account', 'credential', 'account_state')
_LEGACY_MIGRATION_TABLES = ('migration', 'data_migration', '__drizzle_migrations')


def _seed_legacy_database(source: Path, target: Path) -> None:
    """OpenCode 1.19 can also store its provider login in SQLite. Keep helper history separate."""
    if source.resolve() == target or not source.is_file():
        return
    partial = None
    try:
        with closing(sqlite3.connect(source.resolve().as_uri() + '?mode=ro', uri=True, timeout=1)) as src:
            src.execute('BEGIN')  # schema, account state and tokens must come from the same snapshot
            schema = src.execute("SELECT type,name,sql FROM sqlite_master WHERE type IN ('table','index') "
                                 "AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL ORDER BY type DESC").fetchall()
            tables = {name for kind, name, _ in schema if kind == 'table'}
            if not {'session', 'account', 'account_state'} <= tables or 'session_v2' in tables:
                return
            if target.exists():
                with closing(sqlite3.connect(target, timeout=1)) as dst, dst:
                    _copy_legacy_accounts(src, dst, tables, fresh=False)
                return
            with tempfile.NamedTemporaryFile(dir=target.parent, prefix='.opencode-seed-', delete=False) as temp:
                partial = Path(temp.name)
            with closing(sqlite3.connect(partial)) as dst, dst:
                dst.execute('BEGIN')
                for _, _, sql in schema:
                    dst.execute(sql)
                _copy_legacy_accounts(src, dst, tables, fresh=True)
            partial.replace(target)
    except (sqlite3.Error, OSError):
        # A legacy schema mismatch must leave the helper's existing database intact.
        pass
    finally:
        if partial is not None:
            partial.unlink(missing_ok=True)


def _copy_legacy_accounts(src, dst, tables, *, fresh):
    names = _LEGACY_AUTH_TABLES + (_LEGACY_MIGRATION_TABLES if fresh else ())
    schema = {table: src.execute(f'PRAGMA table_info({table})').fetchall() for table in names if table in tables}
    if not fresh and any(columns != dst.execute(f'PRAGMA table_info({table})').fetchall()
                         for table, columns in schema.items()):
        return
    for table, columns in schema.items():
        rows = src.execute(f'SELECT * FROM {table}').fetchall()
        if not rows:
            continue
        placeholders = ','.join('?' for _ in columns)
        if fresh or table == 'account_state':
            dst.executemany(f'INSERT OR REPLACE INTO {table} VALUES ({placeholders})', rows)
        elif 'time_updated' in {column[1] for column in columns}:
            # An isolated helper may have refreshed its own token. Only import a newer user value.
            fields = [column[1].replace('"', '""') for column in columns if not column[5]]
            update = ','.join(f'"{name}"=excluded."{name}"' for name in fields)
            dst.executemany(f'INSERT INTO {table} VALUES ({placeholders}) ON CONFLICT DO UPDATE SET {update} '
                            f'WHERE excluded.time_updated > {table}.time_updated', rows)


OPENCODE = Opencode()
