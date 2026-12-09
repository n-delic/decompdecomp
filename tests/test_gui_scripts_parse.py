"""Every page script must parse: one syntax error in one file blanks the whole app (#6091 did)."""
import shutil
import subprocess
from pathlib import Path

import pytest

JS = Path(__file__).resolve().parents[1] / "src" / "decompnet" / "app" / "static" / "js"
JSC = Path("/System/Library/Frameworks/JavaScriptCore.framework/Versions/A/Helpers/jsc")


def _check(path: Path) -> str:
    node = shutil.which("node")
    if node:
        wrapper = f"new Function(require('fs').readFileSync({str(path)!r},'utf8'))"
        run = subprocess.run([node, "-e", wrapper], capture_output=True, text=True, timeout=30)
    else:
        script = f"try{{new Function(read({str(path)!r}))}}catch(e){{print('ERR '+e)}}"
        run = subprocess.run([str(JSC), "-e", script], capture_output=True, text=True, timeout=30)
        return run.stdout if "ERR" in run.stdout else ""
    return run.stderr if run.returncode else ""


@pytest.mark.skipif(not shutil.which("node") and not JSC.exists(), reason="needs node or JavaScriptCore")
def test_every_page_script_parses():
    bad = {p.name: err.strip()[:300] for p in sorted(JS.glob("*.js")) if (err := _check(p))}
    assert not bad, bad
