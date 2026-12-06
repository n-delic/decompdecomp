"""A Game Boy Advance export reports its progress to ByteMatch: units for objdiff, the fields a sync reads, and an
older export brought up to date."""
import json
import subprocess
import sys

from decompnet.app import build_tools, bytematch
from decompnet.consoles.gba import export as gba_export

from .test_gba import _game_function, gba_project  # noqa: F401


def _matched_export(net, slug, out):
    agent, _ = net.local_agent("bytematch")
    for function in ("abs_s32", "checksum_save"):
        name, source = _game_function(net, slug, function)
        net.attempt(agent, name, source, slug)
    return gba_export.export_gba(net, slug, out, log=lambda *_: None)


def test_export_carries_what_a_sync_and_objdiff_read(gba_project, tmp_path):  # noqa: F811
    net, slug = gba_project
    out = tmp_path / "repo"
    _matched_export(net, slug, out)
    manifest = json.loads((out / "build.json").read_text())
    assert all({"name", "seg", "vram", "rom"} <= fn.keys() for fn in manifest["functions"])
    units = {u["name"]: u for u in json.loads((out / "objdiff.json").read_text())["units"]}
    assert len(units) == len(manifest["functions"])
    done = [fn for fn in manifest["functions"] if fn.get("c")]
    assert done and all(units[f"game/{fn['name']}"]["metadata"]["complete"] for fn in done)
    assert bytematch.artifact_name(out, manifest, slug) == f"{(out / 'baserom.gba').read_bytes()[0xAC:0xB0].decode()}_report"
    # the standalone build makes objdiff's target objects
    run = subprocess.run([sys.executable, "build.py", "targets"], cwd=out, capture_output=True, text=True)
    assert run.returncode == 0, run.stdout + run.stderr
    assert all((out / "build/asm/fn" / f"{fn['name']}.o").is_file() for fn in manifest["functions"][:3])


def test_an_older_export_is_migrated(gba_project, tmp_path):  # noqa: F811
    net, slug = gba_project
    out = tmp_path / "repo"
    _matched_export(net, slug, out)
    manifest = json.loads((out / "build.json").read_text())
    for fn in manifest["functions"]:
        for key in ("seg", "vram", "rom"):
            fn.pop(key, None)
    (out / "build.json").write_text(json.dumps(manifest))
    (out / "objdiff.json").unlink()
    manifest = json.loads((out / "build.json").read_text())
    assert gba_export.migrate_export(out, manifest) == {"build.json", "objdiff.json"}
    again = json.loads((out / "build.json").read_text())
    assert all({"seg", "vram", "rom"} <= fn.keys() for fn in again["functions"])
    assert gba_export.migrate_export(out, again) == set()
    assert build_tools.hashes(out) == {"build.py": build_tools._digest(build_tools._template("build.py", "gba"))}
