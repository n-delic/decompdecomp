"""A saved file whose metadata changed but whose bytes didn't (a sync tool rewriting it) doesn't stop its check."""

import os

from decompnet.app import saves


def _setup(tmp_path):
    (tmp_path / "src").mkdir()
    source = tmp_path / "src" / "f.c"
    source.write_text("int f(void) { return 1; }\n")
    guard = {"src/f.c": saves._file_identity(source), "src": saves._file_identity(tmp_path / "src")}
    contents = {}
    saves._remember_contents(tmp_path, ["src/f.c", "src"], guard, contents)
    return source, guard, contents


def test_identical_rewrite_is_not_a_change(tmp_path):
    source, guard, contents = _setup(tmp_path)
    data = source.read_bytes()
    source.unlink()
    source.write_bytes(data)  # new inode and times, same bytes
    os.utime(source, ns=(1, 1))
    assert saves._unchanged(tmp_path, "src/f.c", guard, contents)
    assert saves._unchanged(tmp_path, "src", guard, contents)
    assert guard["src/f.c"] == saves._file_identity(source)  # adopted


def test_different_bytes_still_stop_the_verdict(tmp_path):
    source, guard, contents = _setup(tmp_path)
    source.write_text("int f(void) { return 2; }\n")
    os.utime(source, ns=(1, 1))
    assert not saves._unchanged(tmp_path, "src/f.c", guard, contents)


def test_a_file_added_to_a_guarded_folder_still_counts(tmp_path):
    source, guard, contents = _setup(tmp_path)
    (tmp_path / "src" / "g.c").write_text("")
    os.utime(tmp_path / "src", ns=(1, 1))
    assert not saves._unchanged(tmp_path, "src", guard, contents)


def test_changed_before_its_contents_were_read_still_counts(tmp_path):
    source, guard, _ = _setup(tmp_path)
    os.utime(source, ns=(1, 1))
    assert not saves._unchanged(tmp_path, "src/f.c", guard, {})
