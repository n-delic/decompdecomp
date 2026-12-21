"""The list of repairs matchers leave for builders (.claude/skills/match-function/scripts/repair_queue.py)."""
import importlib.util
import time
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[1] / ".claude" / "skills" / "match-function" / "scripts" / "repair_queue.py"


@pytest.fixture
def queue(tmp_path, monkeypatch):
    monkeypatch.setenv("DECOMP_REPAIR_REQUESTS", str(tmp_path / "requests"))
    spec = importlib.util.spec_from_file_location("repair_queue", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def add(queue, tmp_path, title, capsys):
    report, before = tmp_path / "report.md", tmp_path / "work.c"
    report.write_text(f"why: {title}\n")
    before.write_text("int f(void) { return 1; }\n")
    assert queue.main(["add", "--project", "demo", "--function", "f", "--title", title, "--report", str(report),
                       "--before", str(before)]) == 0
    return capsys.readouterr().out


def test_builders_take_requests_oldest_first_and_each_goes_to_one(queue, tmp_path, capsys):
    first = add(queue, tmp_path, "first", capsys).split()[1].rstrip(":")
    add(queue, tmp_path, "second", capsys)
    assert "already asks for this" in add(queue, tmp_path, "first", capsys)
    (tmp_path / "work.c").unlink()  # the matcher's folder goes with its session; the request keeps its own copy
    assert queue.main(["take", "one"]) == 0
    out = capsys.readouterr().out
    assert "why: first" in out and Path(out.split("before: ")[1].strip()).read_text().startswith("int f")
    assert queue.main(["take", "two"]) == 0 and "why: second" in capsys.readouterr().out
    assert queue.main(["take", "three"]) == queue.NONE_WAITING
    assert queue.main(["done", first, "--pr", "https://example.invalid/1"]) == 0
    capsys.readouterr()
    queue.main(["list"])
    out = capsys.readouterr().out
    assert "0 repair requests waiting, 1 being built" in out and "first" not in out
    queue.main(["list", "--all"])
    assert "done https://example.invalid/1" in capsys.readouterr().out


def test_a_request_goes_back_when_its_builder_gives_up_or_never_finishes(queue, tmp_path, capsys):
    name = add(queue, tmp_path, "first", capsys).split()[1].rstrip(":")
    queue.main(["take", "one"])
    assert queue.main(["back", name]) == 0 and queue.main(["take", "two"]) == 0
    request = queue.get(name)
    assert request["builder"] == "two"
    queue.save(dict(request, taken=time.time() - queue.TAKEN_SECONDS - 1))
    assert queue.main(["take", "three"]) == 0 and queue.get(name)["builder"] == "three"
    assert queue.main(["drop", name, "--why", "a family has it"]) == 0
    assert queue.main(["take", "four", name]) == queue.NONE_WAITING


def test_an_empty_report_is_refused(queue, tmp_path):
    (tmp_path / "empty.md").write_text("\n")
    with pytest.raises(SystemExit, match="is empty"):
        queue.main(["add", "--project", "p", "--function", "f", "--title", "t", "--report", str(tmp_path / "empty.md")])
