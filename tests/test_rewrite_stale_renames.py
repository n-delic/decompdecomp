import os
from types import SimpleNamespace

from decompnet.app.forkengine import ForkEngine


def test_rewrites_stale_fn_and_lbl_and_preserves_unknown(tmp_path):
    ForkEngine._SYM_RENAME_CACHE.clear()
    sym = tmp_path / "config" / "REXE01" / "symbols.txt"
    sym.parent.mkdir(parents=True)
    sym.write_text(
        "MyFunc = .text:0x80012340; // type:function\n"
        "g_Table = .rodata:0x8030ABCD; // type:object\n"
        "Foo::Bar(int) = .text:0x80010000; // non-C identifier\n"
        "fn_80099999 = .text:0x80099999; // still placeholder\n",
        encoding="utf-8",
    )
    fp = SimpleNamespace(root=tmp_path)
    src = "void caller() { fn_80012340(lbl_8030ABCD); fn_80010000(); fn_80099999(); fn_DEADBEEF(); }"
    out = ForkEngine._rewrite_stale_renamed_symbols(fp, src)
    assert out == "void caller() { MyFunc(g_Table); fn_80010000(); fn_80099999(); fn_DEADBEEF(); }"


def test_mtime_cache_reuses_and_invalidates(tmp_path):
    ForkEngine._SYM_RENAME_CACHE.clear()
    sym = tmp_path / "config" / "REXE01" / "symbols.txt"
    sym.parent.mkdir(parents=True)
    sym.write_text("OldName = .text:0x80020000;\n", encoding="utf-8")
    fp = SimpleNamespace(root=tmp_path)

    assert ForkEngine._rewrite_stale_renamed_symbols(fp, "fn_80020000()") == "OldName()"
    assert str(sym) in ForkEngine._SYM_RENAME_CACHE

    sym.write_text("NewerLongerName = .text:0x80020000;\n", encoding="utf-8")
    st = sym.stat()
    os.utime(sym, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000))
    assert ForkEngine._rewrite_stale_renamed_symbols(fp, "fn_80020000()") == "NewerLongerName()"


def test_fast_path_without_config_or_placeholders(tmp_path):
    ForkEngine._SYM_RENAME_CACHE.clear()
    fp = SimpleNamespace(root=tmp_path)
    assert ForkEngine._rewrite_stale_renamed_symbols(fp, "int x = 1;") == "int x = 1;"
    assert ForkEngine._rewrite_stale_renamed_symbols(fp, "fn_80012340();") == "fn_80012340();"
