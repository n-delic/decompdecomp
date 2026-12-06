import importlib.util
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "wii_prune_auto_slice",
    Path(__file__).resolve().parents[1] / "tools" / "wii_prune_auto_slice.py",
)
assert _SPEC and _SPEC.loader
mod = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(mod)


def _setup_repo(tmp_path: Path, src_text: str) -> Path:
    cfg = tmp_path / "config" / "REXE01"
    cfg.mkdir(parents=True)
    (cfg / "splits.txt").write_text(
        "auto/text_80001000.c:\n\t.text       start:0x80001000 end:0x80001100\n",
        encoding="utf-8",
    )
    (cfg / "symbols.txt").write_text(
        "in_range = .text:0x80001000; // type:function\n"
        "out_plain = .text:0x80002000; // type:function\n"
        "out_kr = .text:0x80002100; // type:function\n"
        "out_fp = .text:0x80002200; // type:function\n",
        encoding="utf-8",
    )
    src = tmp_path / "src" / "auto" / "text_80001000.c"
    src.parent.mkdir(parents=True)
    src.write_text(src_text, encoding="utf-8")
    return src


def test_prunes_out_of_range_including_kr_and_fnptr_and_keeps_referenced_protos(tmp_path):
    src = _setup_repo(
        tmp_path,
        "static int local_helper(void) { return 1; }\n\n"
        "int out_plain(int x) {\n    return x + 1;\n}\n\n"
        "int out_kr(a)\nint a;\n{\n    return a + 2;\n}\n\n"
        "void (*out_fp(void (*cb)(int)))(int) {\n    return cb;\n}\n\n"
        "int in_range(void) {\n    return local_helper() + out_plain(3);\n}\n",
    )
    rc = mod.prune(tmp_path, "auto/text_80001000.c", "REXE01", apply=True, all_names=False,
                   keep_referenced_protos=True)
    assert rc == 0
    out = src.read_text(encoding="utf-8")
    assert "static int local_helper(void)" in out
    assert "int in_range(void)" in out
    assert "extern int out_plain(int x);" in out
    assert "return x + 1;" not in out
    assert "out_kr" not in out
    assert "out_fp" not in out
