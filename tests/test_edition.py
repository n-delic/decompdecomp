"""A development copy is a separate app from the installed one (app/edition.py), and the old agent bridge is removed
from the user's agents (app/cleanup.py), touching nothing else in their settings."""

import json
import shutil

import pytest

from decompnet.app import cleanup, edition, launcher


def test_a_development_copy_lives_apart_from_the_installed_app(monkeypatch, tmp_path):
    monkeypatch.delenv("DECOMP_HOME", raising=False)
    monkeypatch.setattr(edition.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(edition, "DEV", True)
    assert edition.home_dir() == tmp_path / "Decomp-RetroReversing-dev"
    monkeypatch.setattr(edition, "DEV", False)
    assert edition.home_dir() == tmp_path / "Decomp-RetroReversing"
    monkeypatch.setenv("DECOMP_HOME", str(tmp_path / "elsewhere"))
    assert edition.home_dir() == tmp_path / "elsewhere"
    assert edition.DEV_PORT != edition.RELEASE_PORT and edition.DEV_HIGHLIGHT != edition.RELEASE_HIGHLIGHT


def test_a_development_copys_icon_is_another_colour(monkeypatch):
    monkeypatch.setattr(edition, "HIGHLIGHT", edition.DEV_HIGHLIGHT)
    svg = edition.icon_svg()
    assert "#f6d43a" in svg and "#0098d7" not in svg


def test_the_apps_menu_shows_one_decompdecomp(monkeypatch, tmp_path):
    """The entry is named like the packages' and the old decomp-wtf entry goes: the owner's menu showed two."""
    monkeypatch.setattr(launcher.Path, "home", lambda: tmp_path)
    monkeypatch.setattr(launcher.sys, "platform", "linux")
    monkeypatch.setattr(edition, "DEV", False)
    apps = tmp_path / ".local" / "share" / "applications"
    apps.mkdir(parents=True)
    (apps / "decomp-wtf.desktop").write_text("[Desktop Entry]\n")
    launcher.install_launcher()
    assert sorted(p.name for p in apps.iterdir()) == ["decompdecomp.desktop"]
    assert f"StartupWMClass={edition.WINDOW_CLASS}" in (apps / "decompdecomp.desktop").read_text()
    monkeypatch.setattr(edition, "DEV", True)
    assert "no launcher" in launcher.install_launcher()


def test_only_the_old_bridge_counts_as_ours():
    assert cleanup.ours({"command": "/home/me/.local/bin/decomp", "args": ["mcp"], "env": {}})
    assert cleanup.ours({"type": "local", "command": ["/opt/decompdecomp/bin/decomp", "mcp"]})  # opencode's form
    assert cleanup.ours({"command": "/usr/bin/python3", "args": ["-m", "decompnet.app.cli", "mcp"]})
    assert cleanup.ours({"type": "remote", "url": "http://127.0.0.1:6464/mcp", "headers": {}})
    assert not cleanup.ours({"command": "npx", "args": ["-y", "@modelcontextprotocol/server-github"]})
    assert not cleanup.ours({"command": "/home/me/.local/bin/decomp", "args": ["setup"]})
    assert not cleanup.ours({"url": "https://mcp.example.com/mcp"})


def test_removing_the_old_bridge_leaves_everything_else(monkeypatch, tmp_path):
    monkeypatch.setattr(cleanup.shutil, "which", lambda exe: None)  # no claude/codex here: their files stay unread
    agy = tmp_path / ".gemini" / "config" / "mcp_config.json"
    agy.parent.mkdir(parents=True)
    agy.write_text(json.dumps({"mcpServers": {
        "decomp": {"command": str(tmp_path / ".local/bin/decomp"), "args": ["mcp"], "disabled": False},
        "github": {"command": "npx", "args": ["server-github"]}}}))
    opencode = tmp_path / ".config" / "opencode" / "opencode.json"
    opencode.parent.mkdir(parents=True)
    opencode.write_text(json.dumps({"$schema": "x", "model": "m", "mcp": {
        "decomp": {"type": "remote", "url": "http://127.0.0.1:6464/mcp"}}}))
    zed = tmp_path / ".config" / "zed" / "settings.json"
    zed.parent.mkdir(parents=True)
    zed.write_text('// comments: not plain JSON\n{"context_servers": {}}')
    said = cleanup.remove_registrations(tmp_path)
    assert len(said) == 2 and all("removed the old decompdecomp bridge" in line for line in said)
    assert json.loads(agy.read_text()) == {"mcpServers": {"github": {"command": "npx", "args": ["server-github"]}}}
    assert json.loads(opencode.read_text()) == {"$schema": "x", "model": "m", "mcp": {}}
    assert zed.read_text().startswith("// comments")  # left as it was
    assert cleanup.remove_registrations(tmp_path) == []  # a second run finds nothing


def test_a_development_copy_leaves_the_users_agents_alone(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(cleanup, "remove_registrations", lambda home: ran.append(home) or [])
    monkeypatch.setattr(edition, "DEV", True)
    cleanup.old_registrations(tmp_path)
    assert ran == [] and not (tmp_path / cleanup.DONE_MARKER).exists()


def test_agents_that_arent_installed_lose_the_old_bridge_from_their_files(monkeypatch, tmp_path):
    """Started from the apps menu, the app's PATH lacked ~/.local/bin: Claude Code and Codex counted as not installed
    and kept their old entries, which then failed in every session ("invalid choice: 'mcp'")."""
    monkeypatch.setattr(cleanup.shutil, "which", lambda exe: None)
    bridge = {"command": str(tmp_path / ".local/bin/decomp"), "args": ["mcp"]}
    (tmp_path / ".claude.json").write_text(json.dumps({"mcpServers": {"decomp": bridge, "other": {"command": "x"}},
                                                       "projects": {}}))
    (tmp_path / ".codex").mkdir()
    (tmp_path / ".codex" / "config.toml").write_text(
        'model = "gpt"\n\n[mcp_servers.decomp]\ncommand = "/home/me/.local/bin/decomp"\nargs = ["mcp"]\n\n'
        '[mcp_servers.decomp.env]\nDECOMP_AGENT_NAME = "codex"\n\n[mcp_servers.github]\ncommand = "gh"\n')
    said = cleanup.remove_registrations(tmp_path)
    assert [line.split(":")[0] for line in said] == ["Claude Code", "Codex"]
    assert json.loads((tmp_path / ".claude.json").read_text())["mcpServers"] == {"other": {"command": "x"}}
    codex = (tmp_path / ".codex" / "config.toml").read_text()
    assert "decomp" not in codex and 'model = "gpt"' in codex and "[mcp_servers.github]" in codex


def test_an_app_given_its_own_home_leaves_the_users_agents_alone(monkeypatch, tmp_path):
    ran = []
    monkeypatch.setattr(cleanup, "remove_registrations", lambda home: ran.append(home) or ["Codex: removed"])
    monkeypatch.setattr(edition, "DEV", False)
    monkeypatch.setenv("DECOMP_HOME", str(tmp_path))
    cleanup.old_registrations(tmp_path)
    assert ran == []


@pytest.mark.skipif(not shutil.which("sed"), reason="needs sed to check the Linux package's menu entry")
def test_the_packages_menu_entry_runs_the_packages_own_decomp():
    """With the install command's copy also there (~/.local/bin, first on PATH), the .deb's menu entry started that
    older copy instead of the package: the owner's 1.0.3 .deb "installed but can't launch"."""
    import re
    import subprocess
    from pathlib import Path

    packaging = Path(__file__).parents[1] / "packaging" / "linux"
    command = re.search(r"^sed '([^']+)' \"\$HERE/decompdecomp.desktop\" > \"\$DEB/usr/share/applications/",
                        (packaging / "build.sh").read_text(), re.M)
    assert command, "build.sh no longer writes the package's menu entry with sed"
    entry = subprocess.run(["sed", command.group(1), str(packaging / "decompdecomp.desktop")],
                           capture_output=True, text=True, check=True).stdout
    assert "Exec=/usr/bin/decomp\n" in entry


@pytest.mark.parametrize('dev', [False, True])
def test_default_home_never_selects_or_migrates_upstream_data(monkeypatch, tmp_path, dev):
    monkeypatch.delenv('DECOMP_HOME', raising=False)
    monkeypatch.setattr(edition.Path, 'home', lambda: tmp_path)
    monkeypatch.setattr(edition, 'DEV', dev)
    for name in ('Decomp', 'Decomp-dev'):
        internal = tmp_path / name / '.decomp'
        internal.mkdir(parents=True)
        (internal / 'decomp.db').write_bytes(b'upstream database must remain untouched')
        (internal / 'server.json').write_text('upstream instance')
    selected = edition.home_dir()
    assert selected.name == ('Decomp-RetroReversing-dev' if dev else 'Decomp-RetroReversing')
    assert not selected.exists()
    for name in ('Decomp', 'Decomp-dev'):
        assert (tmp_path / name / '.decomp/decomp.db').read_bytes() == b'upstream database must remain untouched'
        assert (tmp_path / name / '.decomp/server.json').read_text() == 'upstream instance'
    monkeypatch.setenv('HOME', str(tmp_path))
    monkeypatch.setenv('USERPROFILE', str(tmp_path))
    monkeypatch.setenv('DECOMP_HOME', '~/my-existing-fork')
    assert edition.home_dir() == tmp_path / 'my-existing-fork'


def test_the_tray_icon_is_the_logo_with_the_editions_strip(monkeypatch):
    """The Linux tray draws static/tray-icon.png itself (no image library), with the edition's colour along the bottom."""
    from decompnet.app import tray
    for colour in (edition.RELEASE_HIGHLIGHT, edition.DEV_HIGHLIGHT):
        monkeypatch.setattr(edition, "HIGHLIGHT", colour)
        pixels = tray.icon(32)
        assert len(pixels) == 32 * 32 * 4
        bottom = pixels[(31 * 32 + 16) * 4:(31 * 32 + 17) * 4]
        assert bottom == bytes((0xFF, *colour))
        middle = pixels[(14 * 32 + 16) * 4:(14 * 32 + 17) * 4]
        assert middle[0] == 0xFF and bytes(middle[1:]) != bytes(colour)
