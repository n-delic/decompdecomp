"""Check byte order's instrumented build (port/byte_order_rewrite.py, port/byte_order_build.py, host.c's hooks): the
rewrite of a game's C by the compiler's syntax tree, run for real against the recorder; the host's hooks on big-endian
memory; the port-fix queue made from a report. They need clang (any, as the rewrite only reads its tree); the pinned
Zig's clang is the same compiler, so the build drives it with `zig cc`."""
import os
import re
import shutil
import stat
import subprocess
from pathlib import Path

import pytest

from decompnet.consoles.n64.port import GLUE
from decompnet.port import byte_order, byte_order_build, byte_order_rewrite

CLANG = shutil.which("clang")
HOST = Path(__file__).resolve().parents[1] / "src/decompnet/consoles/n64/port_wasm/host.c"
needs_clang = pytest.mark.skipif(CLANG is None, reason="needs clang for the syntax tree")

SAMPLE = r"""
typedef unsigned short u16; typedef unsigned int u32; typedef unsigned char u8;
struct S { u16 a; u16 b; u32 bits : 3; u32 w; };
u16 pair[2]; u8 bytes[4]; u32 word, same; struct S st; volatile u32 vol;
static u32 table[2] = { 1, 2 };
extern int bo_report(const char *);
static u32 first(u32 *p) { return *p; }
int main(int argc, char **argv) {
    u32 local = 5; int i = 0;
    pair[0] = 0x1122; pair[1] = 0x3344;
    u32 joined = *(u32 *)pair;                              /* a finding */
    word = 0xAABBCCDD; same = word;                         /* same size both ways: none */
    for (i = 0; i < 4; i++) bytes[i] = i + 1;
    u32 assembled = *(u32 *)bytes;                          /* a finding */
    st.a++; st.b = st.a; st.bits = 2; st.w += local;
    static u32 sv = 3;
    word = first(&word) + sizeof(st.w) + table[argc & 1] + sv;
    switch (argc) { case 1: word = pair[i - 4]; break; }
    return bo_report(argv[1]) + (joined == assembled) + (same == 0) + (int)vol;
}
"""


def tree(tmp_path, text=SAMPLE, name="s.c"):
    path = tmp_path / name
    path.write_text(text, encoding="utf-8")
    return path, byte_order_rewrite.ast_of([CLANG], ["-O0"], path)


@needs_clang
def test_the_rewrite_compiles_and_the_recorder_finds_what_a_pc_reads_differently(tmp_path):
    path, ast = tree(tmp_path)
    text, count = byte_order_rewrite.rewrite(SAMPLE, ast, "s.c", str(path))
    assert count > 10
    out = tmp_path / "s2.c"
    out.write_text(text, encoding="utf-8")
    exe, report = tmp_path / "s2", tmp_path / "report.tsv"
    built = subprocess.run([CLANG, "-std=gnu11", "-Wno-everything", "-pthread", "-I", str(GLUE), "-o", str(exe), str(out),
                            str(GLUE / "byte_order.c")], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    subprocess.run([str(exe), str(report)], capture_output=True, text=True, timeout=60)
    found = byte_order.parse(report.read_text(encoding="utf-8"))
    lines = SAMPLE.splitlines()
    first, second = (next(n for n, text in enumerate(lines, 1) if f"u32 {name} =" in text) for name in ("joined", "assembled"))
    assert [(f["file"], f["line"], f["size"]) for f in sorted(found, key=lambda f: f["line"])] == [("s.c", first, 4), ("s.c", second, 4)]
    joined = next(f for f in found if f["line"] == first)
    assert {w["size"] for w in joined["writers"]} == {2}
    assembled = next(f for f in found if f["line"] == second)
    assert {w["size"] for w in assembled["writers"]} == {1}  # one-byte stores are recorded, a wider read is made of them


@needs_clang
def test_what_has_no_address_or_no_statement_expression_is_left_alone(tmp_path):
    path, ast = tree(tmp_path)
    text, _ = byte_order_rewrite.rewrite(SAMPLE, ast, "s.c", str(path))
    body = text.split("#line 1\n", 1)[1]
    assert "st.bits = 2;" in body                              # a bit-field
    assert "u32 local = 5;" in body and "st.w += (({" not in body or "local" not in re.findall(r"&\(([^)]*)\)", body)
    assert "sizeof(st.w)" in body                              # an operand that is never evaluated
    assert "static u32 sv = 3;" in body                        # a static local's initializer
    assert "case 1:" in body
    assert body.count("bo_load") + body.count("bo_store") > 10
    assert byte_order_rewrite.rewrite("int x;\n", ast, "t.c", "t.c")[1] == 0  # nothing to find in another file


LOCALS = r"""
typedef unsigned char u8; typedef unsigned short u16; typedef unsigned int u32;
extern int bo_report(const char *);
static void fill(u8 *p) { p[0] = 1; p[1] = 2; p[2] = 3; p[3] = 4; }
static u32 through(u32 arg) { u8 *p = (u8 *)&arg; p[0] = 9; return arg; }
int main(int argc, char **argv) {
    u32 shared; u32 plain = 7; u32 sum;
    fill((u8 *)&shared);
    sum = shared + plain;                                    /* shared: bytes stored at 1, read at 4 */
    sum += through(5);                                       /* the parameter, written through a pointer */
    return bo_report(argv[1]) + (int)sum;
}
"""


@needs_clang
def test_a_local_whose_address_is_taken_is_recorded_and_one_nothing_points_at_is_not(tmp_path):
    """A local handed to a callee as `u8 *` is memory the callee writes at another size: its direct reads are recorded
    (the finding), a register-like local (`plain`) is left alone. Parameters likewise."""
    path, ast = tree(tmp_path, LOCALS, "l.c")
    text, count = byte_order_rewrite.rewrite(LOCALS, ast, "l.c", str(path))
    body = text.split("#line 1\n", 1)[1]
    assert "&(shared)" in body and "&(arg)" in body, body
    assert "&(plain)" not in body and "&(sum)" not in body
    out = tmp_path / "l2.c"
    out.write_text(text, encoding="utf-8")
    exe, report = tmp_path / "l2", tmp_path / "report.tsv"
    built = subprocess.run([CLANG, "-std=gnu11", "-Wno-everything", "-pthread", "-I", str(GLUE), "-o", str(exe), str(out),
                            str(GLUE / "byte_order.c")], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    subprocess.run([str(exe), str(report)], capture_output=True, text=True, timeout=60)
    found = byte_order.parse(report.read_text(encoding="utf-8"))
    lines = LOCALS.splitlines()
    read_shared = next(n for n, t in enumerate(lines, 1) if "sum = shared + plain;" in t)
    read_arg = next(n for n, t in enumerate(lines, 1) if "return arg;" in t)
    assert sorted((f["line"], f["size"]) for f in found) == sorted([(read_shared, 4), (read_arg, 4)])


@needs_clang
def test_the_lines_of_the_game_stay_where_they_were(tmp_path):
    path, ast = tree(tmp_path)
    text, _ = byte_order_rewrite.rewrite(SAMPLE, ast, "s.c", str(path))
    assert text.count("\n") - byte_order_rewrite.PRELUDE.count("\n") == SAMPLE.count("\n")
    assert text.startswith(byte_order_rewrite.PRELUDE) and "#line 1\n" in text


@needs_clang
def test_a_macro_is_not_rewritten(tmp_path):
    source = "typedef unsigned int u32; u32 g;\n#define GET (g)\nu32 f(void) { return GET + g; }\n"
    path, ast = tree(tmp_path, source, "m.c")
    text, count = byte_order_rewrite.rewrite(source, ast, "m.c", str(path))
    assert count == 1 and "return GET + ({" in text


@needs_clang
def test_instrument_rewrites_a_folder_keeps_the_cache_and_a_file_that_wont_compile(tmp_path):
    zig = tmp_path / "zig"  # a stand-in that runs clang as `zig cc` does
    zig.write_text(f'#!/bin/sh\nshift\nexec {CLANG} "$@"\n', encoding="utf-8")
    zig.chmod(zig.stat().st_mode | stat.S_IEXEC)
    out = tmp_path / "build"
    (out / "src").mkdir(parents=True)
    (out / "include").mkdir()
    (out / "include" / "common.h").write_text("typedef unsigned int u32;\n", encoding="utf-8")
    (out / "src" / "a.c").write_text('#include "common.h"\nu32 g;\nvoid a(void) { g = g + 1; }\n', encoding="utf-8")
    (out / "src" / "b.c").write_text('#include "common.h"\nvoid b(void) { }\n', encoding="utf-8")

    def serial(jobs, work, log, what, step=None):
        return [str(r) for r in (work(j) for j in jobs) if r]
    first = byte_order_build.instrument(out, str(zig), [], dict(os.environ), lambda *_: None, serial)
    assert first["files"] == 2 and first["accesses"] == 2 and first["kept"] == []
    assert "bo_store" in (out / "src" / "a.c").read_text(encoding="utf-8")
    original = (out / "src" / "a.c").read_text(encoding="utf-8")
    # gather writes the original again before the next build: the cache gives the same rewrite without the compiler
    (out / "src" / "a.c").write_text('#include "common.h"\nu32 g;\nvoid a(void) { g = g + 1; }\n', encoding="utf-8")
    zig.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
    again = byte_order_build.instrument(out, str(zig), [], dict(os.environ), lambda *_: None, serial)
    assert again["accesses"] == 2 and (out / "src" / "a.c").read_text(encoding="utf-8") == original
    # a file the compiler won't take keeps its C (the build gathers the originals again before each rewrite)
    (out / "src" / "a.c").write_text('#include "common.h"\nu32 g;\nvoid a(void) { g = g + 1; }\n', encoding="utf-8")
    broken = '#include "common.h"\nu32 g;\nvoid c(void) { g = g + 1 }\n'
    (out / "src" / "c.c").write_text(broken, encoding="utf-8")
    zig.write_text(f'#!/bin/sh\nshift\nexec {CLANG} "$@"\n', encoding="utf-8")
    third = byte_order_build.instrument(out, str(zig), [], dict(os.environ), lambda *_: None, serial)
    assert third["kept"] == ["c.c"] and (out / "src" / "c.c").read_text(encoding="utf-8") == broken


def test_the_hosts_hooks_record_big_endian_memory_and_forget_what_the_host_wrote(tmp_path):
    """host.c's hooks (PORT_BYTE_ORDER), cut out of the file and run on a big-endian buffer."""
    cc = shutil.which("cc") or CLANG
    if cc is None:
        pytest.skip("no C compiler")
    text = HOST.read_text(encoding="utf-8")
    block = text[text.index("#ifdef PORT_BYTE_ORDER"):text.index("#else\n#define BO_FORGET")]
    block = block.replace("#ifdef PORT_BYTE_ORDER\n", "").replace('"../port_glue/byte_order.h"', '"byte_order.h"')
    source = tmp_path / "hooks.c"
    source.write_text(r'''
#include <stdint.h>
#include <stdio.h>
#include <string.h>
#include <stdlib.h>
typedef uint32_t u32;
struct w2c_env { int unused; };
static uint8_t *M;
static inline uint32_t gv(uint32_t a) { return a & 0xFFFF; }
''' + block + r'''
int main(int argc, char **argv) {
    (void)argc;
    M = calloc(1, 0x10000);
    strcpy((char *)M + 0x8000, "game.c");
    /* two big-endian halfwords at 0x80000100, read as one word: the PC would read 0x22114433 */
    M[0x100] = 0x11; M[0x101] = 0x22; M[0x102] = 0x33; M[0x103] = 0x44;
    w2c_env_bo_store(NULL, 0x80000100, 2, 0x8000, 7);
    w2c_env_bo_store(NULL, 0x80000102, 2, 0x8000, 8);
    w2c_env_bo_load(NULL, 0x80000100, 4, 0x8000, 9);
    /* a word stored and read as a word is fine */
    M[0x200] = 1; M[0x201] = 2; M[0x202] = 3; M[0x203] = 4;
    w2c_env_bo_store(NULL, 0x80000200, 4, 0x8000, 11);
    w2c_env_bo_load(NULL, 0x80000200, 4, 0x8000, 12);
    /* what the host wrote over (a DMA) is forgotten: a mismatching read of it is not a finding */
    w2c_env_bo_store(NULL, 0x80000300, 2, 0x8000, 14); w2c_env_bo_store(NULL, 0x80000302, 2, 0x8000, 15);
    BO_FORGET(0x80000300, 4);
    w2c_env_bo_load(NULL, 0x80000300, 4, 0x8000, 16);
    /* the console's hardware registers are not RAM */
    w2c_env_bo_load(NULL, 0xA4040010, 4, 0x8000, 17);
    return bo_report(argv[1]);
}
''', encoding="utf-8")
    exe, report = tmp_path / "hooks", tmp_path / "report.tsv"
    built = subprocess.run([cc, "-std=gnu11", "-Wno-everything", "-pthread", "-I", str(GLUE), "-o", str(exe), str(source),
                            str(GLUE / "byte_order.c")], capture_output=True, text=True)
    assert built.returncode == 0, built.stderr
    assert subprocess.run([str(exe), str(report)], capture_output=True, timeout=30).returncode == 0
    found = byte_order.parse(report.read_text(encoding="utf-8"))
    assert [(f["file"], f["line"], f["size"], [w["size"] for w in f["writers"]]) for f in found] == [("game.c", 9, 4, [2, 2])]


def test_the_port_fix_queue_is_made_from_the_report(tmp_path):
    root = tmp_path
    assert byte_order.pending(root) == {} and byte_order.function_brief(root, "func_8001") == ""
    report = byte_order.report_file(root)
    report.parent.mkdir(parents=True)
    report.write_text("# decompdecomp byte-order report 1\nfunc_8001.c:9\t4\t5\t3\tfunc_8002.c:4/1,func_8001.c:5/1\n"
                      "common.h:2\t4\t1\t0\t\nfunc_8003.c:3\t2\t1\t0\tfunc_8001.c:1/1\n", encoding="utf-8")
    assert sorted(byte_order.pending(root)) == ["func_8001", "func_8003"]  # a header isn't a function; a writer isn't claimed
    brief = byte_order.function_brief(root, "func_8001")
    assert "func_8001.c:9 reads 4 bytes 5 time(s)" in brief and "#ifdef PORT" in brief
    byte_order.mark_fixed(root, "func_8001")
    assert sorted(byte_order.pending(root)) == ["func_8003"]
    # a newer report (a new Check byte order) starts over: only a run says the fix worked
    os.utime(report, (report.stat().st_atime, report.stat().st_mtime + 10))
    assert sorted(byte_order.pending(root)) == ["func_8001", "func_8003"]
