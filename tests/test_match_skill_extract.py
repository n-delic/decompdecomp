"""The documented commands that extract the match-function scripts from origin/main.

They unpacked into one shared /tmp/dd-skill, which an agent had turned into a link to the primary checkout's scripts:
tar refused to write through it (and could have written into that checkout), and agents ran whatever it held.
"""
import shutil
import subprocess
from pathlib import Path

import pytest

SKILL = Path(__file__).resolve().parent.parent / ".claude/skills/match-function"
SCRIPTS = ".claude/skills/match-function/scripts"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t"]

pytestmark = pytest.mark.skipif(not all(shutil.which(t) for t in ("git", "bash", "tar", "mktemp")), reason="needs tools")


@pytest.mark.parametrize("doc,placeholder", [("SKILL.md", "<primary checkout>"), ("HAIKU.md", "REPO")])
def test_the_extract_command_never_writes_through_a_link_into_a_checkout(tmp_path, doc, placeholder):
    origin = tmp_path / "origin"
    (origin / SCRIPTS).mkdir(parents=True)
    (origin / SCRIPTS / "haiku.py").write_text("new\n")
    subprocess.run([*GIT, "init", "-q", "-b", "main", str(origin)], check=True)
    subprocess.run([*GIT, "-C", str(origin), "add", "."], check=True)
    subprocess.run([*GIT, "-C", str(origin), "commit", "-qm", "init"], check=True)
    checkout = tmp_path / "checkout"
    subprocess.run([*GIT, "clone", "-q", str(origin), str(checkout)], check=True)
    (checkout / SCRIPTS / "haiku.py").write_text("old\n")

    scratch = tmp_path / "tmp"
    link = scratch / "dd-skill" / SCRIPTS
    link.parent.mkdir(parents=True)
    link.symlink_to(checkout / SCRIPTS)

    lines = [line.strip() for line in (SKILL / doc).read_text().splitlines() if "| tar -x" in line]
    assert len(lines) == 1, lines
    command = lines[0].replace(placeholder, str(checkout)).replace("/tmp/", f"{scratch}/")
    for _ in range(2):  # a second session on the same machine gets its own folder
        ran = subprocess.run(["bash", "-c", command], capture_output=True, text=True)
        assert ran.returncode == 0, ran.stderr
    fresh = [p for p in scratch.iterdir() if p.name != "dd-skill"]
    assert len(fresh) == 2
    assert all((p / SCRIPTS / "haiku.py").read_text() == "new\n" for p in fresh)
    assert (checkout / SCRIPTS / "haiku.py").read_text() == "old\n" and link.is_symlink()
