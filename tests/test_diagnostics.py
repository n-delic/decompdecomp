"""The logs bundle users attach to a crash or hang report (app/diagnostics.py)."""

import json
import os
import zipfile
from pathlib import Path

from decompnet.app import diagnostics


def test_bundle_holds_the_logs_without_secrets_or_the_users_folder(tmp_path, monkeypatch):
    fake_home = tmp_path / "home"
    monkeypatch.setattr(Path, "home", staticmethod(lambda: fake_home))
    internal = fake_home / "Decomp" / ".decomp"
    (internal / "logs").mkdir(parents=True)
    (internal / "logs" / "decomp.log").write_text(f"opened {fake_home}/game.z64\napi_key=abcdefghijklmnop1234\nsk-abcdefghijklmnopqrstuv\n")
    (internal / "logs" / "decomp.log.1").write_text("older\n")
    (internal / "logs" / "faulthandler.log").write_text("Fatal Python error\n")
    (internal / "server.json").write_text(json.dumps({"port": 1, "secret": "hunter2hunter2hunter2", "pid": 5}))
    path = diagnostics.bundle(internal)
    with zipfile.ZipFile(path) as archive:
        names = set(archive.namelist())
        text = {n: archive.read(n).decode() for n in names}
    assert {"system.txt", "logs/decomp.log", "logs/decomp.log.1", "logs/faulthandler.log", "server.json"} <= names
    log = text["logs/decomp.log"]
    assert str(fake_home) not in log and "~/game.z64" in log
    assert "abcdefghijklmnop1234" not in log and "sk-abcdefghijklmnopqrstuv" not in log
    assert "hunter2" not in text["server.json"] and '"port": 1' in text["server.json"]
    assert "thread stacks" in text["system.txt"]


def test_tail_starts_on_a_whole_line_and_bundles_are_pruned(tmp_path):
    log = tmp_path / "x.log"
    log.write_text("".join(f"line {i}\n" for i in range(1000)))
    out = diagnostics.tail(log, 100)
    assert out.startswith("line ") and out.endswith("line 999\n") and len(out) <= 100
    internal = tmp_path / "i"
    internal.mkdir()
    for _ in range(diagnostics.KEEP_BUNDLES + 3):
        (internal / "diagnostics").mkdir(exist_ok=True)
        (internal / "diagnostics" / f"decomp-diagnostics-{_:02d}.zip").write_bytes(b"")
    diagnostics.bundle(internal)
    assert len(list((internal / "diagnostics").glob("*.zip"))) == diagnostics.KEEP_BUNDLES


def test_hang_dump_never_signals_an_app_that_did_not_install_the_handler(tmp_path):
    assert diagnostics.dump_running(os.getpid(), tmp_path, wait=0) is False
