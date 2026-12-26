"""Editing a dtk-template project's file layout like a contributor: splits.txt round trips, configure.py gets new
files in the right library with the settings its neighbours use, or a new library made like a sibling module's."""

import struct

from decompnet.forks import dtksplits

SPLITS = """Sections:
\t.text       type:code align:4
\t.rodata     type:rodata align:32
\t.data       type:data align:8

REL/m656DLL/prolog.c:
\t.text       start:0x00000000 end:0x000000A0

REL/m656DLL/game.c:
\t.text       start:0x000000A0 end:0x0000961C
\t.rodata     start:0x00000000 end:0x00000220
\t.data       start:0x00000000 end:0x000006CA
"""

CONFIGURE = '''\
def Rel(lib_name, objects):
    return {"lib": lib_name, "mw_version": "GC/1.3.2", "objects": objects}


config.libs = [
    {
        "lib": "Runtime.PPCEABI.H",
        "objects": [
            Object(Matching, "Runtime.PPCEABI.H/__va_arg.c"),
            Object(NonMatching, "Runtime.PPCEABI.H/ptmf.c"),
        ],
    },
    Rel(
        "m656DLL",
        objects={
            Object(Matching, "REL/m656DLL/prolog.c", extra_cflags=["-pooldata off"]),
            Object(
                NonMatching,
                "REL/m656DLL/game.c",
                extra_cflags=["-pooldata off"],
            ),
            Object(Matching, "REL/m656DLL/runtime.c", extra_cflags=["-DRUNTIME=1", "-pooldata off"]),
        },
    ),
]
'''


def test_splits_round_trip_and_owner():
    sp = dtksplits.Splits.parse(SPLITS)
    assert sp.render() == SPLITS
    assert [f.name for f in sp.files] == ["REL/m656DLL/prolog.c", "REL/m656DLL/game.c"]
    assert sp.owner(".text", 0x100).name == "REL/m656DLL/game.c" and sp.owner(".rodata", 0x300) is None


def test_libraries_and_their_files():
    libs = dtksplits.libs(CONFIGURE)
    assert [lib.name for lib in libs] == ["Runtime.PPCEABI.H", "m656DLL"]
    assert [p for p, _, _ in libs[1].objects] == ["REL/m656DLL/prolog.c", "REL/m656DLL/game.c", "REL/m656DLL/runtime.c"]


def test_a_new_file_goes_next_to_its_neighbours_with_their_settings():
    text = dtksplits.add_objects(CONFIGURE, "m656DLL", ["REL/m656DLL/text_00001000.c"])
    assert 'Object(NonMatching, "REL/m656DLL/text_00001000.c", extra_cflags=["-pooldata off"])' in text
    assert "RUNTIME=1\", \"-pooldata off\"]),\n            Object(NonMatching" in text
    assert dtksplits.add_objects(text, "m656DLL", ["REL/m656DLL/text_00001000.c"]) == text  # listed already
    compile(text, "configure.py", "exec")


def test_a_module_without_a_library_gets_one_like_its_sibling():
    text = dtksplits.add_objects(CONFIGURE, "m657DLL", ["REL/m657DLL/text_00000000.cpp"])
    libs = dtksplits.libs(text)
    assert [lib.name for lib in libs] == ["Runtime.PPCEABI.H", "m656DLL", "m657DLL"]
    assert [p for p, _, _ in libs[2].objects] == ["REL/m657DLL/text_00000000.cpp"]
    assert 'Rel(\n        "m657DLL",\n        objects={\n            Object(NonMatching, "REL/m657DLL/text_00000000.cpp", ' \
           'extra_cflags=["-pooldata off"]),\n        },\n    ),' in text
    compile(text, "configure.py", "exec")


def test_a_program_with_two_sections_of_one_name_gets_unique_names(tmp_path):
    """Mario Kart: Double Dash!! has a section of its own (.BINARY, archives) before .rodata. dtk names both .rodata,
    writes that into splits.txt and then can't read it back ("Multiple sections with name .rodata"). The extra one
    gets a name of its own (letters and digits: dtk reads no other section names in symbols.txt), the usual name
    stays on the section where the standard layout has it, and dtk analyses the program again (its symbols start over)."""
    from decompnet.consoles.gc_wii.scratch import _unique_sections

    config = tmp_path / "config" / "GM4P01"
    config.mkdir(parents=True)
    (config / "splits.txt").write_text(
        "Sections:\n\t.init       type:code align:4\n\t.ctors      type:rodata align:32\n\t.rodata     type:rodata align:32\n"
        "\t.rodata     type:rodata align:8\n\t.data       type:data align:16\n\nauto_00_80003100_init.s:\n"
        "\t.init       start:0x80003100 end:0x80003154\n", encoding="utf-8")
    (config / "symbols.txt").write_text("lbl_802D8AA0 = .rodata:0x802D8AA0; // type:object size:0x5413A\n", encoding="utf-8")
    assert _unique_sections(tmp_path, "GM4P01") == [".rodata2"]
    assert (config / "splits.txt").read_text(encoding="utf-8") == (
        "Sections:\n\t.init       type:code align:4\n\t.ctors      type:rodata align:32\n\t.rodata2    type:rodata align:32\n"
        "\t.rodata     type:rodata align:8\n\t.data       type:data align:16\n")
    assert not (config / "symbols.txt").exists()
    assert _unique_sections(tmp_path, "GM4P01") == []  # nothing left to rename


def test_hand_written_code_gets_a_function_hint(tmp_path):
    """Mario Kart Wii's copy routine has branch targets dtk takes for a function inside a function ("Overlapping
    functions"): the first is declared to end where the second starts, and the analysis runs again."""
    from decompnet.consoles.gc_wii.scratch import _overlap_hint

    (tmp_path / "config" / "RMCP01").mkdir(parents=True)
    tail = ("Failed: While loading object 'main.dol'\n\nCaused by:\n"
            "    Overlapping functions 3:0x800E9D34-3:0x800E9DA0 -> 3:0x800E9D44\nninja: error")
    assert _overlap_hint(tmp_path, "RMCP01", tail) == "0x800E9D34"
    assert (tmp_path / "config" / "RMCP01" / "symbols.txt").read_text() == \
        "fn_800E9D34 = .text:0x800E9D34; // type:function size:0x10\n"
    assert _overlap_hint(tmp_path, "RMCP01", tail) is None  # said once: no loop
    assert _overlap_hint(tmp_path, "RMCP01", "some other failure") is None


def test_a_link_failure_tries_the_next_newer_linker(monkeypatch, tmp_path):
    from decompnet.consoles.gc_wii import scratch as scratch_dtk

    for v in ("GC/1.3.2", "GC/2.7"):  # 2.6 isn't installed here: skipped
        (tmp_path / v).mkdir(parents=True)
        (tmp_path / v / "mwldeppc.exe").write_bytes(b"")
    monkeypatch.setattr(scratch_dtk.toolchains, "path", lambda tid: tmp_path)
    crash = "### mwldeppc.exe Linker Error:\n#   internal linker error: File: 'ELF_PPC_EABI.c' Line: 2687."
    assert scratch_dtk._next_linker("GC/1.3.2", crash) == "GC/2.7"
    assert scratch_dtk._next_linker("GC/2.7", crash) is None  # nothing newer installed
    assert scratch_dtk._next_linker("GC/1.3.2", "### mwldeppc.exe Linker Error:\n#   undefined: __start") is None  # not a crash
    assert scratch_dtk._next_linker("GC/1.3.2", "build/GZ2E01/main.dol: \x1b[31mFAILED\x1b[39m") == "GC/2.7"  # links, other bytes
    assert scratch_dtk.comment_version("GC/2.7") == 11


def test_hand_written_code_cut_in_two_becomes_one_function(tmp_path):
    """dtk's first analysis of Mario Kart Wii cuts DWCi_Np_CPUCopyFast (0x800E941C, 0x984 bytes) in two and then can't
    read that back ("Overlapping functions 0x800E9D34-0x800E9DA0 -> 0x800E9D44"): the two become one function again,
    as in the community's project, and dtk analyses the whole game."""
    from decompnet.consoles.gc_wii.scratch import _overlap_hint

    (tmp_path / "config" / "RMCP01").mkdir(parents=True)
    path = tmp_path / "config" / "RMCP01" / "symbols.txt"
    path.write_text("fn_800E9414 = .text:0x800E9414; // type:function size:0x8\n"
                    "fn_800E941C = .text:0x800E941C; // type:function size:0x918\n"
                    "fn_800E9D34 = .text:0x800E9D34; // type:function size:0x6C\n"
                    "fn_800E9DA0 = .text:0x800E9DA0; // type:function size:0x48\n", encoding="utf-8")
    tail = ("Failed: While loading object 'main.dol'\n\nCaused by:\n"
            "    Overlapping functions 3:0x800E9D34-3:0x800E9DA0 -> 3:0x800E9D44")
    assert _overlap_hint(tmp_path, "RMCP01", tail) == "0x800E941C"
    assert path.read_text(encoding="utf-8").splitlines() == [
        "fn_800E9414 = .text:0x800E9414; // type:function size:0x8",
        "fn_800E941C = .text:0x800E941C; // type:function size:0x984",
        "fn_800E9DA0 = .text:0x800E9DA0; // type:function size:0x48"]


def test_a_function_dtk_stops_short_of_is_declared_from_the_exception_table(tmp_path, monkeypatch):
    """RoadKill has zeroed words inside a real function at 0x8004C13C: dtk's analysis ends it there, then finds no
    function for the exception table's entry ("Failed to find function symbol"). The function is declared with the
    table's size, and the analysis runs again."""
    import struct

    from decompnet.consoles.gc_wii import scratch as scratch_dtk

    text, index = 0x80004000, 0x80008000
    entries = struct.pack(">6I", 0x8004C000, 0x13C, 0x80007000, 0x8004C13C, 0x128, 0x80007008)
    dol = bytearray(0x100)
    struct.pack_into(">II", dol, 0, 0x100, 0x100 + 0x10)  # offsets: text section 0, data section 0 (index 7)
    struct.pack_into(">I", dol, 7 * 4, 0x110)
    struct.pack_into(">I", dol, 72, text)
    struct.pack_into(">I", dol, 72 + 7 * 4, index)
    struct.pack_into(">I", dol, 144, 0x10)
    struct.pack_into(">I", dol, 144 + 7 * 4, len(entries))
    dol += bytes(0x10) + entries
    monkeypatch.setattr(scratch_dtk, "_dtk_sections", lambda _: [(".text", 0x80004000, 0x50000),
                                                                  ("extabindex", index, len(entries))])
    (tmp_path / "config" / "GOCE5D").mkdir(parents=True)
    path = tmp_path / "config" / "GOCE5D" / "symbols.txt"
    path.write_text("lbl_8004C13C = .text:0x8004C13C; // type:label\n", encoding="utf-8")
    tail = ("Failed: While processing object 'main.dol' (module ID 0)\n\nCaused by:\n"
            "    Failed to find function symbol @ 3:0x8004C13C\nninja: error: rebuilding 'build.ninja': subcommand failed")
    assert scratch_dtk._declare_function(tmp_path, "GOCE5D", bytes(dol), tail) == ("0x8004C13C", 0x128)
    assert path.read_text(encoding="utf-8") == "fn_8004C13C = .text:0x8004C13C; // type:function size:0x128\n"
    assert scratch_dtk._declare_function(tmp_path, "GOCE5D", bytes(dol), tail) is None  # said once: no loop
    assert scratch_dtk._declare_function(tmp_path, "GOCE5D", bytes(dol), tail.replace("13C", "200")) is None  # not in the table


def _rel(module_id: int, imports: list[int]) -> bytes:
    """A minimal REL header (version 3, one section) with an import table naming `imports`."""
    imp = b"".join(struct.pack(">II", i, 0) for i in imports)
    head = struct.pack(">IIIIIIIIIIII", module_id, 0, 0, 1, 0x48, 0, 0, 3, 0, 0, 0x50, len(imp))
    return head.ljust(0x50, b"\0") + imp


def test_modules_that_need_a_module_the_disc_keeps_compressed_are_left_out_at_once(tmp_path):
    """#20: Sonic Adventure DX's event modules all import from a module the disc keeps compressed (SaCompGC), so
    decomp-toolkit stopped on one after another ("Failed to locate module 1") and the import gave up after 40
    analyses. Every module that needs the missing one goes in one step; the others stay."""
    from decompnet.consoles.gc_wii import scratch as scratch_dtk

    gid, base = "GXSP8P", tmp_path / "orig" / "GXSP8P"
    (base / "files").mkdir(parents=True)
    for name, imports in (("ev000b", [0, 1]), ("ev000c", [0, 1, 7]), ("adv00", [0])):
        (base / "files" / f"{name}.rel").write_bytes(_rel(9, imports))
    assert scratch_dtk.rel_imports(_rel(9, [0, 1])) == {0, 1}
    assert scratch_dtk.is_compressed_rel(b"\0" * 8 + b"SaCompGC" + b"\0" * 64)
    cfg = tmp_path / "config" / gid / "config.yml"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(f"object_base: orig/{gid}\nobject: sys/main.dol\nmodules:\n" + "".join(
        f"- object: files/{n}.rel\n  hash: 00\n  splits: config/{gid}/rels/{n}/splits.txt\n" for n in ("ev000b", "adv00", "ev000c")))
    tail = "Failed: Creating relocations for module ev000b\n\nCaused by:\n    Failed to locate module 1\n"
    assert scratch_dtk._drop_module(tmp_path, gid, tail) == ["ev000b", "ev000c"]
    text = cfg.read_text()
    assert "\n- object: files/adv00.rel" in text and "\n- object: files/ev000b.rel" not in text and "# - object: files/ev000c.rel" in text


def _ppc_elf(section_name: str, size: int, func: tuple[str, int] | None = None) -> bytes:
    """A minimal big-endian PowerPC ELF object with one code section of `size` bytes (and an optional STT_FUNC symbol)."""
    ehdr_bytes, shdr_bytes = 52, 40
    shnames = b"\0" + section_name.encode() + b"\0.shstrtab\0" + (b".strtab\0.symtab\0" if func else b"")
    data = bytes(size)
    offset = ehdr_bytes + len(data)
    shstr_off = offset
    offset += len(shnames)
    shdrs = [
        bytes(shdr_bytes),
        struct.pack(">10I", 1, 1, 6, 0, ehdr_bytes, size, 0, 0, 4, 0),
        struct.pack(">10I", 1 + len(section_name) + 1, 3, 0, 0, shstr_off, len(shnames), 0, 0, 1, 0),
    ]
    extra = b""
    if func:
        fn_name, st_value = func
        strtab = b"\0" + fn_name.encode() + b"\0"
        symtab = bytes(16) + struct.pack(">IIIBBH", 1, st_value, size, 0x12, 0, 1)
        str_off = offset
        sym_off = offset + len(strtab)
        offset = sym_off + len(symtab)
        extra = strtab + symtab
        sh_sym_name = 1 + len(section_name) + 1 + len(b".shstrtab\0")
        shdrs += [
            struct.pack(">10I", sh_sym_name, 3, 0, 0, str_off, len(strtab), 0, 0, 1, 0),
            struct.pack(">10I", sh_sym_name + len(b".strtab\0"), 2, 0, 0, sym_off, len(symtab), 3, 1, 4, 16),
        ]
    ehdr = (b"\x7fELF" + bytes([1, 2, 1]) + bytes(9)
            + struct.pack(">HHIIIIIHHHHHH", 1, 20, 1, 0, 0, offset, 0, ehdr_bytes, 0, 0,
                          shdr_bytes, len(shdrs), 2))
    return ehdr + data + shnames + extra + b"".join(shdrs)


def test_overlap_hint_uses_renamed_section_when_program_has_multiple_text_sections(tmp_path):
    """#316: a GameCube program with multiple .text sections has earlier ones renamed (e.g. .text3) in splits.txt
    while the last keeps .text. When dtk stops on overlapping functions in section 3, _overlap_hint must emit
    .text3 (from splits.txt), not hardcoded .text (which points at the later .text range)."""
    from decompnet.consoles.gc_wii.scratch import _overlap_hint, _unique_sections

    gid = "GABC01"
    config = tmp_path / "config" / gid
    config.mkdir(parents=True)
    (config / "splits.txt").write_text(
        "Sections:\n"
        "\t.init       type:code align:4\n"
        "\textab       type:rodata align:4\n"
        "\textabindex  type:rodata align:4\n"
        "\t.text       type:code align:4\n"
        "\t.rodata     type:rodata align:32\n"
        "\t.text       type:code align:4\n"
        "\t.rodata     type:rodata align:8\n\n"
        "auto_03_80005E40_text:\n"
        "\t.text       start:0x80005E40 end:0x80057968\n",
        encoding="utf-8",
    )
    (config / "symbols.txt").write_text("fn_80057968 = .text:0x80057968; // type:function size:0x8\n", encoding="utf-8")

    assert _unique_sections(tmp_path, gid) == [".text3", ".rodata4"]
    assert not (config / "symbols.txt").exists()

    tail = ("Failed: While loading object 'main.dol'\n\nCaused by:\n"
            "    Overlapping functions 3:0x80057968-3:0x8005937C -> 3:0x80057970\nninja: error")
    assert _overlap_hint(tmp_path, gid, tail) == "0x80057968"
    assert (config / "symbols.txt").read_text(encoding="utf-8") == \
        "fn_80057968 = .text3:0x80057968; // type:function size:0x8\n"
    assert _overlap_hint(tmp_path, gid, tail) is None  # said once: no loop

    # Merging into a preceding function in .text3 also keeps the .text3 section name.
    (config / "symbols.txt").write_text(
        "fn_80057900 = .text3:0x80057900; // type:function size:0x68\n"
        "fn_80057968 = .text3:0x80057968; // type:function size:0x8\n",
        encoding="utf-8",
    )
    assert _overlap_hint(tmp_path, gid, tail) == "0x80057900"
    assert (config / "symbols.txt").read_text(encoding="utf-8").splitlines() == [
        "fn_80057900 = .text3:0x80057900; // type:function size:0x1A7C",
    ]


def test_declare_function_uses_renamed_section_from_splits(tmp_path, monkeypatch):
    """#316: _declare_function also honours the renamed section name in splits.txt (e.g. .text3) instead of the
    unrenamed duplicate .text from dtk dol info."""
    from decompnet.consoles.gc_wii import scratch as scratch_dtk

    index = 0x80008000
    entries = struct.pack(">3I", 0x8004C13C, 0x128, 0x80007008)
    dol = bytearray(0x100)
    struct.pack_into(">I", dol, 7 * 4, 0x100)
    struct.pack_into(">I", dol, 72 + 7 * 4, index)
    struct.pack_into(">I", dol, 144 + 7 * 4, len(entries))
    dol += entries
    monkeypatch.setattr(scratch_dtk, "_dtk_sections", lambda _: [
        (".init", 0x80003100, 0x100),
        ("extab", 0x80003200, 0x100),
        ("extabindex", index, len(entries)),
        (".text", 0x80009000, 0x50000),
        (".rodata", 0x80060000, 0x1000),
        (".text", 0x80100000, 0x20000),
    ])
    config = tmp_path / "config" / "GABC01"
    config.mkdir(parents=True)
    (config / "splits.txt").write_text(
        "Sections:\n\t.init       type:code align:4\n\textab       type:rodata align:4\n"
        "\textabindex  type:rodata align:4\n\t.text3      type:code align:4\n"
        "\t.rodata4    type:rodata align:32\n\t.text       type:code align:4\n",
        encoding="utf-8",
    )
    tail = ("Failed: While processing object 'main.dol' (module ID 0)\n\nCaused by:\n"
            "    Failed to find function symbol @ 3:0x8004C13C\nninja: error")
    assert scratch_dtk._declare_function(tmp_path, "GABC01", bytes(dol), tail) == ("0x8004C13C", 0x128)
    assert (config / "symbols.txt").read_text(encoding="utf-8") == \
        "fn_8004C13C = .text3:0x8004C13C; // type:function size:0x128\n"


def test_code_units_and_file_ranges_include_renamed_text_sections(tmp_path):
    """#316: a GameCube program with multiple .text sections produces auto_..._text3 units alongside auto_..._text;
    both get source files and appear in file_ranges."""
    import json

    from decompnet.consoles.gc_wii.scratch import _code_units, file_ranges

    gid = "GABC01"
    (tmp_path / "build" / gid / "obj").mkdir(parents=True)
    (tmp_path / "build" / gid / "obj" / "init.o").write_bytes(_ppc_elf(".init", 0x10))
    (tmp_path / "build" / gid / "obj" / "text3.o").write_bytes(_ppc_elf(".text3", 0x40))
    (tmp_path / "build" / gid / "obj" / "text.o").write_bytes(_ppc_elf(".text", 0x20))
    (tmp_path / "build" / gid / "config.json").write_text(json.dumps({
        "units": [
            {"name": "auto_00_80003100_init", "object": f"build/{gid}/obj/init.o"},
            {"name": "auto_03_80005E40_text3", "object": f"build/{gid}/obj/text3.o"},
            {"name": "auto_05_80100000_text", "object": f"build/{gid}/obj/text.o"},
        ],
    }), encoding="utf-8")
    assert _code_units(tmp_path, gid) == [
        (None, 0x80005E40, 0x80005E80, ".text3"),
        (None, 0x80100000, 0x80100020, ".text"),
    ]

    (tmp_path / "config" / gid).mkdir(parents=True)
    (tmp_path / "config" / gid / "splits.txt").write_text(
        "Sections:\n\t.text3      type:code align:4\n\t.text       type:code align:4\n\n"
        "auto/text_80005E40.c:\n\t.text3      start:0x80005E40 end:0x80005E80\n\n"
        "auto/text_80100000.c:\n\t.text       start:0x80100000 end:0x80100020\n",
        encoding="utf-8",
    )
    assert file_ranges(tmp_path, gid, "src") == {
        "src/auto/text_80005E40.c": [(0x80005E40, 0x80005E80)],
        "src/auto/text_80100000.c": [(0x80100000, 0x80100020)],
    }


def test_name_entry_recognizes_renamed_init_and_text_sections(tmp_path):
    """#316: _name_entry renames the program's entry symbol to __start even when its section was renamed (.init0 or .text3)."""
    from decompnet.consoles.gc_wii.scratch import DOL_ENTRY_AT, _name_entry

    gid = "GABC01"
    config = tmp_path / "config" / gid
    config.mkdir(parents=True)
    dol = bytearray(0x100)
    struct.pack_into(">I", dol, DOL_ENTRY_AT, 0x80005E40)

    for sec in (".init0", ".text3"):
        syms = config / "symbols.txt"
        syms.write_text(f"fn_80005E40 = {sec}:0x80005E40; // type:function size:0x20\n", encoding="utf-8")
        assert _name_entry(tmp_path, gid, bytes(dol))
        assert syms.read_text(encoding="utf-8") == f"__start = {sec}:0x80005E40; // type:function size:0x20\n"
        assert not _name_entry(tmp_path, gid, bytes(dol))  # already named


def test_overlap_hint_updates_existing_symbol_replaces_label_and_ignores_rels(tmp_path):
    """#316: _overlap_hint updates an existing symbol's size without prefix false positives (size:0x80 vs size:0x8),
    replaces a label at the overlap start, and ignores REL overlaps so main.dol's symbols.txt is untouched."""
    from decompnet.consoles.gc_wii.scratch import _overlap_hint

    gid = "GABC01"
    config = tmp_path / "config" / gid
    config.mkdir(parents=True)
    (config / "splits.txt").write_text(
        "Sections:\n\t.init       type:code align:4\n\textab       type:rodata align:4\n"
        "\textabindex  type:rodata align:4\n\t.text3      type:code align:4\n\t.text       type:code align:4\n",
        encoding="utf-8",
    )
    syms = config / "symbols.txt"
    dol_tail = ("Failed: While loading object 'main.dol'\n\nCaused by:\n"
                "    Overlapping functions 3:0x80057968-3:0x8005937C -> 3:0x80057970\nninja: error")

    # Existing symbol whose size:0x80 shares the prefix "size:0x8" must still be updated to size:0x8.
    syms.write_text("fn_80057968 = .text3:0x80057968; // type:function size:0x80\n", encoding="utf-8")
    assert _overlap_hint(tmp_path, gid, dol_tail) == "0x80057968"
    assert syms.read_text(encoding="utf-8") == "fn_80057968 = .text3:0x80057968; // type:function size:0x8\n"
    assert _overlap_hint(tmp_path, gid, dol_tail) is None

    # A label at the overlap start is replaced with the function declaration.
    syms.write_text("lbl_80057968 = .text3:0x80057968; // type:label\n", encoding="utf-8")
    assert _overlap_hint(tmp_path, gid, dol_tail) == "0x80057968"
    assert syms.read_text(encoding="utf-8") == "fn_80057968 = .text3:0x80057968; // type:function size:0x8\n"

    # A REL overlap must not touch main.dol's symbols.txt.
    rel_tail = ("Failed: While loading object 'm656DLL.rel'\n\nCaused by:\n"
                "    Overlapping functions 1:0x00000100-1:0x00000200 -> 1:0x00000110\nninja: error")
    before = syms.read_text(encoding="utf-8")
    assert _overlap_hint(tmp_path, gid, rel_tail) is None
    assert syms.read_text(encoding="utf-8") == before


def test_rel_with_two_code_sections_gets_distinct_source_files(tmp_path):
    """A REL with both .text1 and .text starting at offset 0x00000000 gets distinct source paths
    (auto/<module>/text1_00000000.c and auto/<module>/text_00000000.c) instead of colliding."""
    import json

    from decompnet.consoles.gc_wii.scratch import _code_units, _create_code_sources

    gid, mod = "GABC01", "m656DLL"
    (tmp_path / "build" / gid / mod / "obj").mkdir(parents=True)
    (tmp_path / "build" / gid / mod / "obj" / "text1.o").write_bytes(_ppc_elf(".text1", 0x30))
    (tmp_path / "build" / gid / mod / "obj" / "text.o").write_bytes(_ppc_elf(".text", 0x20))
    (tmp_path / "build" / gid / "config.json").write_text(json.dumps({
        "units": [],
        "modules": [{
            "name": mod,
            "units": [
                {"name": "auto_01_00000000_text1", "object": f"build/{gid}/{mod}/obj/text1.o"},
                {"name": "auto_03_00000000_text", "object": f"build/{gid}/{mod}/obj/text.o"},
            ],
        }],
    }), encoding="utf-8")
    assert _code_units(tmp_path, gid) == [
        (mod, 0x0, 0x30, ".text1"),
        (mod, 0x0, 0x20, ".text"),
    ]

    rel_dir = tmp_path / "config" / gid / "rels" / mod
    rel_dir.mkdir(parents=True)
    (rel_dir / "splits.txt").write_text("Sections:\n\t.text1      type:code align:4\n\t.text       type:code align:4\n",
                                        encoding="utf-8")
    sources = _create_code_sources(tmp_path, gid)
    assert sources == [f"auto/{mod}/text1_00000000.c", f"auto/{mod}/text_00000000.c"]
    for name in sources:
        assert (tmp_path / "src" / name).is_file()
    splits_text = (rel_dir / "splits.txt").read_text(encoding="utf-8")
    assert f"auto/{mod}/text1_00000000.c:\n\t.text1      start:0x00000000 end:0x00000030" in splits_text
    assert f"auto/{mod}/text_00000000.c:\n\t.text       start:0x00000000 end:0x00000020" in splits_text


def test_forkengine_uncovered_and_start_files_support_renamed_text_sections(tmp_path):
    """#316: _count_uncovered, _text_extent, code_without_files, and start_files handle auto_..._textN units."""
    import threading
    from contextlib import nullcontext
    from types import SimpleNamespace

    from decompnet.app.forkengine import ForkEngine

    rep = {"units": [
        {"name": "main/auto_03_80005E40_text3", "metadata": {"auto_generated": True},
         "functions": [{"name": "fn_80005E40"}]},
        {"name": "m656DLL/auto_01_00000000_text1", "metadata": {"auto_generated": True},
         "functions": [{"name": "fn_rel_0"}]},
        {"name": "main/auto_05_80100000_text", "metadata": {"auto_generated": True},
         "functions": [{"name": "fn_80100000"}]},
    ]}
    assert ForkEngine._count_uncovered(rep) == {"stretches": 3, "functions": 3}

    gid = "GABC01"
    cfg_dir = tmp_path / "config" / gid
    rel_dir = cfg_dir / "rels" / "m656DLL"
    rel_dir.mkdir(parents=True)
    (cfg_dir / "config.yml").write_text(
        f"splits: config/{gid}/splits.txt\nsymbols: config/{gid}/symbols.txt\n"
        f"modules:\n- object: files/m656DLL.rel\n  splits: config/{gid}/rels/m656DLL/splits.txt\n  "
        f"symbols: config/{gid}/rels/m656DLL/symbols.txt\n", encoding="utf-8")
    (cfg_dir / "splits.txt").write_text("Sections:\n\t.text3      type:code align:4\n", encoding="utf-8")
    (cfg_dir / "symbols.txt").write_text("fn_80005E40 = .text3:0x80005E40; // type:function size:0x40\n", encoding="utf-8")
    (rel_dir / "splits.txt").write_text("Sections:\n\t.text1      type:code align:4\n", encoding="utf-8")
    (rel_dir / "symbols.txt").write_text("fn_rel_0 = .text1:0x00000000; // type:function size:0x20\n", encoding="utf-8")
    (tmp_path / "configure.py").write_text(CONFIGURE, encoding="utf-8")

    obj_main = tmp_path / "build" / "auto_text3.o"
    obj_rel = tmp_path / "build" / "auto_text1.o"
    obj_main.parent.mkdir(parents=True)
    obj_main.write_bytes(_ppc_elf(".text3", 0x40, ("fn_80005E40", 0)))
    obj_rel.write_bytes(_ppc_elf(".text1", 0x20, ("fn_rel_0", 0)))

    u_main = SimpleNamespace(name="main/auto_03_80005E40_text3", source=None, auto=True, target=obj_main)
    u_rel = SimpleNamespace(name="m656DLL/auto_01_00000000_text1", source=None, auto=True, target=obj_rel)
    assert ForkEngine._text_extent(u_main, dtksplits.symbols(cfg_dir / "symbols.txt"), ".text3") == (0x80005E40, 0x80005E80)

    fp = SimpleNamespace(
        root=tmp_path,
        kind=lambda: "dtk",
        linkable=lambda: True,
        versions=lambda: [gid],
        src_dir=lambda: "src",
        link_states=lambda: {},
        units=lambda: [u_main, u_rel],
        build_all=lambda: None,
        report=lambda: rep,
        verify=lambda: (True, ""),
    )
    db = SimpleNamespace(execute=lambda *args: None)
    net = SimpleNamespace(links={}, store=SimpleNamespace(tx=lambda: nullcontext(db)), _event=lambda *args: None)
    eng = ForkEngine.__new__(ForkEngine)
    eng.net, eng._build_locks, eng._scores = net, {1: threading.Lock()}, {}
    eng._tree = lambda proj: SimpleNamespace(exclusive=lambda: nullcontext())
    eng._commit_paths = eng.sync = lambda *args, **kwargs: None
    eng.get = lambda slug: ({"id": 1}, fp, {"platform": "gc", "version": gid})

    plan = eng.code_without_files("p", rep)
    assert plan["split"] == [
        ("m656DLL", "REL/m656DLL/text1_00000000.c", 0x0, 0x20, 1),
        ("main", "auto/text_80005E40.c", 0x80005E40, 0x80005E80, 1),
    ]
    res = eng.start_files("p", log=lambda *_: None)
    assert res == {"created": [], "split": ["REL/m656DLL/text1_00000000.c", "auto/text_80005E40.c"], "functions": 2}
    assert "\t.text3      start:0x80005E40 end:0x80005E80" in (cfg_dir / "splits.txt").read_text(encoding="utf-8")
    assert "\t.text1      start:0x00000000 end:0x00000020" in (rel_dir / "splits.txt").read_text(encoding="utf-8")
    assert (tmp_path / "src" / "auto" / "text_80005E40.c").is_file()
    assert (tmp_path / "src" / "REL" / "m656DLL" / "text1_00000000.c").is_file()
    conf_objs = {p for lib in dtksplits.libs((tmp_path / "configure.py").read_text(encoding="utf-8"))
                 for p, _, _ in lib.objects}
    assert {"auto/text_80005E40.c", "REL/m656DLL/text1_00000000.c"} <= conf_objs


def test_forkengine_split_file_supports_renamed_text_sections(tmp_path):
    """#316: split_file divides a source file whose code lives in .text3 (preserving .text3 in splits.txt)."""
    import json
    import threading
    from contextlib import nullcontext
    from types import SimpleNamespace

    from decompnet.app.forkengine import ForkEngine

    gid = "GABC01"
    cfg_dir = tmp_path / "config" / gid
    cfg_dir.mkdir(parents=True)
    (cfg_dir / "config.yml").write_text(
        f"splits: config/{gid}/splits.txt\nsymbols: config/{gid}/symbols.txt\n", encoding="utf-8")
    (cfg_dir / "splits.txt").write_text(
        "Sections:\n\t.text3      type:code align:4\n\n"
        "auto/text_80005E40.c:\n\t.text3      start:0x80005E40 end:0x80005E80\n",
        encoding="utf-8",
    )
    (cfg_dir / "symbols.txt").write_text(
        "fn_80005E40 = .text3:0x80005E40; // type:function size:0x20\n"
        "fn_80005E60 = .text3:0x80005E60; // type:function size:0x20\n",
        encoding="utf-8",
    )
    (tmp_path / "configure.py").write_text(
        'config.libs = [\n    {\n        "lib": "main",\n        "objects": [\n'
        '            Object(NonMatching, "auto/text_80005E40.c"),\n        ],\n    },\n]\n',
        encoding="utf-8",
    )
    src_old = tmp_path / "src" / "auto" / "text_80005E40.c"
    src_old.parent.mkdir(parents=True)
    src_old.write_text("void fn_80005E40(void) {}\n\nvoid fn_80005E60(void) {}\n", encoding="utf-8")

    rows = [
        {"id": 1, "name": "fn_80005E40", "meta": json.dumps({"symbol": "fn_80005E40"})},
        {"id": 2, "name": "fn_80005E60", "meta": json.dumps({"symbol": "fn_80005E60"})},
    ]
    u_old = SimpleNamespace(name="main/auto/text_80005E40", source="src/auto/text_80005E40.c")
    u_new = SimpleNamespace(name="main/auto/text_80005E60", source="src/auto/text_80005E60.c")
    fp = SimpleNamespace(
        root=tmp_path,
        kind=lambda: "dtk",
        linkable=lambda: True,
        versions=lambda: [gid],
        src_dir=lambda: "src",
        link_states=lambda: {"src/auto/text_80005E40.c": ("NonMatching", "")},
        safe_path=lambda p, write=False: True,
        units_for=lambda rel: [u_old] if rel == "src/auto/text_80005E40.c" else [u_new],
        units=lambda: [u_old, u_new],
        verify=lambda: (True, ""),
        build_unit=lambda u: (True, ""),
        diff=lambda u, sym: SimpleNamespace(unit_scores={}),
        build_all=lambda: None,
        report=lambda: {"units": []},
    )
    db = SimpleNamespace(execute=lambda *args: None)
    net = SimpleNamespace(links={}, store=SimpleNamespace(all=lambda *args: rows, tx=lambda: nullcontext(db)),
                          _event=lambda *args: None)
    eng = ForkEngine.__new__(ForkEngine)
    eng.net, eng._build_locks, eng._scores = net, {1: threading.Lock()}, {}
    eng._tree = lambda proj: SimpleNamespace(exclusive=lambda: nullcontext())
    eng._baseline = lambda proj, fp_, unit, text: ({}, None)
    eng._commit_paths = eng.sync = lambda *args, **kwargs: None
    eng.get = lambda slug: ({"id": 1}, fp, {"platform": "gc", "version": gid})

    out = eng.split_file(None, "p", "src/auto/text_80005E40.c", "fn_80005E60")
    assert out.startswith("✅") and ".text3 0x80005E60-0x80005E80" in out
    splits_text = (cfg_dir / "splits.txt").read_text(encoding="utf-8")
    assert "auto/text_80005E40.c:\n\t.text3      start:0x80005E40 end:0x80005E60" in splits_text
    assert "auto/text_80005E60.c:\n\t.text3      start:0x80005E60 end:0x80005E80" in splits_text
    assert "fn_80005E60" in (tmp_path / "src" / "auto" / "text_80005E60.c").read_text(encoding="utf-8")
    assert "fn_80005E60" not in src_old.read_text(encoding="utf-8")
    assert 'Object(NonMatching, "auto/text_80005E60.c")' in (tmp_path / "configure.py").read_text(encoding="utf-8")


def test_a_cyclic_link_order_has_dtk_say_which_sections_disagree(tmp_path, monkeypatch):
    """#316: dtk's error names the files of the cycle, its debug log the sections they come from. Only for that error,
    without writing over the files it reads, and without the game's strings, which that log also has."""
    import subprocess

    from decompnet.consoles.gc_wii import scratch

    (tmp_path / "config" / "GABC01").mkdir(parents=True)
    kept = tmp_path / "config" / "GABC01" / "link-order.txt"
    ran, logged = [], []
    edge = "DEBUG module{name=main id=0}:resolve_link_order: Adding dependency auto_fini_text3 (0x8005A024) -> auto_chain_text3_1 (0x8005A028)"
    cycle = "    Cyclic dependency encountered while resolving link order: auto_chain_text3_1 -> auto_fini_text3"
    entry = " WARN module{name=main}: Multiple possible .ctors/.dtors sections found"
    said = ("DEBUG module{name=main id=0}: Found string 'the game's .ctors\nits .dtors\nFailed: its line' @ lbl_80200000\n"
            f"\x1b[2m{edge}\x1b[0m\n INFO Rebuilding\n{entry}\n")

    def run(cmd, **kwargs):
        ran.append((cmd, kwargs["cwd"]))
        return subprocess.CompletedProcess(cmd, 1, said, f"Failed: it\n{cycle}\n")

    monkeypatch.setattr(scratch, "_dtk", lambda: "dtk")
    monkeypatch.setattr(scratch, "capped", lambda cmd: cmd)
    monkeypatch.setattr(scratch.subprocess, "run", run)
    scratch._explain_cycle(tmp_path, "GABC01", "    Multiple sections with name .text", logged.append)
    assert ran == [] and logged == [] and not kept.exists()
    scratch._explain_cycle(tmp_path, "GABC01", f"Caused by:\n{cycle}\nninja: error", logged.append)
    assert ran == [(["dtk", "-L", "debug", "--no-color", "dol", "split", "--no-update", "config/GABC01/config.yml",
                     "build/GABC01"], tmp_path)]
    assert kept.read_text(encoding="utf-8") == f"{edge}\n{entry}\nFailed: it\n{cycle}\n"

    def stuck(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 600)

    monkeypatch.setattr(scratch.subprocess, "run", stuck)  # the import's own error still follows
    scratch._explain_cycle(tmp_path, "GABC01", cycle, logged.append)
    assert "didn't say" in logged[-1]


CYCLE = ("Failed: While processing object 'main.dol' (module ID 0)\n\nCaused by:\n    Cyclic dependency encountered while "
         "resolving link order: auto_fini_text3 -> auto_chain_text3_1\nninja: error")


def _dol(sections: list[tuple[int, int, bytes]]) -> bytes:
    """A program with these sections: (its place in the header's tables, 0-6 for code, its address, its bytes)."""
    head, blob = bytearray(0x100), b""
    for i, address, data in sections:
        for table, value in enumerate((0x100 + len(blob), address, len(data))):
            struct.pack_into(">I", head, table * 72 + 4 * i, value)
        blob += data
    return bytes(head) + blob


def _mislabelled(tmp_path, ctors: bytes, label: str = "_dtors = .ctors:0x8005C3A0; // type:label scope:global"):
    """What the first analysis leaves of a program whose .dtors dtk calls .ctors: (its config folder, the program)."""
    config = tmp_path / "config" / "GABC01"
    config.mkdir(parents=True)
    (config / "splits.txt").write_text(
        "Sections:\n\t.init       type:code align:4\n\t.text3      type:code align:8\n\t.rodata4    type:data align:8\n"
        "\t.ctors      type:rodata align:4\n\t.rodata     type:rodata align:32\n", encoding="utf-8")
    (config / "symbols.txt").write_text(
        f"{label}\n_ctors = .ctors:0x8005C3A0; // type:label scope:global\n", encoding="utf-8")
    dtors = struct.pack(">4I", 0x8004D614, 0x8004FC44, 0x8004D614, 0)
    return config, _dol([(0, 0x80003100, bytes(32)), (1, 0x8004D000, bytes(0x4000)), (7, 0x8005C360, ctors),
                         (8, 0x8005C3A0, dtors), (9, 0x80060A40, bytes(32))])


def test_a_dtors_section_dtk_calls_ctors_gets_its_name(tmp_path):
    """#316: a program whose .ctors ends in several nulls. dtk takes the next list of functions, .dtors, for .ctors,
    writes _dtors and _ctors at one address, and can't order the files when it reads them back. Both sections get their
    names and the symbols start over; the same cycle again isn't repaired again."""
    from decompnet.consoles.gc_wii.scratch import _name_ctors_dtors

    config, dol = _mislabelled(tmp_path, struct.pack(">8I", 0x8004FC80, 0x8004D700, *[0] * 6))
    assert _name_ctors_dtors(tmp_path, "GABC01", dol, "    Multiple sections with name .text") is None
    assert (config / "symbols.txt").exists()
    assert _name_ctors_dtors(tmp_path, "GABC01", dol, CYCLE) == [".ctors", ".dtors"]
    assert (config / "splits.txt").read_text(encoding="utf-8") == (
        "Sections:\n\t.init       type:code align:4\n\t.text3      type:code align:8\n\t.ctors      type:rodata align:8\n"
        "\t.dtors      type:rodata align:4\n\t.rodata     type:rodata align:32\n")
    assert not (config / "symbols.txt").exists()
    assert _name_ctors_dtors(tmp_path, "GABC01", dol, CYCLE) is None


def test_only_a_list_of_functions_before_dtors_is_named_ctors(tmp_path):
    from decompnet.consoles.gc_wii.scratch import _name_ctors_dtors

    for i, data in enumerate((struct.pack(">4I", 0x8004FC80, 0, 1, 0), struct.pack(">4I", 0x8004FC80, 0x3F800000, 0, 0),
                              bytes(16))):
        config, dol = _mislabelled(tmp_path / str(i), data)
        assert _name_ctors_dtors(tmp_path / str(i), "GABC01", dol, CYCLE) == [".dtors"]
        assert "\t.rodata4    type:data align:8\n\t.dtors " in (config / "splits.txt").read_text(encoding="utf-8")


def test_a_cycle_in_a_program_whose_ctors_are_ctors_is_left_alone(tmp_path):
    from decompnet.consoles.gc_wii.scratch import _name_ctors_dtors

    for at in (".rodata:0x80060A40", ".ctors:0x8005C3A8"):  # (_ctors is at 0x8005C3A0: not one address with two labels)
        root = tmp_path / at[1:6]
        config, dol = _mislabelled(root, bytes(32), label=f"_dtors = {at}; // type:label scope:global")
        before = (config / "splits.txt").read_text(encoding="utf-8")
        assert _name_ctors_dtors(root, "GABC01", dol, CYCLE) is None
        assert (config / "splits.txt").read_text(encoding="utf-8") == before and (config / "symbols.txt").exists()
