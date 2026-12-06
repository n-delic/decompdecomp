"""The byte-order recorder (consoles/n64/port_glue/byte_order.c) and its report reader (port/byte_order.py), driven
by a small game-shaped C program (tests/port_byte_order.c) built with the computer's C compiler (skips without one)."""
import shutil
import subprocess
from pathlib import Path

import pytest

from decompnet.consoles.n64.port import GLUE
from decompnet.port import byte_order

DRIVER = Path(__file__).with_name("port_byte_order.c")
CC = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")


def run(tmp_path, *flags):
    if CC is None:
        pytest.skip("No C compiler on this computer.")
    exe, report = tmp_path / "bo", tmp_path / "report.tsv"
    built = subprocess.run([CC, "-std=c11", "-O0", "-pthread", "-Wno-strict-aliasing", "-I", str(GLUE), *flags, "-o", str(exe),
                            str(DRIVER), str(GLUE / "byte_order.c")], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    done = subprocess.run([str(exe), str(report)], capture_output=True, text=True, timeout=60)
    assert done.returncode == 0, done.stderr
    return report.read_text(encoding="utf-8")


def test_only_reads_of_bytes_written_at_another_size_are_findings(tmp_path):
    found = byte_order.parse(run(tmp_path))
    assert len(found) == 3, found  # the joined halves, the assembled bytes, the loop's reads; not the word, the copy, the ROM words
    joined = next(f for f in found if {w["size"] for w in f["writers"]} == {2})
    assert joined["count"] == 1 and joined["size"] == 4 and joined["first_frame"] == 2
    loop, assembled = sorted((f for f in found if f is not joined), key=lambda f: -f["count"])
    assert loop["count"] == 2 and assembled["count"] == 1
    assert {w["size"] for w in assembled["writers"]} == {1}
    assert len({w["line"] for w in assembled["writers"]}) == 1  # the one loop line wrote every byte


def test_the_report_reader_ranks_and_sums():
    text = ("# decompdecomp byte-order report 1\n# read\tsize\tcount\tfirst_frame\twriters\n"
            "a.c:10\t4\t3\t7\ta.c:5/1,a.c:6/1\nb.c:20\t4\t9\t1\tb.c:2/2\nnot a line\n")
    found = byte_order.parse(text)
    assert [f["file"] for f in found] == ["b.c", "a.c"]  # the most frequent first
    summary = byte_order.counts(found)
    assert summary == {"lines": 2, "reads": 12}
    assert found[1]["writers"] == [{"file": "a.c", "line": 5, "size": 1}, {"file": "a.c", "line": 6, "size": 1}]
    assert "#ifdef TARGET_PC" in byte_order.brief(found[1])


def test_no_report_means_not_checked(tmp_path):
    assert byte_order.summary(tmp_path) is None
