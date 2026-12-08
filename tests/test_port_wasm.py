"""The WebAssembly build of a finished game (port/wasm): what it takes from the game's save repository."""

import json
import re
from pathlib import Path

import pytest

from decompnet.consoles import get
from decompnet.network import NetworkError
from decompnet.port.wasm.build import addresses, function_table, gather, linked, renames


def save(tmp_path):
    repo = tmp_path / "game"
    (repo / "progress" / "src").mkdir(parents=True)
    (repo / "progress" / "include").mkdir()
    (repo / "progress" / "include" / "common.h").write_text("typedef int s32;\n")
    (repo / "progress" / "include" / "common_local_source_599.h").write_text('#include "common.h"\n')
    for name, text in {"race_update.c": "void race_update(void) {}\n", "osCreateThread.c": "void osCreateThread(void) {}\n",
                       "tokenize.c": "void tokenize(void) { /* console stack layout */ }\n"}.items():
        (repo / "progress" / "src" / name).write_text(text)
    manifest = {"layout": [{"name": "race_update", "vram": 0x80001000, "size": 8, "status": "open"},
                           {"name": "tokenize", "vram": 0x80001008, "size": 8, "status": "open"}],
                "symbols": [{"name": "gRecords", "address": 0x800C35A0, "size": 0, "kind": "data"},
                            {"name": "list_find_node", "address": 0x80022318, "size": 92, "kind": "func"},
                            {"name": "race_update", "address": 0x80001000, "size": 8, "kind": "func"}]}
    manifest["function_headers"] = {"race_update": "local_source_599"}  # from the game's own source: its part's header
    (repo / "progress" / "decompdecomp.json").write_text(json.dumps(manifest))
    port = repo / "port" / "wasm"
    for folder in ("src", "overrides", "include"):
        (port / folder).mkdir(parents=True)
    (port / "exclude.txt").write_text("# libultra the host provides\nosCreateThread.c\n")
    (port / "src" / "func_8001E640.c").write_text('#include "common.h"\nvoid func_8001E640(void *t) {}\n')
    (port / "overrides" / "tokenize.c").write_text("void tokenize(void) { /* &tokens[n] */ }\n")
    (port / "include" / "gap.h").write_text("#define M2C_UNK s32\n")
    return repo, manifest


def test_the_build_takes_matched_c_less_what_the_host_provides_plus_the_ports_own(tmp_path):
    """A racing game: 2,092 matched files, 69 of them libultra the host provides, 4 functions only the port has C
    for (the split had left them as data) and 6 files the port needs its own version of."""
    repo, _ = save(tmp_path)
    out = tmp_path / "build"
    chosen = gather(repo, out)
    assert sorted(chosen) == ["func_8001E640.c", "race_update.c", "tokenize.c"]
    assert chosen["tokenize.c"].parent.name == "overrides"
    built = {p.name: p.read_text() for p in (out / "src").glob("*.c")}
    assert built["race_update.c"].startswith('#include "common_local_source_599.h"\n')  # its part's header
    assert built["func_8001E640.c"].count('#include "common') == 1  # the shared header, included once
    assert "&tokens[n]" in built["tokenize.c"]
    assert {p.name for p in (out / "include").glob("*.h")} == {"common.h", "common_local_source_599.h", "gap.h"}
    (repo / "port" / "wasm" / "src" / "func_8001E640.c").unlink()  # a file that went goes from the build too
    gather(repo, out)
    assert not (out / "src" / "func_8001E640.c").exists()


def test_the_build_uses_original_code_for_a_profiled_rom_address(tmp_path):
    from decompnet.port.wasm.build import original_code

    repo, manifest = save(tmp_path)
    host = tmp_path / "host"
    (host / "games").mkdir(parents=True)
    sha1 = "a" * 40
    (host / "games" / f"{sha1}.original").write_text("# compiler stack layout\n0x80001000\n0x80001008\n")
    manifest["game"] = {"sha1": sha1.upper()}
    fixed, _ = addresses(manifest)
    original = original_code(host, manifest, fixed)
    assert original == {"race_update.c", "tokenize.c"}
    out = tmp_path / "build"
    chosen = gather(repo, out, original)
    assert "race_update.c" not in chosen
    assert chosen["tokenize.c"].parent.name == "overrides"
    manifest["game"]["sha1"] = "a" * 39 + "b"
    assert original_code(host, manifest, fixed) == set()


def test_the_profiled_menu_quad_allocator_keeps_its_implicit_result():
    from pathlib import Path

    from decompnet.port.wasm.build import original_code

    host = Path(get("n64").port_kit.wasm)
    manifest = {"game": {"sha1": "da3f262dfb86cff1376c9a1aa081212e5a7aad64"}, "layout": [
        {"name": "new_panel", "vram": 0x8004C4D0},
        {"name": "draw_panel", "vram": 0x8004C370},
    ]}
    fixed, _ = addresses(manifest)
    assert original_code(host, manifest, fixed) == {"new_panel.c"}


def test_a_save_written_before_saves_named_headers_takes_the_projects_own(tmp_path):
    """An N64 game's save from before saves named each function's header had per-part headers but no
    function_headers: every function got the shared header and 268 files stopped at `unknown type name`. The
    project's own mapping (play.function_headers) fills the gap."""
    repo, manifest = save(tmp_path)
    del manifest["function_headers"]
    (repo / "progress" / "decompdecomp.json").write_text(json.dumps(manifest))
    out = tmp_path / "build"
    gather(repo, out, function_headers={"race_update": "local_source_599"})
    assert (out / "src" / "race_update.c").read_text().startswith('#include "common_local_source_599.h"\n')


def test_a_file_an_old_save_wrote_in_another_case_is_not_deleted_as_stale(tmp_path):
    """An old save wrote SelectStateReset.c into the build; a rename left selectStateReset.c. On a case-insensitive
    disk they are one file, and the build deleted it as stale: that function's C was gone and the build stopped."""
    repo, _ = save(tmp_path)
    out = tmp_path / "build"
    (out / "src").mkdir(parents=True)
    (out / "src" / "Race_Update.c").write_text("old")  # what an old save left, in another case
    gather(repo, out)
    names = {p.name.casefold() for p in (out / "src").glob("*.c")}
    assert "race_update.c" in names


def test_an_object_an_old_save_named_in_another_case_is_still_linked(tmp_path):
    for name in ("SelectStateReset.o", "race_update.o", "gone.o"):
        (tmp_path / name).write_bytes(b"")
    assert [p.name for p in linked(tmp_path, {"selectStateReset.c": 0, "race_update.c": 0})] == [
        "SelectStateReset.o", "race_update.o"]


def test_a_folder_that_isnt_a_save_says_so(tmp_path):
    with pytest.raises(NetworkError, match="save repository"):
        gather(tmp_path, tmp_path / "build")


def test_every_function_and_datum_gets_its_console_address_from_the_manifest(tmp_path):
    _, manifest = save(tmp_path)
    rows, functions = addresses(manifest)
    assert "race_update 0x80001000 func" in rows and "gRecords 0x800C35A0 data" in rows
    assert "list_find_node 0x80022318 func" in rows  # a second name for a function resolves too
    assert functions == {"race_update", "tokenize", "list_find_node"}
    assert len([r for r in rows if r.startswith("race_update ")]) == 1


def test_calls_through_pointers_find_functions_by_their_console_address():
    header = ("/* export: 'race_update' */\nvoid w2c_game_race_update(w2c_game*);\n"
              "/* export: 'func_8001E640' */\nvoid w2c_game_func_8001E640(w2c_game*, u32);\n"
              "/* export: 'port_helper' */\nvoid w2c_game_port_helper(w2c_game*);\n")
    table = function_table(header, ["race_update 0x80001000 func", "gRecords 0x800C35A0 data"])
    assert table.index("0x80001000u") < table.index("0x8001E640u")  # sorted: the host searches it
    assert "w2c_game_port_helper" not in table and "port_func_count = 2;" in table


def test_the_n64_kit_has_the_hosts_part():
    kit = get("n64").port_kit
    assert (kit.wasm / "host.c").is_file() and (kit.wasm / "libultra.sigs").is_file()
    assert "127.0.0.1" in (kit.wasm / "live.c").read_text() or "INADDR_LOOPBACK" in (kit.wasm / "live.c").read_text()
    assert "port_audio_task" in (kit.wasm / "audio.c").read_text()
    for row in (kit.wasm / "libultra.sigs").read_text().splitlines():
        assert len(row.split("\t")) == 3, row


def test_a_call_by_a_functions_older_name_goes_to_the_function(tmp_path):
    """Polishing renamed func_8007F798; a caller's C still used the old name, which linked in the decomp through its
    symbol table but left the WebAssembly build calling a stub: no graphics task ever started."""
    a, b = tmp_path / "a.ll", tmp_path / "b.ll"
    a.write_text("define void @stream_poll(i32 %0) {\n  ret void\n}\n")
    b.write_text("declare void @func_8007F798(i32)\ndeclare void @func_80001234()\ndeclare i32 @osGetCount()\n"
                 "define void @caller() {\n  call void @func_8007F798(i32 1)\n  ret void\n}\n")
    fixed = ["stream_poll 0x8007F798 func", "caller 0x80001000 func"]
    assert renames([a, b], fixed) == {"func_8007F798": "stream_poll"}  # nothing defined at the others' addresses
    c = tmp_path / "c.ll"  # a call by a data-style automatic name goes to the function there too
    c.write_text("declare void @D_8007F798(i32)\ndefine void @hud() {\n  call void @D_8007F798(i32 1)\n  ret void\n}\n")
    assert renames([a, c], fixed)["D_8007F798"] == "stream_poll"


def test_a_fixed_function_the_c_declared_variadic_gets_its_arguments():
    """A strip-drawing function declared its texture loader `f(void *, u32, s32, s32, ...)` and passed 17
    arguments; the loader takes 17 fixed ones. Called as variadic, 13 went into a varargs buffer it never read: every
    strip of the intro's picture loaded with width and height 0."""
    from decompnet.port.wasm.adapt import adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare ptr @load(ptr, i32, i32, i32, i32)\n"
          "define void @caller(ptr %p) {\n"
          "  %r = call ptr (ptr, i32, ...) @load(ptr noundef %p, i32 noundef 1, i32 noundef 2, i32 noundef 3, i32 noundef 4)\n"
          "  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    assert "call ptr @load(ptr noundef %p, i32 noundef 1, i32 noundef 2, i32 noundef 3, i32 noundef 4)" in out
    assert "..." not in out.split("define")[1]


def test_every_game_load_and_store_is_volatile_so_none_is_narrowed():
    """`v0 = v & 0xFFFF` compiled to a 16-bit load at v's own address: the high half in big-endian memory. A racing
    game's vertex index came back 0 and its intro's picture drew one row in four."""
    from decompnet.port.wasm.beir import volatile
    lines = ["  %1 = load i32, ptr %v, align 4", "  store i32 %2, ptr %w, align 4", "  %3 = load volatile i8, ptr %x",
             "  %4 = load atomic i32, ptr %y seq_cst, align 4", "  call void @f(ptr %v)"]
    assert volatile(lines) == ["  %1 = load volatile i32, ptr %v, align 4", "  store volatile i32 %2, ptr %w, align 4",
                               "  %3 = load volatile i8, ptr %x", "  %4 = load atomic i32, ptr %y seq_cst, align 4",
                               "  call void @f(ptr %v)"]


def test_a_variadic_function_the_c_declared_fixed_gets_its_arguments_in_its_buffer():
    """A text-table loader declared its sprintf `f(u8 *, u8 *, u8 *)`; the sprintf is variadic, so its third
    argument was read from a varargs buffer that wasn't there: a texture pack's name came out wrong, its size 0, and
    the heap stopped the game."""
    from decompnet.port.wasm.adapt import adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare void @fmt(ptr, ptr, ...)\n"
          "define void @caller(ptr %b, ptr %f, ptr %s) {\n"
          "  call void @fmt(ptr noundef %b, ptr noundef %f, ptr noundef %s)\n"
          "  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    assert "call void (ptr, ptr, ...) @fmt(ptr noundef %b, ptr noundef %f, ptr noundef %s)" in out
    unprototyped = ("declare i32 @read_status(...)\ndefine i32 @caller() {\n  %r = call i32 @read_status()\n"
                    "  ret i32 %r\n}\n")  # C's `f()`: no varargs buffer for it
    assert "call i32 @read_status()" in adapt(unprototyped, [], Types(unprototyped), {})


def test_a_call_through_a_pointer_leaves_its_arguments_in_the_register_words():
    """A text-table loader was called through a pointer with the table's record in $a0, declared no parameter, and
    passed $a0 on to the next call: its table came from a stale register word."""
    from decompnet.port.wasm.adapt import REGS, V0, adapt
    from decompnet.port.wasm.beir import Types
    ir = ("define void @run(ptr %h, ptr %rec, i16 %n) {\n"
          "  call void %h(ptr noundef %rec, i16 noundef %n)\n"
          "  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    stores = [line for line in out.splitlines() if line.strip().startswith("store i32") and V0 not in line]
    assert len(stores) == 2 and f"inttoptr (i32 {REGS} to ptr)" in stores[0]
    assert out.index("store i32") < out.index("call void %h(")


def test_a_void_function_leaves_its_last_calls_result_for_a_caller_that_takes_one():
    """A list helper was declared void and ended with the call that made the new node; its caller took the node from
    it, as $v0 still held it on the console. The port returned 0 and a racing game's HUD wrote its texture through
    address 0x0C: the race stopped on the first frame it drew."""
    from decompnet.port.wasm.adapt import V0, adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare ptr @alloc_node(i32)\n"
          "define void @append(i32 %h) {\n  %1 = call ptr @alloc_node(i32 noundef %h) #3\n  ret void\n}\n"
          "define void @caller() {\n  %n = call ptr @append(i32 noundef 1)\n  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    append = out.split("define void @append")[1].split("}")[0]
    assert f"ptr {V0}" in append and append.index("store i32") < append.index("ret void")
    thunk = out.split("define internal ptr @append.port_thunk")[1]
    assert f"load i32, ptr {V0}" in thunk and "ret ptr null" not in thunk


def test_a_void_function_ending_with_a_void_call_keeps_what_that_callee_left():
    """A racing game's start-yaw helper was declared void and ended with a void atan2 wrapper, which itself ended
    with the atan2 call: on the console the angle went through both in $v0 to the caller. The port stored 0 after the
    wrapper and every car started facing backwards."""
    from decompnet.port.wasm.adapt import V0, adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare i32 @atan2(i32, i32)\n"
          "define void @wrapper(i32 %x, i32 %z) {\n  %1 = call i32 @atan2(i32 noundef %x, i32 noundef %z) #2\n"
          "  ret void\n}\n"
          "define void @start_yaw(i32 %x, i32 %z) {\n  call void @wrapper(i32 noundef %x, i32 noundef %z) #2\n"
          "  ret void\n}\n"
          "define void @tidy(ptr %p) {\n  call void @llvm.memset.p0.i32(ptr %p, i8 0, i32 4, i1 false)\n"
          "  ret void\n}\n"
          "define void @caller() {\n  %y = call i32 @start_yaw(i32 noundef 1, i32 noundef 2)\n  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    body = lambda name: out.split(f"define void @{name}")[1].split("}")[0]  # noqa: E731
    assert "%1" in body("wrapper") and f"ptr {V0}" in body("wrapper")
    assert V0 not in body("start_yaw"), "the wrapper's angle stays in $v0"
    assert f"store i32 0, ptr {V0}" in body("tidy"), "an intrinsic runs no callee: 0 as before"
    assert f"load i32, ptr {V0}" in out.split("define internal i32 @start_yaw.port_thunk")[1]


def test_bitfields_get_the_consoles_bits():
    """A big-endian MIPS compiler gives a unit's first bitfield its top bits; wasm32 its bottom ones. A racing
    game's track setup read `b0 : 1` from the wrong bit, ran off the end of its segment table and corrupted the
    next one."""
    from decompnet.port.wasm.build import big_endian_bitfields
    text = ("typedef struct {\n  u32 pad : 27;\n  u32 b4 : 1;\n  u32 b3 : 1;\n  u32 b2 : 1;\n  u32 b1 : 1;\n"
            "  u32 b0 : 1;\n} Flags;\n")
    fixed = big_endian_bitfields(text)
    assert [line.strip() for line in fixed.splitlines()[1:8]] == [
        "u32 b0 : 1;", "u32 b1 : 1;", "u32 b2 : 1;", "u32 b3 : 1;", "u32 b4 : 1;", "u32 pad : 27;", "u32 : 0;"]
    two_units = big_endian_bitfields("struct G {\n  u16 flag : 1;\n  u16 letter : 5;\n  u16 track : 4;\n"
                                     "  u16 values : 12;\n};\n")
    assert [line.strip() for line in two_units.splitlines()[1:9]] == [  # values doesn't fit the first unit
        "u16 : 6;", "u16 track : 4;", "u16 letter : 5;", "u16 flag : 1;", "u16 : 0;",
        "u16 : 4;", "u16 values : 12;", "u16 : 0;"]
    padding = "struct M {\n  s16 h[9];\n  unsigned int :16;\n  unsigned int :32;\n};\n"
    assert big_endian_bitfields(padding) == padding  # padding alone may start mid-unit: as it was


def test_bytes_that_share_a_word_with_the_member_before_them_stay_in_it():
    """A `u16` then five bytes declared `u32 x : 8` put two of them in the u16's word under the console's compiler.
    Every run was started on a fresh word, so they split four and one, the struct grew from 28 to 32 bytes, and the
    array of them an intro cutscene's tracks live in had a stride four bytes too long: its object pointers were
    overwritten by the next fields and the port faulted on the first object it used."""
    from decompnet.port.wasm.build import big_endian_bitfields
    text = ("typedef struct {\n    s32 unk0;\n    f32 unk4;\n    u16 unk14;\n    u32 unk16 : 8;\n"
            "    u32 unk17 : 8;\n    u32 unk18 : 8;\n    u32 unk19 : 8;\n    u32 unk1A : 8;\n} TrackSound;\n")
    lines = [line.strip() for line in big_endian_bitfields(text).splitlines()]
    assert lines[3:6] == ["u16 unk14;", "unsigned char unk16;", "unsigned char unk17;"]
    assert lines[6:] == ["u32 : 8;", "u32 unk1A : 8;", "u32 unk19 : 8;", "u32 unk18 : 8;", "u32 : 0;", "} TrackSound;"]
    # the same bytes after a word-sized member start a fresh word, as before
    fresh = big_endian_bitfields("struct F {\n    s32 a;\n    u32 b : 8;\n    u32 c : 8;\n};\n")
    assert "unsigned char" not in fresh


def test_bitfields_declared_on_one_line_get_the_consoles_bits_too():
    """`struct { unsigned :16; unsigned x : 4; unsigned y : 4; unsigned :8; } bits;` was left as written, so clang gave
    x and y the bits wasm32 does (the second byte of the word) where the console's compiler puts them in the third:
    a menu's text nodes wrote their counts over the height byte of a sprite record, and a title screen was drawn as a
    strip of two-pixel rows."""
    from decompnet.port.wasm.build import big_endian_bitfields
    out = big_endian_bitfields("typedef struct {\n    u8 a;\n    struct { unsigned :16; unsigned x : 4; unsigned y : 4;"
                               " unsigned :8; } bits;\n} Node;\n")
    lines = [" ".join(line.split()) for line in out.splitlines()]
    assert lines[2:] == ["struct {", "unsigned : 8;", "unsigned int y : 4;",
                         "unsigned int x : 4;", "unsigned : 16;", "unsigned : 0;", "} bits;", "} Node;"]
    # a struct on one line with no bitfields is left alone
    plain = "union { struct { u8 h; u8 th; } a; s32 w; } u;\n"
    assert big_endian_bitfields(plain) == plain


def test_several_bitfields_on_one_line_are_one_run():
    """`u32 color:8; u32 mid:16; u32 kind:6; u32 low:2;` on one line: the first was a unit of its own with the rest as
    trailing text, so the struct grew from 44 to 48 bytes."""
    from decompnet.port.wasm.build import big_endian_bitfields
    out = big_endian_bitfields("typedef struct {\n    s32 a;\n    u32 color:8; u32 mid:16; u32 kind:6; u32 low:2;\n} Obj;\n")
    assert [" ".join(line.split()) for line in out.splitlines()[2:-1]] == [
        "u32 low : 2;", "u32 kind : 6;", "u32 mid : 16;", "u32 color : 8;", "u32 : 0;"]
    code = "void f(void) {\n    for (i = 0; i < 4; i++) { x = c ? a : 1; }\n}\n"
    assert big_endian_bitfields(code) == code


def test_bits_that_a_member_after_them_shares_stay_in_a_unit_of_their_size():
    """`unsigned type : 6; unsigned length : 2;` then `char buf[3]` is four bytes under the console's compiler (the
    members start where the bits end). Closed with a zero-width `unsigned` they took a word of their own: eight."""
    from decompnet.port.wasm.build import big_endian_bitfields
    out = big_endian_bitfields("typedef struct {\n    unsigned type : 6;\n    unsigned length : 2;\n    char buf[3];\n} P;\n")
    assert [" ".join(line.split()) for line in out.splitlines()[1:-2]] == [
        "unsigned char length : 2;", "unsigned char type : 6;", "unsigned char : 0;"]
    assert "} __attribute__((aligned(4))) P;" in out
    wide = big_endian_bitfields("struct S {\n  u32 a : 1; u32 b : 1; u32 c : 14;\n  u8 gain;\n};\n")
    assert "unsigned short" in wide and "u32" not in wide.split("gain")[0].split("\n", 1)[1]


def test_comma_separated_bitfields_are_declared_one_by_one():
    """`unsigned int b0 : 1, b1 : 1, ...;` is eight fields: the rewrite saw one and a tail, and the struct was 8 bytes
    where the console's compiler makes it 4."""
    from decompnet.port.wasm.build import big_endian_bitfields
    out = big_endian_bitfields("typedef struct {\n    unsigned int b0 : 1, b1 : 1, b2 : 1, b3 : 1, b4 : 1, b5 : 1, b6 : 1, b7 : 1;\n"
                               "    unsigned int rest : 24;\n} Flags;\n")
    fields = [" ".join(line.split()) for line in out.splitlines()[1:-1]]
    assert fields == ["unsigned int rest : 24;"] + [f"unsigned int b{n} : 1;" for n in range(7, -1, -1)] + ["unsigned int : 0;"]


def test_stack_locals_that_touch_in_the_frame_stay_one_record():
    """m2c names stack locals by their offset: `char sp10[0x20]` and `s32 sp30[2]` are one 0x28-byte record the
    console's compiler built in the frame, and a callee that is handed `sp10` and reads past it reads the words
    after. clang lays locals out as it likes, so an all-star baseball game's export table got entries whose
    handler was stack junk."""
    from decompnet.port.wasm.build import contiguous_stack_locals
    text = ("void func_80025984(s32 arg0, s32 arg1, s32 arg2) {\n    char sp10[0x20];\n    s32 sp30[2];\n"
            "    s32 sp50;\n\n    func_8001A888(sp10, arg0);\n    sp30[0] = arg1;\n    sp30[1] = arg2;\n"
            "    func_8002668C(&D_80086990, sp10);\n    sp50 = 1;\n}\n")
    out = contiguous_stack_locals(text)
    assert "struct { char sp10[0x20]; s32 sp30[2]; } _frame_10;" in out
    assert "func_8001A888(_frame_10.sp10, arg0);" in out
    assert "_frame_10.sp30[1] = arg2;" in out
    assert "func_8002668C(&D_80086990, _frame_10.sp10);" in out
    assert out.count("sp30[2];") == 1 and "    s32 sp50;" in out  # a local that doesn't touch them stays alone
    # a gap between locals (the frame has room the function never names) keeps them apart, and a function with
    # one local, or none, is as it was
    apart = "void f(void) {\n    s32 sp10;\n    s32 sp18;\n    g(&sp10, &sp18);\n}\n"
    assert contiguous_stack_locals(apart) == apart
    single = "void f(void) {\n    char sp10[8];\n    g(sp10);\n}\n"
    assert contiguous_stack_locals(single) == single
    # the rename stops at the function's end: a later function's own `sp10` is not this one's
    two = text + "void h(void) {\n    s32 sp10;\n    sp10 = 1;\n}\n"
    assert two.endswith(contiguous_stack_locals(two)[-len("void h(void) {\n    s32 sp10;\n    sp10 = 1;\n}\n"):])


def test_a_struct_passed_by_value_keeps_every_word_the_caller_passed():
    """A loader's C declared its by-value block 640 bytes; its caller passed 708, and on MIPS the loader read the
    words past 640 from the caller's stack. The thunk copied 640: the last texture name was cut short."""
    from decompnet.port.wasm.adapt import word_thunk
    out = word_thunk("t", "load", "void", ["ptr"], {0: 8}, "void", [("ptr", "%b")], [16])
    assert "alloca [4 x i32]" in out and out.count("store i32") == 4


def test_an_unsigned_byte_argument_widens_without_its_sign():
    """A road polygon's texture coordinates were u8 in the caller and s32 in the callee. Widened with their sign,
    255 became -1 and every road quad sampled one texel: the road came out as a checkerboard."""
    from decompnet.port.wasm.adapt import adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare void @set_uv(ptr, i32)\n"
          "define void @caller(ptr %p, i8 %s) {\n  call void @set_uv(ptr noundef %p, i8 noundef zeroext %s)\n"
          "  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    assert "zext i8" in out and "sext i8" not in out


def test_a_rebuild_compiles_a_file_again_only_when_it_or_a_header_it_includes_changed(tmp_path):
    """Play rebuilt a 2,000-file game in minutes after a Save that changed one function: the keys follow each file's
    own C and the headers it includes, not times a Save rewrites, and a header only some files include (a part's
    common_<part>.h) leaves the others alone."""
    from decompnet.port.wasm.build import _Files
    inc = tmp_path / "include"
    inc.mkdir()
    (inc / "common.h").write_text('#include "types.h"\n')
    (inc / "types.h").write_text("typedef int s32;\n")
    (inc / "common_part.h").write_text('#include "common.h"\n')
    a, b = tmp_path / "a.c", tmp_path / "b.c"
    a.write_text('#include "common.h"\n#include <stdarg.h>\ns32 a;\n')
    b.write_text('#include "common_part.h"\ns32 b;\n')
    keys = lambda: (_Files().key(a, [inc], "zig", "-O0"), _Files().key(b, [inc], "zig", "-O0"))  # noqa: E731
    before = keys()
    a.write_text(a.read_text())  # rewritten as it was: still the same
    assert keys() == before
    (inc / "common_part.h").write_text('#include "common.h"\nextern s32 c;\n')
    after = keys()
    assert after[0] == before[0] and after[1] != before[1]
    (inc / "types.h").write_text("typedef long s32;\n")  # included through another header
    assert all(x != y for x, y in zip(keys(), after))
    assert _Files().key(a, [inc], "zig", "-O1") != _Files().key(a, [inc], "zig", "-O0")  # the flags count


def test_placing_reads_only_the_table_rows_of_the_names_its_function_uses():
    """The signatures and addresses change with nearly every Save, so keying each function's placing on the whole
    tables placed all 2,000 again; it depends only on the rows of the names its IR uses, a call's new name among them."""
    from decompnet.port.wasm.build import table_rows
    ir = "define void @caller() {\n  call void @func_8007F798(i32 1)\n  %1 = load i32, ptr @gRecords\n  ret void\n}\n"
    sigs = {"caller": "void\t", "stream_poll": "void\ti32", "other": "i32\t"}
    fixed = {"caller": "0x80001000 func", "gRecords": "0x800C35A0 data", "other": "0x80002000 func"}
    renamed = {"func_8007F798": "stream_poll"}
    rows = table_rows(ir, sigs, fixed, {"caller", "stream_poll", "other"}, renamed)
    assert [r.split("|")[0] for r in rows] == ["caller", "func_8007F798", "gRecords", "stream_poll"]
    unrelated = table_rows(ir, {**sigs, "other": "void\ti32", "new_fn": "void\t"}, {**fixed, "new_fn": "0x80003000 func"},
                           {"caller", "stream_poll", "other", "new_fn"}, renamed)
    assert unrelated == rows
    assert table_rows(ir, {**sigs, "stream_poll": "void\ti32, i32"}, fixed, {"caller", "stream_poll"}, renamed) != rows


def test_wasm2c_output_that_didnt_change_keeps_its_file(tmp_path):
    """wasm2c writes every part again; only the parts that differ replace the build's, so the host compiles only those."""
    import os

    from decompnet.port.wasm.build import _sync
    old, new = tmp_path / "c", tmp_path / "c.new"
    old.mkdir()
    new.mkdir()
    for name, text in {"game_0.c": "same", "game_1.c": "old", "game_9.c": "gone"}.items():
        (old / name).write_text(text)
    os.utime(old / "game_0.c", (1, 1))
    (new / "game_0.c").write_text("same")
    (new / "game_1.c").write_text("new")
    (new / "game.h").write_text("h")
    _sync(new, old)
    assert sorted(p.name for p in old.iterdir()) == ["game.h", "game_0.c", "game_1.c"] and not new.exists()
    assert (old / "game_0.c").stat().st_mtime == 1 and (old / "game_1.c").read_text() == "new"


def test_the_build_reports_its_steps_and_each_steps_files(tmp_path):
    """Play's bar: which step of how many, and how many of a step's files are done; the log says how many a rebuild
    could keep."""
    from decompnet.port.wasm.build import STEPS, Progress, _parallel
    seen, lines = [], []

    def log(line):
        lines.append(line)
    log.progress = seen.append
    progress = Progress(log, (*STEPS, "Starting the game"))
    progress.start(STEPS[1])
    failed = _parallel(["a.c", "b.c", "c.c"], lambda job: False if job == "a.c" else ("broken" if job == "c.c" else None),
                       log, "files", progress.files)
    assert failed == ["c.c: broken"]
    assert seen[0] == {"phase": STEPS[1], "step": 2, "steps": len(STEPS) + 1}
    assert seen[-1] == {"phase": STEPS[1], "step": 2, "steps": len(STEPS) + 1, "done": 3, "total": 3}
    assert "2 files redone, 1 unchanged" in lines
    Progress(print).start(STEPS[0])  # a log without a bar (the command line) builds the same


def test_the_build_leaves_out_the_library_files_play_proves_besides_exclude_txt(tmp_path):
    repo, _ = save(tmp_path)
    chosen = gather(repo, tmp_path / "build", {"race_update.c"})
    assert sorted(chosen) == ["func_8001E640.c", "tokenize.c"]


def test_calls_that_disagree_with_their_callee_are_recorded_by_kind(tmp_path):
    """Matched but suspicious: the build bridges each call whose C disagrees with its callee, and records it. A
    result counts only when the caller uses it (an unprototyped call names its result either way)."""
    from decompnet.port.wasm import calls
    from decompnet.port.wasm.adapt import adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare void @wrapper(i32, i32)\n"
          "declare i32 @sprintf(ptr, ptr, ...)\n"
          "declare void @loader(ptr, i32, i32)\n"
          "declare void @set_uv(i32)\n"
          "declare void @flush()\n"
          "define void @start_yaw(i32 %x) {\n"
          "  %1 = call i32 @wrapper(i32 noundef %x, i32 noundef 2)\n"
          "  store i32 %1, ptr null, align 4\n"
          "  %2 = call i32 @wrapper(i32 noundef %x, i32 noundef 3)\n"
          "  %3 = call i32 @sprintf(ptr noundef null, ptr noundef null, i32 noundef 1)\n"
          "  call void @loader(ptr noundef null)\n"
          "  call void @set_uv(i8 noundef zeroext 255)\n"
          "  call void @flush(i32 noundef 7)\n"
          "  ret void\n}\n")
    report = []
    adapt(ir, report, Types(ir), {})
    kinds = sorted((r["kind"], r["callee"]) for r in report)
    assert kinds == [("argument-type", "set_uv"), ("extra-arguments", "flush"), ("missing-arguments", "loader"),
                     ("variadic-declared-fixed", "sprintf"), ("void-result", "wrapper")], kinds
    assert next(r for r in report if r["kind"] == "argument-type")["unsigned"]
    # gathered from the build's files, only the linked objects', worst kind first
    o = tmp_path / "o"
    o.mkdir()
    (o / "start_yaw.be.ll.calls").write_text("\n".join(json.dumps(r) for r in report) + "\n")
    (o / "gone.be.ll.calls").write_text(json.dumps({**report[0], "caller": "gone"}) + "\n")
    (o / "old.be.ll.calls").write_text("old calls new with 0 of its 1 arguments\n")  # an older build's sentence
    found = calls.write(tmp_path, [o / "start_yaw.o", o / "old.o"])
    assert list(found) == ["start_yaw"] and json.loads((tmp_path / "calls.json").read_text()) == found
    summary = calls.load(tmp_path)
    assert (summary["functions"], summary["calls"]) == (1, 5)
    assert [k["kind"] for k in summary["kinds"]] == ["void-result", "variadic-declared-fixed", "missing-arguments",
                                                     "argument-type", "extra-arguments"]
    assert summary["kinds"][0]["examples"] == ["start_yaw → wrapper"]
    assert "argument 1: unsigned i8 for i32" in summary["kinds"][3]["examples"][0]


def test_a_function_is_called_from_a_recorded_state_as_mips_passed_its_arguments():
    """compare_behaviour runs one call of the port's decompiled C from the registers the console had (the host's
    PORT_CALL): each function's invoker reads o32's argument words, leading floats from $f12/$f14, a 64-bit value
    from an even pair of words, and gives back $v0 (a void function's: the $v0 word), $v1 or $f0."""
    from decompnet.port.wasm.build import function_table, invoker
    assert invoker("w2c_game_f", "u32", ["u32", "u32"])[1].endswith("out[0] = w2c_game_f(g, w[0], w[1]); out[4] = 1; }")
    assert "w2c_game_f(g, port_f32(f[12]), port_f32(f[14]), w[2])" in invoker("w2c_game_f", "f32", ["f32", "f32", "u32"])[1]
    assert "out[2] = port_b32(" in invoker("w2c_game_f", "f32", ["f32"])[1]
    # a double first: $f12/$f13, low word first; an int then a 64-bit: words 2 and 3 (the even pair)
    assert "port_f64((u64)f[13] << 32 | f[12])" in invoker("w2c_game_f", "void", ["f64"])[1]
    assert "w2c_game_f(g, w[0], port_w64(w, 2))" in invoker("w2c_game_f", "u64", ["u32", "u64"])[1]
    assert "out[0] = port_v0(g); out[4] = 0;" in invoker("w2c_game_f", "void", [])[1], "says it returns nothing"
    header = ("/* export: 'start_yaw' */\nvoid w2c_game_start_yaw(w2c_game*, u32, u32);\n"
              "/* export: 'func_80001000' */\nu32 w2c_game_func_80001000(w2c_game*);\n")
    table = function_table(header, ["start_yaw 0x80002000 func"])
    assert "const PortCall port_calls[] = {\n    {0x80001000u, port_i_w2c_game_func_80001000},\n" \
           "    {0x80002000u, port_i_w2c_game_start_yaw}," in table


def test_a_part_header_the_save_never_wrote_falls_back_to_the_shared_one(tmp_path):
    """A racing game's save named alEvtqNextEvent's part (local_source_<id>) with no header for it: the app compiles
    such a function with the shared header, and the build stopped at the missing file."""
    repo, manifest = save(tmp_path)
    (repo / "progress" / "include" / "common_local_source_599.h").unlink()
    gather(repo, tmp_path / "build")
    assert (tmp_path / "build" / "src" / "race_update.c").read_text().startswith('#include "common.h"\n')


def test_an_unused_kr_varargs_stub_compiles_as_an_unprototyped_function():
    from decompnet.port.wasm.build import kr_varargs
    stub = ("#define va_alist __builtin_va_alist\n#define va_dcl int __builtin_va_alist; ...\n\n"
            "void func_8003DE60(va_alist)\nva_dcl\n{\n}\n")
    assert "void func_8003DE60()\n{" in kr_varargs(stub)
    reads = stub.replace("{\n}", "{ va_list ap; va_start(ap); va_end(ap); }")
    assert kr_varargs(reads) == reads  # one that reads its arguments is left for the port's own C


def test_a_file_defining_other_functions_keeps_only_its_own_when_they_have_theirs(tmp_path):
    """A racing game's three sound-player setters were each matched with C defining all three: the port compiles
    whole files, so the copies collided at link."""
    repo, _ = save(tmp_path)
    both = ("static int helper(void) { return 1; }\n"
            "void race_update(void) { helper(); }\n"
            "void tokenize(void) { /* not race_update's */ }\n"
            "void elsewhere(void) {}\n")
    (repo / "progress" / "src" / "race_update.c").write_text(both)
    gather(repo, tmp_path / "build")
    built = (tmp_path / "build" / "src" / "race_update.c").read_text()
    assert "void race_update(void)" in built and "static int helper" in built
    assert "void tokenize" not in built  # tokenize.c has its own
    assert "void elsewhere" in built  # no file of its own: kept


def test_callers_that_disagree_on_an_unprototyped_return_get_one_signature(tmp_path):
    """A racing game's callers declared a function outside its layout `s32 f();` in one file and `void f();` in
    another: neither defines it, sigs.py skipped declarations with no prototype, and the link refused the two. One
    declared only one way keeps its call sites as they are (the host's builtins take the argument the C passes)."""
    import subprocess
    import sys
    from pathlib import Path

    from decompnet.port.wasm import build
    one = tmp_path / "a.ll"
    one.write_text("declare i32 @func_8021FCA4(...)\ndeclare i32 @__builtin_mips_exchange_fcsr(...)\n")
    two = tmp_path / "b.ll"
    two.write_text("declare void @func_8021FCA4(...)\n")
    known = tmp_path / "known.sigs"
    known.write_text("")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("")
    out = tmp_path / "sigs.txt"
    subprocess.run([sys.executable, str(Path(build.HERE) / "sigs.py"), str(out), str(known), str(aliases),
                    str(one), str(two)], check=True, capture_output=True, text=True)
    rows = dict(line.split("\t", 1) for line in out.read_text().splitlines())
    assert rows == {"func_8021FCA4": "i32\t"}  # a value over none, no parameters known


def test_renamed_library_calls_share_a_signature(tmp_path):
    """A game's two callers of a renamed library import used different argument counts and failed to link."""
    import subprocess
    import sys

    from decompnet.port.wasm.build import HERE

    typed = tmp_path / "typed.ll"
    typed.write_text("declare double @libraryLog(double)\n"
                     "define double @typed(double %x) {\n"
                     "  %r = call double @libraryLog(double %x)\n  ret double %r\n}\n")
    loose = tmp_path / "loose.ll"
    loose.write_text("declare double @oldLog(...)\n"
                     "define double @loose(double %x) {\n"
                     "  %r = call double @oldLog()\n  ret double %r\n}\n")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("libraryLog log\noldLog log\n")
    known = tmp_path / "known.sigs"
    known.write_text("")
    sigs = tmp_path / "sigs.txt"
    subprocess.run([sys.executable, HERE / "sigs.py", sigs, known, aliases, typed, loose],
                   check=True, capture_output=True, text=True)

    for source in (typed, loose):
        placed = source.with_suffix(".be.ll")
        subprocess.run([sys.executable, HERE / "beir.py", source, placed, "--renames", aliases, "--signatures", sigs],
                       check=True, capture_output=True, text=True)
        ir = placed.read_text()
        assert "declare double @log(double)" in ir
        assert "call double @log(double " in ir
        assert "call double @log()" not in ir
        assert ("call double @log.port_thunk_" in ir) == (source == loose)


def test_renamed_strlen_uses_the_host_signature(tmp_path):
    """A legacy declaration of a renamed import must not change the ABI of the host's strlen."""
    import subprocess
    import sys

    from decompnet.port.wasm.build import HERE

    source = tmp_path / "caller.ll"
    source.write_text("declare i16 @string_length(ptr, i32, i32, i32)\n")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("string_length strlen\n")
    sigs = tmp_path / "sigs.txt"
    known = get("n64").port_kit.wasm / "libultra.sigs"
    subprocess.run([sys.executable, HERE / "sigs.py", sigs, known, aliases, source],
                   check=True, capture_output=True, text=True)
    assert "strlen\ti32\tptr" in sigs.read_text().splitlines()


def test_an_unprototyped_function_called_in_different_shapes_gets_one_signature(tmp_path):
    """A donor's `int gl_func_00000000();` (a placeholder for address 0) was called as (ptr) -> i64, (i64) -> void and
    () -> i32: wasm imports those as different functions and the link stopped (`function signature mismatch`). One
    signature is written for it; a function called one way keeps being called as each call site has it."""
    import subprocess
    import sys

    from decompnet.port.wasm.build import HERE

    source = tmp_path / "caller.ll"
    source.write_text(
        "declare i32 @gl_func_00000000(...)\ndeclare i32 @only_one_shape(...)\n"
        "define void @a() {\n  %1 = call i64 @gl_func_00000000(ptr noundef %0)\n"
        "  %2 = call i32 @only_one_shape(i32 noundef 1)\n  ret void\n}\n"
        "define void @b() {\n  call void @gl_func_00000000(i64 noundef %0)\n  %3 = call i32 @gl_func_00000000()\n"
        "  %4 = call i32 @only_one_shape(i32 noundef 2)\n  ret void\n}\n")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("")
    sigs = tmp_path / "sigs.txt"
    known = get("n64").port_kit.wasm / "libultra.sigs"
    subprocess.run([sys.executable, HERE / "sigs.py", sigs, known, aliases, source],
                   check=True, capture_output=True, text=True)
    rows = {row.split("\t")[0] for row in sigs.read_text().splitlines()}
    assert "gl_func_00000000" in rows and "only_one_shape" not in rows


def test_the_host_keeps_libultras_osSetIntMask_arity(tmp_path):
    """A game's header declared `osSetIntMask` with two parameters (the longest declaration wins among a game's own),
    so wasm2c's import took two and conflicted with the host's one: the host build failed for that game. libultra's
    prototype wins."""
    import subprocess
    import sys

    from decompnet.port.wasm.build import HERE

    source = tmp_path / "caller.ll"
    source.write_text("declare i32 @osSetIntMask(i32, ptr)\n")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("")
    sigs = tmp_path / "sigs.txt"
    known = get("n64").port_kit.wasm / "libultra.sigs"
    subprocess.run([sys.executable, HERE / "sigs.py", sigs, known, aliases, source],
                   check=True, capture_output=True, text=True)
    assert "osSetIntMask\ti32\ti32" in sigs.read_text().splitlines()


def test_a_games_declaration_of_a_host_function_in_another_shape_gives_way_to_the_hosts(tmp_path):
    """A game's header declared `s32 osSpTaskLoad(OSTask *)`; the host defines it as void, wasm2c imported the game's
    shape and host.c stopped on conflicting types. The host's own definition decides, and a declaration WebAssembly
    sees the same way keeps the game's spelling (a pointer stays one)."""
    import subprocess
    import sys

    from decompnet.port.wasm.build import HERE

    kit = tmp_path / "kit"
    kit.mkdir()
    (kit / "libultra.sigs").write_text("")
    (kit / "host.c").write_text(
        "void w2c_env_osSpTaskLoad(struct w2c_env *e, u32 task) { (void)e; (void)task; }\n"
        "u32 w2c_env_osAiGetLength(struct w2c_env *e, u32 queue) { (void)e; return queue; }\n"
        "void w2c_env_osViGetCurrentFramebuffer(struct w2c_env *e) { (void)e; }\n")
    source = tmp_path / "caller.ll"
    source.write_text("declare i32 @osSpTaskLoad(ptr)\ndeclare i32 @osAiGetLength(ptr)\ndeclare i32 @osViGetCurrentFramebuffer(...)\n")
    aliases = tmp_path / "renames.txt"
    aliases.write_text("")
    sigs = tmp_path / "sigs.txt"
    subprocess.run([sys.executable, HERE / "sigs.py", sigs, kit / "libultra.sigs", aliases, source],
                   check=True, capture_output=True, text=True)
    rows = sigs.read_text().splitlines()
    assert "osSpTaskLoad\tvoid\ti32" in rows
    assert "osAiGetLength\ti32\tptr" in rows
    assert "osViGetCurrentFramebuffer\tvoid\t" in rows  # declared with no prototype at all


def test_library_code_with_no_c_is_called_by_its_library_name(tmp_path):
    """A racing game's bzero kept its automatic name (`func_8003DDC0`): the host stubbed it to nothing. Library
    detection's name goes to the host, which answers bzero by name in any game; a name another file defines wins."""
    from decompnet.port.wasm.build import renames
    ll = tmp_path / "a.ll"
    ll.write_text("define void @caller() {\n}\ndeclare void @func_8003DDC0(ptr, i32)\ndeclare void @func_80001000()\n"
                  "define void @mine() {\n}\n")
    out = renames([ll], ["mine 0x80001000 func"], {"func_8003DDC0": "bzero", "caller": "osOther"})
    assert out == {"func_8003DDC0": "bzero", "func_80001000": "mine"}


def test_a_library_name_nothing_defines_is_not_given_to_a_function_with_no_c():
    """A bowling game's two copies of alSynNew (code with no C) were renamed to that library name, which nothing
    defined (no ultralib unit to know the build from): every call reached a stub ("not implemented, skipped") and
    the audio never started. Kept under their own names the calls run the functions' recompiled code."""
    from decompnet.port.wasm.build import reachable_library_names, renames

    names = {"func_8005E8A8": "alSynNew", "func_8006428": "alSynNew", "func_8003DDC0": "bzero",
             "func_80010000": "alFxNew", "func_80020000": "osContSetCh"}
    kept = reachable_library_names(names, {"alFxNew.c"}, {"bzero", "mine"})
    assert kept == {"func_8003DDC0": "bzero", "func_80010000": "alFxNew"}  # the host's; built from ultralib's C
    assert reachable_library_names(None, set(), set()) == {}
    assert callable(renames)


def test_stubs_read_every_host_file(tmp_path):
    """The host's functions are in host.c and in a game's own file (games/<sha1>.c): a stub for one defined in the
    second collided with it at link."""
    import subprocess
    import sys

    from decompnet.port.wasm import build
    h = tmp_path / "game.h"
    h.write_text("u32 w2c_env_osA(struct w2c_env*, u32);\nvoid w2c_env_func_80091920(struct w2c_env*, u32, u32);\n"
                 "void w2c_env_osB(struct w2c_env*);\n")
    (tmp_path / "host.c").write_text("u32 w2c_env_osA(struct w2c_env *e, u32 x) { return x; }\n")
    (tmp_path / "game.c").write_text("void w2c_env_func_80091920(struct w2c_env *e, u32 p, u32 n) {}\n")
    out = tmp_path / "stubs.c"
    subprocess.run([sys.executable, str(build.HERE / "stubs.py"), str(h), str(out), str(tmp_path / "host.c"),
                    str(tmp_path / "game.c")], check=True, capture_output=True)
    text = out.read_text()
    assert "w2c_env_osB(" in text and "w2c_env_osA(" not in text and "func_80091920" not in text


def test_an_old_name_for_a_function_with_no_c_goes_to_its_name_now(tmp_path):
    """A racing game's matched C called libultra's osCreateMesgQueue by its automatic name, func_80033A90. The build
    leaves libultra the host provides out, so no C defined it, and the call reached the host under the old name:
    stubbed, the game's threads never got their queue."""
    from decompnet.port.wasm.build import renames
    ll = tmp_path / "a.ll"
    ll.write_text("define void @caller() {\n}\ndeclare void @func_80033A90(ptr, ptr, i32)\n")
    assert renames([ll], ["osCreateMesgQueue 0x80033A90 func"]) == {"func_80033A90": "osCreateMesgQueue"}


def test_c_ido_takes_is_read_as_clang_reads_it():
    """An N64 game's matched C that IDO compiled: m2c's untyped declarations, a hex constant before a minus, and a
    part's header declaring a function it then defines static. 9 of its files stopped the WebAssembly build."""
    from decompnet.port.wasm.build import ido_c, static_prototypes
    text = ido_c("M2C_UNK Humvee_StopSound(arg0);  /* extern */\nvoid *f(arg0, arg1);\n"
                 "    return g(arg0);\nstruct B{char q[0x2be-0x174];};\ndouble d = 1e-5;\n")
    assert "M2C_UNK Humvee_StopSound();" in text and "void *f();" in text
    assert "return g(arg0);" in text  # a call stays a call
    assert "0x2be - 0x174" in text and "1e-5" in text
    header = static_prototypes("int Send (int Event);\nint other(void);\nstatic BOOL Send(int Event)\n{\n}\n")
    assert "static int Send (int Event);" in header and "\nint other(void);" in header


def test_the_build_leaves_debug_only_code_out():
    """zig cc defines _DEBUG at -O0, so libultra's debug heap code (`hp->count`) was compiled into the port."""
    from decompnet.port.wasm.build import IR_FLAGS
    assert "-U_DEBUG" in IR_FLAGS


def test_the_games_locals_start_at_zero_so_a_run_repeats():
    """A local read before it is set held whatever the console's stack had; the port zeroes it in every run."""
    from decompnet.port.wasm.build import IR_FLAGS
    assert "-ftrivial-auto-var-init=zero" in IR_FLAGS


def test_the_function_table_names_the_random_function_for_the_hosts_idle_stand_in():
    """The host draws one guRandom per retrace in place of the console's idle thread (host.c, idle_random): the table
    names it by the project's name for it, and gives 0 to a game that has none."""
    header = "/* export: 'guRandom' */\nu32 w2c_game_guRandom(w2c_game*);\n"
    assert "port_idle_random_address = 0x80002B50u" in function_table(header, ["guRandom 0x80002B50 func"])
    assert "port_idle_random_address = 0x00000000u" in function_table(header, ["other 0x80002B50 func"])
    host = (get("n64").port_kit.wasm / "host.c").read_text()
    assert "idle_random_draw();" in host and "idle_random_owe();" in host and "PORT_IDLE_RANDOM" in host


def test_a_guRandom_with_an_automatic_name_is_found_by_the_name_detection_gives_it():
    """A game whose guRandom still carries `func_<address>` (a signature match named it, nothing renamed it): the table
    and the browser host's variable use the address of the function detection names."""
    from decompnet.port.wasm.build import idle_random_address
    fixed = ["func_80002B50 0x80002B50 func", "other 0x80003000 func"]
    header = "/* export: 'func_80002B50' */\nu32 w2c_game_func_80002B50(w2c_game*);\n"
    assert idle_random_address(fixed, "func_80002B50") == 0x80002B50
    assert idle_random_address(fixed, "other") == 0x80003000
    assert idle_random_address(fixed) == 0 and idle_random_address(fixed, "missing") == 0
    assert "port_idle_random_address = 0x80002B50u" in function_table(header, fixed, "func_80002B50")
    assert "port_idle_random_address = 0x00000000u" in function_table(header, fixed)
    # the project's own name wins nothing over the detected one, and is the fallback
    assert idle_random_address(["guRandom 0x80001000 func", *fixed], None) == 0x80001000


def test_the_browser_build_draws_the_idle_random_number_too():
    """host.c draws in the browser build (through the page's table, as a thread's entry runs) and web.py gives it the
    game's address in a file of its own, since the browser build has no funcs.c."""
    host = (get("n64").port_kit.wasm / "host.c").read_text()
    web = (Path(__file__).parents[1] / "src" / "decompnet" / "port" / "wasm" / "web.py").read_text()
    draw = host[host.index("static void idle_random_draw(void) {"):]
    draw = draw[:draw.index("\n}\n")]
    assert "w2c_game_port_call1(&game, port_idle_random_address, 0)" in draw and "#ifdef PORT_WEB" in draw
    assert "idle_random_owe();" in host[host.index("static void retrace(void)"):][:600]
    assert "idle_random_draw();" in host[host.index("static void port_preempt(void) {"):][:120]
    assert "idle_random.c" in web and "port_idle_random_address" in web


def test_a_data_named_call_target_keeps_its_llvm_function_declaration():
    from decompnet.port.wasm.beir import pin
    text = """@callback = global ptr @D_80001200
@D_80002000 = external global i32

define i32 @update() {
  %v = call i32 @D_80001200(i32 1)
  ret i32 %v
}
declare i32 @D_80001200(i32)
"""
    result = pin(text, {'D_80001200': (0x80001200, 'data'), 'D_80002000': (0x80002000, 'data')}, set())
    assert 'declare i32 @D_80001200(i32)' in result
    assert 'call i32 @D_80001200(i32 1)' in result
    assert '@callback = global ptr inttoptr (i32 2147488256 to ptr)' in result
    assert '@D_80002000' not in result
    assert 'declare i32 inttoptr' not in result


def test_repeated_context_helpers_keep_each_callers_own_body_and_only_the_owner_is_public(tmp_path):
    from decompnet.port.wasm.build import context_functions
    first, second, owner = [tmp_path/f'{name}.ll' for name in ('first', 'second', 'helper')]
    first.write_text('define i32 @helper() {\n ret i32 1\n}\ndefine internal i32 @local() {\n ret i32 3\n}\n')
    second.write_text('define i32 @helper() {\n ret i32 2\n}\ndefine internal i32 @local() {\n ret i32 4\n}\n')
    private = context_functions([first, second])
    assert private[first]['helper'] != private[second]['helper']
    assert all('local' not in names for names in private.values())
    owner.write_text('define i32 @helper() {\n ret i32 5\n}\n')
    with_owner = context_functions([first, second, owner])
    assert owner not in with_owner and with_owner[first] == private[first]


def test_private_context_calls_keep_the_original_address_when_taken_as_a_pointer(tmp_path):
    import subprocess
    import sys

    from decompnet.port.wasm import build
    src, out, fixed = tmp_path/'in.ll', tmp_path/'out.ll', tmp_path/'fixed.txt'
    src.write_text('@callback = global ptr @helper\n'
                   'define i32 @helper() {\n ret i32 1\n}\n'
                   'define i32 @caller() {\n %v = call i32 @helper()\n ret i32 %v\n}\n')
    fixed.write_text('helper 0x80001200 func\n')
    subprocess.run([sys.executable,str(build.HERE/'beir.py'),str(src),str(out),'--fixed',str(fixed),
                    '--context-function','helper=port_context_first_helper'],check=True,capture_output=True,text=True)
    text=out.read_text()
    assert 'define i32 @port_context_first_helper(' in text
    assert '@port_context_first_helper(' in text and 'call i32 @helper(' not in text
    assert r'c"\80\00\12\00"' in text


def test_a_struct_returning_calls_argument_is_its_value():
    """`ptr dead_on_unwind writable sret(%struct.CQuatern_t) align 4 %24` (an N64 game's call through a pointer)
    was read with the attributes as its value, and its function couldn't be placed."""
    from decompnet.port.wasm.adapt import parse_arg
    assert parse_arg("ptr dead_on_unwind writable sret(%struct.CQuatern_t) align 4 %24")[1] == "%24"


def test_a_global_two_files_define_links_once():
    """A save can define one global in two files (each function matched with its own copy): the copies are weak, so
    wasm-ld keeps one instead of refusing the duplicate."""
    from decompnet.port.wasm.beir import Types, rewrite_global
    types = Types("")
    assert rewrite_global(types, "@seq = hidden global i32 0, align 4").startswith("@seq = weak hidden global")
    assert rewrite_global(types, "@s = internal global i32 0, align 4").startswith("@s = internal global")
    assert rewrite_global(types, "@e = external global i32, align 4") == "@e = external global i32, align 4"


def test_a_game_with_no_c_yet_builds_from_its_recompiled_c(tmp_path):
    """A racing game newly imported: none of its functions has C, so N64Recomp's C runs them all. The WebAssembly
    module still needs an object (wasm-ld: no input files) that keeps the stack pointer the host sets and imports
    from the host's environment, which wasm2c's instantiate then takes (host.c)."""
    from decompnet.port.wasm.build import EMPTY_UNIT
    repo = tmp_path / "game"
    (repo / "progress" / "src").mkdir(parents=True)
    (repo / "progress" / "decompdecomp.json").write_text(json.dumps({"layout": [], "symbols": []}))
    out = tmp_path / "build"
    chosen = gather(repo, out)
    assert list(chosen) == [EMPTY_UNIT]
    text = (out / "src" / EMPTY_UNIT).read_text()
    assert "char buffer[16];" in text and "osCreateThread(0, 0, 0, 0, 0, 0)" in text
    (repo / "progress" / "src" / "race_update.c").write_text("void race_update(void) {}\n")
    assert list(gather(repo, out)) == ["race_update.c"]  # the first matched function takes its place
    assert not (out / "src" / EMPTY_UNIT).exists()


def test_a_file_that_also_defines_a_left_out_function_is_left_out(tmp_path):
    """A packed shooter's _Printf was matched in its static helper's file too: leaving _Printf.c out still compiled
    _Printf there, with IDO's va_arg, and the build stopped."""
    repo, _ = save(tmp_path)
    src = repo / "progress" / "src"
    (src / "gl_func_0006E224.c").write_text("static void gl_func_0006E224(int x) {}\n"
                                            "int _Printf(int a) { gl_func_0006E224(a); return 0; }\n")
    (src / "_Printf.c").write_text("int _Printf(int a) { return 0; }\n")
    chosen = gather(repo, tmp_path / "build", {"_Printf.c"})
    assert "gl_func_0006E224.c" not in chosen and "_Printf.c" not in chosen
    assert "tokenize.c" in chosen


def test_every_automatic_data_name_says_its_address():
    """A packed shooter's sound bank was `RO_00628350 - D_00626DD0`: the build named only D_, B_ and func_ by their
    address, so the end was 0 and the DMA asked for -6 MB. The build's names are the app's (engine/common.py)."""
    from decompnet.app.engine.common import _AUTO_TOKEN
    from decompnet.port.wasm.beir import AUTO_DATA

    for name in ("RO_00628350", "D_00626DD0", "STR_80012340", "FLT_80012340", "DBL_80012340", "jtbl_80012340"):
        assert _AUTO_TOKEN.fullmatch(name) and re.fullmatch(rf"(?:{AUTO_DATA})_[0-9A-F]+", name), name


def test_an_endless_empty_loop_parks_its_thread():
    """A packed shooter's idle thread ended in `for (;;) {}` at priority 0: the host switches threads only at a
    call, so its scheduler, ready at 14, never ran and nothing was drawn."""
    from decompnet.port.wasm.build import ido_c

    for loop in ("for (;;) {}", "for(;;);", "while (1) { }", "while(1);"):
        out = ido_c(f"void idle(void) {{ start(); {loop} }}")
        assert "for (;;) port_idle_forever();" in out and out.startswith("void port_idle_forever(void);"), loop
    assert "again:\n    for (;;) port_idle_forever();" in ido_c("void idle(void) {\nagain:\n    goto again;\n}")
    assert ido_c("void f(void) {\nagain:\n    work(); goto again;\n}") == "void f(void) {\nagain:\n    work(); goto again;\n}"
    assert ido_c("void f(void) { for (;;) { work(); } }") == "void f(void) { for (;;) { work(); } }"


def test_a_bitfield_shares_its_unit_with_the_members_after_it():
    """libultra's Gsetcolor (`int cmd:8;` then three bytes and a word) is 8 bytes on the console: its bitfield closed
    in a word of its own made it 12, Gfx 16, and a packed shooter's text rectangles read padding as their texture
    coordinates. The struct keeps the console's size and the field its byte."""
    from decompnet.port.wasm.build import big_endian_bitfields

    text = ("typedef struct {\n  int cmd:8;\n  unsigned char pad;\n  unsigned char prim_min_level;\n"
            "  unsigned char prim_level;\n  unsigned long color;\n} Gsetcolor;")
    out = big_endian_bitfields(text)
    assert "  signed char cmd;" in out and ": 0;" not in out
    # a unit that closes the struct, or isn't whole bytes, is laid out in reverse as before
    assert "int : 0;" in big_endian_bitfields("struct s {\n  int a:8;\n};")
    # bits a member after them shares: the smallest unit that holds them, the struct as aligned as `int` makes it
    shared = big_endian_bitfields("struct s {\n  int a:3;\n  char b;\n};")
    assert "signed char a : 3;" in shared and "} __attribute__((aligned(4)));" in shared


def test_compatibility_stack_buffers_keep_eight_byte_alignment_for_rom_calls():
    from decompnet.port.wasm.beir import align_stack_objects

    ir = """  %hdr = alloca { i32, i32 }, align 4
  %buffer = alloca i8, i32 %size, align 1, !dbg !22
  %matrix = alloca [4 x i32], align 16
  %word = load i32, ptr %hdr, align 4
"""
    assert align_stack_objects(ir) == ir.replace("}, align 4", "}, align 8").replace("align 1,", "align 8,")


@pytest.mark.parametrize("body", [
    "do { work(); } while (1);",
    "do { work(); } /* keep this */ while (1);",
    "do work(); while (1);",
    "do do work(); while (1); while (1);",
])
def test_idle_rewrite_leaves_do_while_trailers_alone(body):
    from decompnet.port.wasm.build import ido_c

    assert ido_c(f"void f(void) {{ {body} }}") == f"void f(void) {{ {body} }}"
    mixed = ido_c(f"void f(void) {{ {body} while (1); }}")
    assert f"{body} for (;;) port_idle_forever();" in mixed


def test_bitfield_conversion_preserves_ordinary_lines_around_fields():
    from decompnet.port.wasm.build import big_endian_bitfields

    source = ('struct flags {\n' + '    int ordinary;\n' * 1000
              + '    u32 a:3;\n    u32 b:29;\n'
              + '    int after; // note: 4;\n};\n')
    result = big_endian_bitfields(source)
    assert result.count('    int ordinary;\n') == 1000
    assert result.index('u32 b : 29;') < result.index('u32 a : 3;')
    assert '    int after; // note: 4;\n' in result


def test_uncompilable_saved_c_uses_original_only_when_its_helpers_are_available(tmp_path):
    from decompnet.port.wasm.build import fallback_failed_sources

    repo = tmp_path / 'game'
    saved = repo / 'progress' / 'src'
    out = repo / 'port' / 'wasm' / 'build'
    saved.mkdir(parents=True)
    (out / 'src').mkdir(parents=True)
    (out / 'll').mkdir()
    failed = 'broken.c'
    original = saved / failed
    original.write_text('void broken(void) {}\n')
    (out / 'src' / failed).write_text('void broken(void) {}\nvoid helper(void) {}\n')
    good = saved / 'good.c'
    good.write_text('void good(void) {}\n')
    sources = {failed: original, 'good.c': good}
    fixed = ['broken 0x80001000 func', 'good 0x80002000 func']
    ll = out / 'll' / 'good.ll'
    ll.write_text('declare void @helper()\n')
    (out / 'll' / 'good.ll.key').write_text('key')
    errors = ['broken.c: compiler error']
    assert not fallback_failed_sources(errors, sources, repo, out, fixed)
    ll.write_text('define void @helper() {\n ret void\n}\n')
    assert fallback_failed_sources(errors, sources, repo, out, fixed) == {failed}
    assert not fallback_failed_sources(errors, {failed: out / 'src' / failed}, repo, out, fixed)
    assert not fallback_failed_sources(errors, sources, repo, out, ['broken 0x00001000 func'])


def test_loader_with_adjacent_stack_objects_uses_original_code():
    from pathlib import Path

    from decompnet.port.wasm.build import original_code

    host = Path(__file__).resolve().parents[1] / 'src/decompnet/consoles/n64/port_wasm'
    manifest = {'game': {'sha1': '79cd1166c365e5809dec9b62e6d40d6032d5db3a'}}
    assert original_code(host, manifest, ['loader 0x800018A8 func']) == {'loader.c'}


def test_a_void_function_that_branches_after_a_call_still_leaves_that_calls_result():
    """A heap allocator's wrapper was declared void: `t = alloc(...); if (t) align(t, ...); return;`. gcc leaves
    alloc's result (or align's) in $v0 and its callers took the block from it, but only a call right before `ret
    void` was forwarded, so the port gave 0 to every caller: a game's three buffers were null and its first graphics
    task had no display list."""
    from decompnet.port.wasm.adapt import V0, adapt
    from decompnet.port.wasm.beir import Types
    ir = ("declare i32 @alloc(i32)\ndeclare i32 @align(i32, i32)\n"
          "define void @wrapper(i32 %n) {\n"
          "  %1 = call i32 @alloc(i32 noundef %n) #2\n"
          "  %2 = icmp ne i32 %1, 0\n  br i1 %2, label %3, label %5\n"
          "3:\n  %4 = call i32 @align(i32 noundef %1, i32 noundef %n) #2\n  br label %5\n"
          "5:\n  ret void\n}\n"
          "define void @plain(ptr %p) {\n  store i32 1, ptr %p, align 4\n  ret void\n}\n"
          "define void @empty() {\n  ret void\n}\n"
          "define void @caller() {\n  %y = call i32 @wrapper(i32 noundef 1)\n  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})
    wrapper = out.split("define void @wrapper")[1].split("\n}")[0]
    lines = wrapper.splitlines()
    for call in ("%1 = call i32 @alloc", "%4 = call i32 @align"):
        at = next(i for i, line in enumerate(lines) if call in line)
        assert f"ptr {V0}" in lines[at + 1] or f"ptr {V0}" in lines[at + 2], call
    assert f"store i32 0, ptr {V0}" not in wrapper
    plain = out.split("define void @plain")[1].split("\n}")[0]
    assert f"store i32 0, ptr {V0}" in plain, "no call: 0 as before"
    empty = out.split("define void @empty")[1].split("\n}")[0]
    assert V0 not in empty, "an empty function (`jr $ra; nop`) leaves $v0 as its caller had it"


def test_a_call_by_a_name_the_project_changed_goes_to_the_function_there_now(tmp_path):
    """C that still calls a function by a name polishing renamed (a port-only source, a recompiled body) was linked to
    a logging stub: the recompiler's symbol table keeps the older name with its address, so the call goes to the
    function defined at that address now. A name that matches no address stays unresolved."""
    from decompnet.port.wasm.build import recompiler_names, renames

    (tmp_path / "syms.toml").write_text('[[section]]\nname = "main"\nrom = 0x1000\nvram = 0x80001000\nsize = 0x40\n\n'
                                        'functions = [\n    { name = "legacy_rotation_builder", vram = 0x80001000, size = 0x40 },\n]\n')
    assert recompiler_names(tmp_path) == {"legacy_rotation_builder": 0x80001000}
    assert recompiler_names(tmp_path / "missing") == {}
    ll = tmp_path / "a.ll"
    ll.write_text("define void @mat3FromEuler() {\n  ret void\n}\ndefine void @caller() {\n"
                  "  call void @legacy_rotation_builder()\n  call void @unknown_name()\n  ret void\n}\n"
                  "declare void @legacy_rotation_builder()\ndeclare void @unknown_name()\n")
    fixed = ["mat3FromEuler 0x80001000 func"]
    assert renames([ll], fixed, None, recompiler_names(tmp_path)) == {"legacy_rotation_builder": "mat3FromEuler"}
    assert renames([ll], fixed) == {}


def test_a_call_goes_to_the_projects_own_name_when_a_port_copy_shares_its_address(tmp_path):
    """A port-only copy kept under the automatic name beside the matched function the project names now defined two
    functions at one address, so a call by a data-style name was left a stub; the project's name wins."""
    from decompnet.port.wasm.build import renames

    ll = tmp_path / "a.ll"
    ll.write_text("define void @drawSprite() {\n  ret void\n}\ndefine void @func_8000A840() {\n  ret void\n}\n"
                  "define void @caller() {\n  call void @D_8000A840()\n  ret void\n}\ndeclare void @D_8000A840()\n")
    assert renames([ll], ["drawSprite 0x8000A840 func"]) == {"D_8000A840": "drawSprite"}


def test_next_arg_builtin_becomes_the_va_list_pointer():
    """gcc's __builtin_next_arg linked to a stub returning 0 (clang has none); it is the address va_start gives."""
    from decompnet.port.wasm.build import ido_c

    text = "int f(int a, int b, ...) { return ((int *)(((int)__builtin_next_arg(b) + 3) & ~3))[0]; }\n"
    out = ido_c(text)
    assert out.startswith("#define __builtin_next_arg(last)") and "__builtin_va_start" in out and out.endswith(text)
    assert ido_c("int g(void) { return 1; }\n") == "int g(void) { return 1; }\n"


def test_a_library_name_the_host_does_not_answer_is_not_provided():
    """Library detection names a function with no C by its library name (`alSynAllocFX`), and the build took every
    such name as provided by the host. The synthesizer's functions are the game's own code in the port ("native"), so
    ultralib's C for them was never built, the link stubbed them and the audio thread built a task from nothing: no
    graphics task for the whole run."""
    from decompnet.port.wasm.build import answered_names

    groups = {"osSetTimer": "replaced", "osSpTaskLoad": "glue", "alSynAllocFX": "native", "alSavePull": "native"}
    names = {"func_8011A000": "alSynAllocFX", "func_8011B000": "osSetTimer", "func_8011C000": "alSavePull",
             "func_8011D000": "osSpTaskLoad", "func_8011E000": "strlen"}
    assert answered_names(names, {"strlen"}, groups.get) == {"osSetTimer", "osSpTaskLoad", "strlen"}
    assert answered_names(None, set(), groups.get) == set()


def test_each_loop_of_wasm2cs_c_gets_a_safe_point(tmp_path):
    """A game's idle thread lowers its priority and spins on a flag in a loop that calls nothing; the scheduler the
    retrace woke outranks it and never ran, so nothing was drawn. wasm2c's `goto var_L<n>` is a loop's next round (a
    block's exit is var_B): the host switches threads at the poll before it."""
    from decompnet.port.wasm.build import loop_safe_points

    c = tmp_path / "game_0.c"
    c.write_text("  var_L0:\\n    if (x) {goto var_B1;}\\n    goto var_L0;\\n  var_B1:;\\n".replace("\\n", "\n"))
    other = tmp_path / "game.h"
    other.write_text("goto var_L9;\n")
    loop_safe_points(tmp_path)
    text = c.read_text()
    assert "{ port_loop_poll(); goto var_L0; }" in text and "goto var_B1;" in text and "port_loop_poll(); goto var_B" not in text
    assert text.startswith("void port_safe_point(void);") and other.read_text() == "goto var_L9;\n"


def test_stopping_a_game_kills_one_that_ignores_the_request(tmp_path):
    """A game stuck in its own loop kept running for an hour after Stop (terminate alone): the process is killed once
    the grace time passes."""
    import subprocess
    import sys

    from decompnet.port.wasm import play

    proc = subprocess.Popen([sys.executable, "-c",
                             "import signal,time,sys; signal.signal(signal.SIGTERM, signal.SIG_IGN); "
                             "print('ready', flush=True); time.sleep(60)"], stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "ready"  # the handler is installed
    play.end(proc, grace=0.5)
    assert proc.poll() is not None


def test_a_matched_function_the_host_provides_is_called_by_its_library_name():
    """A battle game's matched osRecvMesg kept the automatic name func_8004DE70: the build left its C out, but the
    recompiled code still ran a recompiled copy of the game's own body against kernel routines the host doesn't have
    (every worker thread ended at once). The names the host answers are the ones to route to it; the game's own
    library C (the synthesizer) stays the game's."""
    from types import SimpleNamespace

    from decompnet.port.wasm import play

    kit = get("n64").port_kit
    assert play.host_provides(kit, ["osRecvMesg"])
    assert play.host_provides(kit, ["osCreateThread"])
    assert not play.host_provides(kit, ["alSynAllocFX"])
    # the port's "glue" group is every os* name, but the host defines only some: a matched osPiRawStartDma sent to a
    # name the host lacks ran as a stub and a snowboarding game's file reader looped for ever
    assert not play.host_provides(kit, ["osPiRawStartDma"]) and not play.host_provides(kit, ["osPiRawReadIo"])
    assert play.host_provides(kit, ["osVirtualToPhysical"]) and play.host_provides(kit, ["__osSiRawStartDma"])
    assert not play.host_provides(kit, [])
    assert not play.host_provides(None, ["osRecvMesg"])
    assert not play.host_provides(SimpleNamespace(sdk_group=lambda name: None), ["osRecvMesg"])


def test_a_call_through_a_pointer_passes_the_argument_registers_it_was_not_given():
    """A game's heap wrappers are drafts shaped `void f(void) { vtable->init(); }`: on MIPS $a0-$a3 pass straight
    through to the target. The call through the pointer named no arguments, so the host called a target that
    declares two with whatever its machine registers held, and the allocator started from garbage (bogus blocks, bogus
    DMA destinations). The call passes four words: the caller's own arguments, then the register words."""
    from decompnet.port.wasm.adapt import REGS, adapt
    from decompnet.port.wasm.beir import Types
    ir = ("define void @wrapper() {\n  %1 = load ptr, ptr @table, align 4\n"
          "  %2 = call i32 %1()\n  ret void\n}\n"
          "define void @own(i32 %a, ptr %b) {\n  %1 = load ptr, ptr @table, align 4\n"
          "  %2 = call i32 %1(i32 noundef %a)\n  ret void\n}\n"
          "define void @full(i32 %a) {\n  %1 = load ptr, ptr @table, align 4\n"
          "  %2 = call i32 %1(i32 %a, i32 %a, i32 %a, i32 %a)\n  ret void\n}\n"
          "define void @floats(float %f) {\n  %1 = load ptr, ptr @table, align 4\n"
          "  %2 = call i32 %1(float %f)\n  ret void\n}\n")
    out = adapt(ir, [], Types(ir), {})

    def body(name):
        return out.split(f"define void @{name}")[1].split("\n}")[0]
    call = next(line for line in body("wrapper").splitlines() if "call i32 %1(" in line)
    assert call.count("i32 %port_ia") == 4  # all four from the register words
    for i in range(4):
        assert f"inttoptr (i32 {REGS + 4 * i} to ptr)" in body("wrapper")
    own = next(line for line in body("own").splitlines() if "call i32 %1(" in line)
    arguments = own.split("%1(")[1].rstrip(")")
    assert arguments.startswith("i32 noundef %a, i32 ") and arguments.count(", ") == 3  # its own, then three more
    assert "ptrtoint ptr %b" in body("own")  # the second is the caller's own pointer parameter
    assert body("full").count("%port_ia") == 0 and "call i32 %1(i32 %a, i32 %a, i32 %a, i32 %a)" in body("full")
    assert "call i32 %1(float %f)" in body("floats")  # a float argument is left as it is


def test_routines_sharing_one_body_are_called_by_the_name_the_host_answers(monkeypatch):
    """osViGetCurrentFramebuffer and osViGetNextFramebuffer are the same 64 bytes in libultra 2.0I-2.0L, so detection
    refuses to name either (`ambiguous`). A fighting game's main thread then ran its own copy against the VI state
    only the host keeps, and spun for the buffer it had handed over: 0 graphics tasks. When the host answers a
    candidate, a call goes to it."""
    import contextlib
    from types import SimpleNamespace

    from decompnet.app import sdk_identity
    from decompnet.port import identities
    from decompnet.port.wasm import play

    rows = [{"id": 1, "name": "func_8003B550", "status": "open", "meta": "{}"},
            {"id": 2, "name": "func_80000100", "status": "open", "meta": "{}"}]
    store = SimpleNamespace(all=lambda *a, **k: rows)
    net = SimpleNamespace(progress=SimpleNamespace(view=contextlib.nullcontext), _project=lambda slug: {"id": 7},
                          sdk_functions=lambda proj: {}, project_store=lambda pid: store,
                          console=lambda proj: SimpleNamespace(port_kit=get("n64").port_kit))
    monkeypatch.setattr(sdk_identity, "identify", lambda *a, **k: {})
    monkeypatch.setattr(identities, "confirmed", lambda *a, **k: {})
    monkeypatch.setattr(sdk_identity, "ambiguous", lambda *a, **k: {
        1: {"names": ["osViGetCurrentFramebuffer", "osViGetNextFramebuffer"]},
        2: {"names": ["osMadeUpA", "osMadeUpB"]}})  # (no name the host answers: left alone)
    assert play.library_names(net, "game") == {"func_8003B550": "osViGetCurrentFramebuffer"}


def test_a_module_with_no_host_imports_builds_the_host_without_import_state():
    """A game whose C calls nothing the host provides gets `wasm2c_game_instantiate(w2c_game*)` with no import
    state; the host's two-argument call stopped the build for a game that otherwise ran (224 graphics tasks)."""
    from decompnet.port.wasm import build

    assert build.host_import_flags("void wasm2c_game_instantiate(w2c_game*);") == ["-DPORT_WASM_NO_IMPORTS=1"]
    assert build.host_import_flags("void wasm2c_game_instantiate(w2c_game *);\n") == ["-DPORT_WASM_NO_IMPORTS=1"]
    assert build.host_import_flags("void wasm2c_game_instantiate(w2c_game*, struct w2c_env*);") == []
    host = (get("n64").port_kit.wasm / "host.c").read_text(encoding="utf-8")
    assert "#ifdef PORT_WASM_NO_IMPORTS" in host and "wasm2c_game_instantiate(&game);" in host


def test_original_code_functions_are_left_to_the_interpreter_not_left_out_of_it():
    """The functions a game's .original file names are left out of the C so the original code runs; the interpreter is what runs
    it where N64Recomp doesn't. They were counted among the names the interpreter skips, so a build without a recompiler
    (the browser export) stubbed them to nothing."""
    from decompnet.port.wasm.build import interpreter_left_out

    left = interpreter_left_out({"osCreateThread.c"}, {"bzero.c", "applyPackedRotation.c"}, {"applyPackedRotation.c"})
    assert left == {"osCreateThread", "bzero"}


def test_a_call_by_another_spelling_of_a_defined_name_goes_to_it(tmp_path):
    """With no recompiler's symbol table to look an older name up in (the browser export, the command-line build), a call by
    `mat3x3_from_euler` to the function polishing renamed `mat3x3FromEuler` was a stub. The one defined function with the same
    name, case and underscores aside, is the match; two candidates, or a short name, are not."""
    from decompnet.port.wasm.build import renames

    ll = tmp_path / "a.ll"
    ll.write_text("define void @mat3x3FromEuler() {\n  ret void\n}\ndefine void @fooBar() {\n  ret void\n}\n"
                  "define void @foo_Bar2() {\n  ret void\n}\n"
                  "define void @caller() {\n  call void @mat3x3_from_euler()\n  call void @mat3x3_from_euler_x()\n  ret void\n}\n"
                  "declare void @mat3x3_from_euler()\ndeclare void @mat3x3_from_euler_x()\n")
    assert renames([ll], ["mat3x3FromEuler 0x80001000 func"]) == {"mat3x3_from_euler": "mat3x3FromEuler"}
    two = tmp_path / "b.ll"
    two.write_text("define void @fooBarBaz() {\n  ret void\n}\ndefine void @foo_bar_baz() {\n  ret void\n}\n"
                   "declare void @FOO_BAR_BAZ()\n")
    assert renames([two], []) == {}


def test_a_function_whose_c_returns_nothing_but_whose_caller_uses_a_result_is_found(tmp_path):
    """A machine draft of a function that returns a pointer in $v0 can be declared void and still match its bytes;
    in WebAssembly its callers' result is then nothing, and a file open took its error branch at once (a golf game
    never read its cartridge). The build records those callees (calls.json's void-result) and builds again without
    their C, so the original's own code returns the pointer."""
    from decompnet.port.wasm.build import void_result_callees

    calls = tmp_path / "calls.json"
    calls.write_text(json.dumps({
        "func_80094C24": [{"callee": "func_80092B44", "caller": "func_80094C24", "kind": "void-result"},
                          {"callee": "func_80092B44", "caller": "func_80094C24", "kind": "extra-arguments",
                           "declared": 0, "passed": 2}],
        "func_80001000": [{"callee": "func_80002000", "caller": "func_80001000", "kind": "missing-arguments"}]}))
    assert void_result_callees(calls) == {"func_80092B44"}
    assert void_result_callees(tmp_path / "none.json") == set()


def test_functions_that_compile_but_cannot_be_placed_run_as_original_code(tmp_path, monkeypatch):
    """A file the bitfield rewrite used to break (its layout asserts failed) fell back to the original's code; once its
    structs were right it compiled and the LLVM backend then refused to place it, which failed the whole build. A
    function that can't be placed is left out of the next attempt, as one clang rejects is."""
    from contextlib import nullcontext

    from decompnet.app import recompile
    from decompnet.port.wasm import build

    monkeypatch.setattr(recompile, "build_turn", lambda *a, **k: nullcontext())
    calls = []

    def fake_build(repo, **kwargs):
        calls.append(set(kwargs["leave_out"]))
        if len(calls) == 1:
            raise build._PlaceFallback("1 functions couldn't be placed", {"func_8026F8E8"})
        return tmp_path / "port" / "wasm" / "build" / "game"
    monkeypatch.setattr(build, "_build", fake_build)
    logged = []
    build.build(tmp_path, log=logged.append)
    assert len(calls) == 2 and "func_8026F8E8.c" in calls[1] and not calls[0]
    assert any("can't be placed run as the original's code" in line for line in logged)
    # the same function failing again is an error, not a loop
    monkeypatch.setattr(build, "_build", lambda repo, **k: (_ for _ in ()).throw(
        build._PlaceFallback("couldn't be placed", {"func_8026F8E8"})))
    import pytest
    with pytest.raises(Exception, match="couldn't be placed"):
        build.build(tmp_path, log=logged.append)


def test_the_byte_order_build_gets_a_folder_of_its_own(tmp_path, monkeypatch):
    """Check byte order builds the instrumented port apart from Play's, so neither undoes the other's objects."""
    from contextlib import nullcontext

    from decompnet.app import recompile
    from decompnet.port.wasm import build

    monkeypatch.setattr(recompile, "build_turn", lambda *a, **k: nullcontext())
    turns, seen = [], []
    monkeypatch.setattr(recompile, "build_turn", lambda folder, *a, **k: turns.append(folder) or nullcontext())
    monkeypatch.setattr(build, "_build", lambda repo, **k: seen.append(k["byte_order"]) or tmp_path / "game")
    build.build(tmp_path, log=lambda *_: None)
    build.build(tmp_path, log=lambda *_: None, byte_order=True)
    assert seen == [False, True]
    assert [t.name for t in turns] == ["build", build.BYTE_ORDER_FOLDER]


def test_n64_host_exposes_cooperative_fiber_primitives():
    host = Path(get("n64").port_kit.wasm)
    host_c = (host / "host.c").read_text(encoding="utf-8")
    sigs = (host / "libultra.sigs").read_text(encoding="utf-8")
    assert "void w2c_env_port_fiber_swap(" in host_c
    assert "void w2c_env_port_fiber_reset(" in host_c
    assert "port_fiber_swap\tvoid\tptr, ptr, ptr" in sigs
    assert "port_fiber_reset\tvoid\tptr" in sigs


def test_auto_fiber_swapcontext_detection_and_shim(tmp_path):
    import struct

    from decompnet.port.wasm import fibers

    # MIPS swapcontext($a0=to, $a1=from): saves $ra,$sp,$fp,$s0,$s1 into $a1 and restores from $a0
    words = [
        0xACBF0000,  # sw $ra, 0x0($a1)
        0xACBD0004,  # sw $sp, 0x4($a1)
        0xACBE0008,  # sw $fp, 0x8($a1)
        0xACB00010,  # sw $s0, 0x10($a1)
        0xACB10014,  # sw $s1, 0x14($a1)
        0x8C9F0000,  # lw $ra, 0x0($a0)
        0x8C9D0004,  # lw $sp, 0x4($a0)
        0x8C9E0008,  # lw $fp, 0x8($a0)
        0x8C900010,  # lw $s0, 0x10($a0)
        0x8C910014,  # lw $s1, 0x14($a0)
        0x03E00008,  # jr $ra
        0x00000000,  # nop
    ]
    spec = fibers.detect_swapcontext(words)
    assert spec == {"to_arg": 0, "from_arg": 1, "ra_offset": 0, "sp_offset": 4}

    # Normal leaf function saving to $sp must NOT match
    normal = [0xAFBF0000, 0xAFB00004, 0x8FBF0000, 0x8FB00004, 0x03E00008, 0] * 2
    assert fibers.detect_swapcontext(normal) is None

    # End-to-end apply() detects both the assembly switch and its thin C wrapper, preserving manual overrides
    repo = tmp_path / "repo"
    out = tmp_path / "out"
    (repo / "progress" / "src").mkdir(parents=True)
    (repo / "port" / "wasm" / "src").mkdir(parents=True)
    (out / "src").mkdir(parents=True)
    wrapper_src = repo / "progress" / "src" / "saveTaskContext.c"
    wrapper_src.write_text("void saveTaskContext(void) { saveRegistersToBuffer(); }\n", encoding="utf-8")
    caller_src = out / "src" / "tick.c"
    caller_src.write_text("void tick(void *a, void *b) { saveTaskContext(a, b, 2); }\n", encoding="utf-8")
    sources = {"saveTaskContext.c": wrapper_src, "tick.c": caller_src}

    image = b"\0" * 0x100 + struct.pack(f">{len(words)}I", *words)
    manifest = {"layout": [{"name": "saveRegistersToBuffer", "vram": 0x80028600, "size": len(words) * 4}]}
    code_offsets = {"offsets": {"saveRegistersToBuffer": 0x100}}
    bridged = fibers.apply(repo, out, sources, manifest, image, code_offsets, log=lambda *_: None)
    assert set(bridged) == {"saveRegistersToBuffer", "saveTaskContext"}
    shim = (out / "src" / "saveTaskContext.c").read_text(encoding="utf-8")
    assert "void saveTaskContext(void *arg0, void *arg1, int arg2)" in shim
    assert "port_fiber_swap(arg0, arg1, (void *)0);" in shim

    # A manual override in port/wasm/src/ is never replaced
    manual = repo / "port" / "wasm" / "src" / "saveTaskContext.c"
    manual.write_text("/* custom */\n", encoding="utf-8")
    sources2 = {"saveTaskContext.c": manual}
    bridged2 = fibers.apply(repo, out, sources2, manifest, image, code_offsets, log=lambda *_: None)
    assert bridged2 == ["saveRegistersToBuffer"]
    assert sources2["saveTaskContext.c"] == manual


def test_play_library_leaves_out_ambiguous_host_provided_routines(monkeypatch):
    """osViGetCurrentFramebuffer and osViGetNextFramebuffer share one byte signature in libultra 2.0I-2.0L, so
    sdk_identity reports them via ambiguous(). play.library() must leave them out (matching play.library_names())
    so a renamed matched copy isn't compiled over the host's VI framebuffer."""
    from contextlib import nullcontext
    from types import SimpleNamespace

    from decompnet.app import sdk_identity
    from decompnet.port import identities
    from decompnet.port.wasm import play

    rows = [
        {"id": 1, "name": "getActiveViFramebuffer"},
        {"id": 2, "name": "someSynthHelper"},
    ]
    fake_store = SimpleNamespace(all=lambda *a, **k: rows)
    fake_net = SimpleNamespace(
        progress=SimpleNamespace(view=nullcontext),
        _project=lambda slug: {"id": 1, "slug": slug},
        console=lambda proj: get("n64"),
        sdk_functions=lambda proj: [],
        project_store=lambda pid: fake_store,
    )
    monkeypatch.setattr(sdk_identity, "identify", lambda *a, **k: {})
    monkeypatch.setattr(identities, "confirmed", lambda *a, **k: {})
    monkeypatch.setattr(
        sdk_identity,
        "ambiguous",
        lambda *a, **k: {
            1: {"names": ["osViGetCurrentFramebuffer", "osViGetNextFramebuffer"]},
            2: {"names": ["alSynAllocFX", "alSynFreeFX"]},
        },
    )
    left_out = play.library(fake_net, "game", log=lambda *_: None)
    assert "getActiveViFramebuffer.c" in left_out
    assert "someSynthHelper.c" not in left_out


def test_n64_host_vtime_advances_on_busy_poll_loops():
    host = Path(get("n64").port_kit.wasm)
    host_c = (host / "host.c").read_text(encoding="utf-8")
    assert "vtime_spins++" in host_c
    assert "busypoll" in host_c
