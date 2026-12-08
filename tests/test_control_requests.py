"""Quit and Restart must reach the app when the window's other requests are stuck: a window has only a few connections,
and a stalled read held one, so both buttons waited in the page for ever."""
import shutil
import subprocess
from pathlib import Path

import pytest

BASE = Path(__file__).parents[1] / "src" / "decompnet" / "app" / "static" / "js" / "base.js"

HARNESS = r"""
const assert = require("assert");
let free = 6, closed = 0;
const waiting = [];
const closeStream = () => { closed++; };
// a connection pool like the window's: reads are never answered, a POST is once it gets a connection
function fetch(path, opts) {
  return new Promise((resolve, reject) => {
    let held = false;
    const start = () => {
      held = true; free--;
      if (opts.method === "POST" && path !== "/api/silent") { free++; resolve({ ok: true, status: 200, json: async () => ({ ok: true }) }); }
    };
    opts.signal?.addEventListener("abort", () => {
      if (held) { free++; held = false; waiting.shift()?.(); }
      else waiting.splice(waiting.indexOf(start), 1);
      reject(Object.assign(new Error("aborted"), { name: "AbortError" }));
    });
    if (free) start(); else waiting.push(start);
  });
}
CODE
(async () => {
  for (let i = 0; i < 9; i++) api("/api/slow").catch(() => {});
  assert.strictEqual(free, 0);
  assert.deepStrictEqual(await controlRequest("/api/quit"), { ok: true });
  assert.strictEqual(closed, 1);
  await assert.rejects(controlRequest("/api/silent"), /didn't answer/);
})().catch((e) => { console.error(e); process.exit(1); });
"""


@pytest.mark.skipif(not shutil.which("node"), reason="needs node")
def test_quit_and_restart_get_past_stuck_reads(tmp_path):
    source = BASE.read_text(encoding="utf-8")
    start = source.index("function uiTimingEnabled")
    code = source[start:source.index("/* Errors in these scripts", start)]
    script = tmp_path / "control.js"
    script.write_text(HARNESS.replace("CODE", code.replace("CONTROL_MS = 15000", "CONTROL_MS = 50")), encoding="utf-8")
    done = subprocess.run([shutil.which("node"), str(script)], capture_output=True, text=True, timeout=30)
    assert done.returncode == 0, done.stderr
