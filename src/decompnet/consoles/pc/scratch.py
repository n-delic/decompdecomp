"""Start a PC (Windows) decompilation from scratch: a project made for the user's own copy of a 32-bit x86 program
(.exe), or a 64-bit x64 one, built with the game's Visual C++ and judged by objdiff, worked on like any community
project.

There's no community toolkit for this as there is for GameCube (decomp-toolkit) or DS (ds-decomp), so decompdecomp
does the delinking itself:

- Ghidra's analysis finds the functions (and reads the program's imports and exports);
- each function's extent is its code plus what MSVC puts after it (jump tables, byte index tables) and the nop
  padding Visual C++ 6 ends functions with; code Ghidra didn't see in between becomes functions of its own;
- capstone reads every instruction for the addresses it holds: calls and jumps to other functions, and data
  addresses, become relocations (functions by their decorated names, `_func_00401000`, `_func_00401020@8` for
  __stdcall, `@func_00401040@8` for __fastcall; data as `_D_00402034`; imports as `__imp__Name@4`), so each function
  matches whatever names the C uses, under objdiff's usual rules; a call through one of an incrementally linked
  program's thunks (its code starts with a `jmp` to each function, which it calls through: thunk_tables) names the
  function, and functions.json's "thunks" says which thunk reaches it, so the rebuild goes to the thunk again;
- the exception-handling stubs Visual C++ makes (its `.text$x` code, at the end of the program's code) are set aside:
  functions.json says why (`generated`), and no C of their own makes them (exception_stubs);
- the pieces Ghidra cut off functions (a lone epilogue, a catch block) are joined back to them (merge_pieces), never
  a stub;
- a 64-bit program says where its functions are itself: its .pdata has every function that uses the stack, and the
  ones between them are read from the code (_analyse_x64), its symbols undecorated (`func_140001000`), its
  relocations x64's (rip-relative, and relative to the image base: functions.json's "machine" is "x64"), its
  exception-handling funclets named by its functions' own exception data (funclets_x64).

The project (tools/configure.py, tools/delink.py) cuts the functions out of the user's copy into COFF objects at
build time, one per source file (src/auto/text_<address>.cpp, about 4 KiB of functions each), and compiles src/ with
MSVC through wibo (Visual C++ 2017 through wine). A program built without relocations (most games before 2005) has
every address fixed, which is what this reads. `ninja rebuild` (tools/rebuild.py) puts the whole .exe back together
from the project, each function at its address from its C where that compiles to the game's code, else from the
delinked objects, the rest your copy's, and compares it with the user's copy: the project's rebuild check (check_code)
and its export.
The game's own DLLs are analysed the same way, each a program of the project (find_modules), rebuilt against its
own copy.
"""

from __future__ import annotations

import bisect
import functools
import hashlib
import importlib.util
import json
import re
import shutil
import struct
import subprocess
import sys
import time
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path

import capstone
from capstone import x86

from decompnet.hostenv import NO_WINDOW

from ... import kits, toolchains, wine
from ...arch import x86 as x86_arch
from ...forks.project import FORBIDDEN_PARTS, NOT_SEARCHED, ForkError, ForkProject, mark_ninja_stale
from ...kits.visualcpp import VC14_BUILDS, VISUAL_STUDIO, product_name, rich_version
from .. import compiler_name
from . import debuginfo

UNIT_BYTES = 0x1000
# the linker aligns code to 16 bytes (a function's section, from Visual C++ 2005 on each function's), filling the gap
# with int3 (zeros in a program another linker rewrote); when such a gap follows a third of the functions or more, it's
# the linker's padding before every function, not an object's end: a 2005 game has one after 88% of its functions, a
# 2010 one after 60%, a Visual C++ 6.0 game after 10% (where its compiler's nops pad the rest: analyse's PAD)
FUNCTION_ALIGN, PADDING_BYTES, ALIGNED_SHARE = 16, (0xCC, 0x00, 0x90), 3
TEMPLATE = Path(__file__).with_name("project_template")
MSVC_DEFAULT = "6.0"
DIR32, REL32 = 0x06, 0x14
PAD = 0x90  # what Visual C++ 6 pads a function's section with (the linker pads between objects with 0xCC or zeros)
# Which Visual C++ built each part of the program, by the product ids its Rich header gives: every version numbers its
# tools anew, so a compiler's id says its version. From the public lists of Rich header tools: richprint's comp_id.txt
# (github.com/dishather/richprint) and kirschju/richheader's prodids.py. (version, the ids of its C and C++
# compilers, and of its whole-program objects: /GL's link-time code generation (LTCG) and profile-guided ones)
RICH_COMPILERS = (
    ("6.0", (0x0A, 0x0B, *range(0x15, 0x19), 0x23, 0x24, *range(0x30, 0x36)), ()),
    ("7.0", (0x1C, 0x1D, 0x39, 0x3A), (0x2B, 0x2C, *range(0x41, 0x45))),
    ("7.1", (*range(0x4C, 0x50), *range(0x5F, 0x63)), (*range(0x50, 0x56), *range(0x63, 0x69))),
    ("8.0", range(0x6D, 0x71), (*range(0x71, 0x77), 0x82)),
    ("9.0", range(0x83, 0x87), range(0x89, 0x90)),
    ("10.0", (0xAA, 0xAB, 0xBC, 0xBD), (*range(0xAE, 0xB5), *range(0xC0, 0xC7))),
    ("11.0", (0xCE, 0xCF), range(0xD2, 0xD9)),
    ("12.0", (0xE0, 0xE1, 0xF2, 0xF3), (*range(0xE4, 0xEB), *range(0xF6, 0xFD))),
    ("14", (0x104, 0x105), range(0x108, 0x10F)),  # 2015 and every version since: the build says which
)
# What a version and build number name (VISUAL_STUDIO, RELEASES: "9.0", 30729 is 2008 SP1), and a copy's c2.dll build
# in those terms (rich_version), is in kits/visualcpp.py: a game's compiler and a copy of the user's own are named by
# the same tables
# The compiler packs' Visual C++ (consoles/pc MSVC_VERSIONS) by the version and build the Rich header names: each update
# generates other code, so a game builds with its own build's. 2005's RTM and SP1 are both build 50727 (the Rich
# header keeps no more of the version), so an import takes SP1; RTM ("8.0") is chosen by file, with try_compiler.
# From each compiler's own banner (cl.exe). These are 32-bit x86 compilers: a 64-bit game's are RICH_BUILDS_X64
RICH_BUILDS = {("6.0", 8168): "6.0", ("7.0", 9466): "7.0", ("7.1", 3077): "7.1", ("8.0", 50727): "8.0SP1",
               ("9.0", 21022): "9.0", ("9.0", 30729): "9.0SP1", ("10.0", 30319): "10.0", ("10.0", 40219): "10.0SP1",
               ("14.1", 27027): "14.16"}
# a 64-bit game builds with a 64-bit compiler: 2017's (14.16-x64) is the packs' only one, so a game built with 2015,
# 2019 or newer (or 2005 to 2013, whose 64-bit compilers few games used) builds with it, the nearest, saying so
RICH_BUILDS_X64 = {("14.1", 27027): "14.16-x64"}
X64_DEFAULT = "14.16-x64"  # a 64-bit program that doesn't say which Visual C++ built it
# toolchains.toml's packs, each named after its first version: 6.0-7.1, 2005-2010, and 2017 (msvc2015: 2015 is to
# join it); each version in a folder of its pack
MSVC_PACKS = ("msvc", "msvc2005", "msvc2015")
FIRST_YEAR = 1998  # Visual C++ 6.0's, whose name (VISUAL_STUDIO) has no year
KIT = "visualcpp"  # the kit PC games take: the user's own Visual C++ copies
LINKER_VERSION_AT = 2  # in the optional header: the linker's major and minor version, a byte each
# DRM and packers, by the sections they add to a program, as Detect It Easy's rules find them (github.com/horsicq/
# Detect-It-Easy, db/PE) and Steamless finds Steam's (github.com/atom0s/Steamless: a ".bind" section)
WRAPPER_SECTIONS = {".bind": "SteamStub (Steam's DRM)", ".securom": "SecuROM", ".dsstext": "SecuROM",
                    ".cms_t": "SecuROM", ".cms_d": "SecuROM", "stxt774": "SafeDisc", "stxt371": "SafeDisc",
                    ".sforce3": "StarForce", ".themida": "Themida", ".winlice": "WinLicense", ".vmp0": "VMProtect",
                    ".vmp1": "VMProtect", ".enigma1": "Enigma Protector", ".enigma2": "Enigma Protector"}
PACKER_SECTIONS = {"UPX0": "UPX", "UPX1": "UPX"}
# Denuvo's anti-tamper names no section of its own: Detect It Easy knows it by many sections with names like these
# (and more evidence). Its ".edata" is left out: that's where any program's exports are (a 2002 game has one), so
# two such names are asked for instead of one
DENUVO_SECTION = re.compile(r"\.[ex](text|code)|\.(u|my|s[xr]|x[pd])data|\.arch|\.xtls")
DENUVO_MIN_SECTIONS, DENUVO_MIN_NAMES = 11, 2
# the Rich header's linkers (comp_id.txt): the one that linked the program says which build compiled the game's own
# code; libraries come prebuilt, often by another build (a 2019 game's middleware, built with 2015)
RICH_LINKERS = {0x04, 0x13, 0x1E, 0x20, 0x25, 0x28, 0x3C, 0x3D, 0x47, 0x56, 0x5A, 0x78, 0x91, 0x9D, 0xBA, 0xCC, 0xDE,
                0xF0, 0x102}
MAIN_BUILD_SHARE = 10  # without the linker's build: the newest build that compiled a tenth of the files or more
_IDENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
# an import's name that is a symbol's too: a C name, or Visual C++'s decorated one for a C++ function, a method of a
# class a game's DLL exports (?start@App@@QAEXXZ), which the compiler refers to as it is after __imp_ (import_symbol).
# Any other (a space in it) goes by its DLL and index
_IMPORT_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*|\?\S+")
# the C runtime as a DLL (/MD): a program importing from one was compiled with its headers' dllimport declarations
# (`call [__imp__strncpy]`). 2015 on: vcruntime140 and the Universal CRT (ucrtbase, through api-ms-win-crt-*)
C_RUNTIME_DLL = re.compile(r"(msvcrt|msvc[rp]\d*(_\w+)?|vcruntime\d+(_\d+)?|ucrtbase|api-ms-win-crt-[\w-]+)\.dll", re.I)
NORETURN_TRAP_FROM = (14, 0)  # Visual C++ 2015 on puts an int3 after a call that never returns, in the function
DLL_RUNTIME_FROM = (14, 0)  # the games built with /MD when they import their C runtime: 2015 on (older ones: later)


@dataclass
class Section:
    name: str
    va: int  # absolute address
    vsize: int
    offset: int  # in the file
    size: int  # bytes in the file
    code: bool

    @property
    def loaded_size(self) -> int:
        """How many of its bytes the loader maps: its VirtualSize, up to its bytes in the file. SizeOfRawData is
        rounded up to the file alignment (0x200 where the code is 0x20), and the rest is padding, not code."""
        return min(self.vsize or self.size, self.size)


@dataclass
class PE:
    data: bytes
    image_base: int
    image_size: int
    entry: int
    timestamp: int
    sections: list[Section]
    imports: dict[int, str] = field(default_factory=dict)  # import address table slot -> "Sleep"
    dlls: list[str] = field(default_factory=list)  # the DLLs it imports from, as it names them ("KERNEL32.dll")
    x64: bool = False  # a 64-bit program (PE32+): x64 code, 8-byte pointers, .pdata
    directories: int = 0  # where its optional header's data directories start, in the file

    def directory(self, number: int) -> tuple[int, int]:
        """(address relative to the image base, size) of one of its data directories (EXPORTS, IMPORTS...); (0, 0),
        as for a program without one, where the table would be past the end of the file."""
        at = self.directories + DIRECTORY_BYTES * number
        return struct.unpack_from("<II", self.data, at) \
            if self.directories and at + DIRECTORY_BYTES <= len(self.data) else (0, 0)

    @property
    def fixed(self) -> bool:
        """Linked /FIXED: its header says it has no base relocations (IMAGE_FILE_RELOCS_STRIPPED), so it can't move,
        and a table it still has isn't read."""
        return bool(struct.unpack_from("<H", self.data, _pe_header(self.data) + 4 + CHARACTERISTICS_AT)[0]
                    & RELOCS_STRIPPED)

    @functools.cached_property
    def base_relocations(self) -> frozenset[int] | None:
        """Where the program's base relocation table says an absolute address is: the address of each 32-bit field it
        moves with the program (HIGHLOW) and of each 64-bit one (DIR64), which every DLL has, and most programs from
        Visual C++ 2010 on (it made /DYNAMICBASE the default; 2008 turned it on for new projects), and _relocations
        reads a function's code by. None: no table (a program built without relocations, as most games before then
        were, or one that says it has none: fixed), so there an address in the code is only guessed to be one. Read
        once per program: a big one's has hundreds of thousands of entries."""
        rva, size = self.directory(BASE_RELOCATIONS)
        at = self.offset(self.image_base + rva) if size else None
        if at is None or self.fixed:
            return None
        end = min(at + size, len(self.data))  # (its blocks stay inside the size its directory gives, and the file)
        fields: set[int] = set()
        while at + RELOC_BLOCK_BYTES <= end:
            page, length = struct.unpack_from("<II", self.data, at)
            if length < RELOC_BLOCK_BYTES or at + length > end:  # (a broken table stops here)
                break
            count = (length - RELOC_BLOCK_BYTES) // 2
            for entry in struct.unpack_from(f"<{count}H", self.data, at + RELOC_BLOCK_BYTES):
                if entry >> 12 in (HIGHLOW, DIR64):
                    fields.add(self.image_base + page + (entry & 0xFFF))
            at += length
        return frozenset(fields)

    def section_at(self, addr: int) -> Section | None:
        return next((s for s in self.sections if s.va <= addr < s.va + max(s.vsize, s.size)), None)

    def offset(self, addr: int) -> int | None:
        s = self.section_at(addr)
        return None if s is None or addr - s.va >= s.size else s.offset + addr - s.va

    def read(self, addr: int, n: int) -> bytes:
        off = self.offset(addr)
        return b"" if off is None else self.data[off:off + n]

    def contains(self, addr: int) -> bool:
        return self.image_base <= addr < self.image_base + self.image_size


# a Windows program: the DOS header ("MZ") says where the PE header is; after it the COFF header, then the optional
# header (PE32's: a 32-bit program; PE32+'s: a 64-bit one), then the section table
DOS_HEADER_BYTES, PE_OFFSET_AT = 0x40, 0x3C
PE_HEADER_BYTES = 0x18  # "PE\0\0" and the COFF header
MACHINE_AT, SECTION_COUNT_AT, TIMESTAMP_AT, OPTIONAL_HEADER_SIZE_AT = 4, 6, 8, 20  # in the COFF header, from "PE\0\0"
OPTIONAL_HEADER_AT = PE_HEADER_BYTES
MACHINE_I386, PE32_MAGIC = 0x14C, 0x10B
MACHINE_AMD64, PE32_PLUS_MAGIC = 0x8664, 0x20B
X64_MACHINE = MACHINE_AMD64  # AMD64: a 64-bit program's (MACHINES)
X86, X64 = "32-bit x86", "64-bit (x64)"
MACHINES = {MACHINE_I386: X86, MACHINE_AMD64: X64, 0xAA64: "64-bit ARM", 0x1C0: "ARM", 0x1C4: "ARM", 0x200: "Itanium"}
PE_KINDS = {(MACHINE_I386, PE32_MAGIC), (MACHINE_AMD64, PE32_PLUS_MAGIC)}  # the programs decompdecomp reads
# in the optional header: PE32's image base is 4 bytes at 28 and its data directories start at 96; PE32+'s image base
# is 8 bytes at 24 (it has no base of data), so its directories start 16 bytes later
ENTRY_AT, IMAGE_BASE_AT, IMAGE_SIZE_AT, IMPORTS_AT = 16, 28, 56, 104  # (PE32's)
IMAGE_BASE_64_AT = 24
DIRECTORIES_AT = {PE32_MAGIC: 96, PE32_PLUS_MAGIC: 112}
DIRECTORY_BYTES = 8  # (address, size)
EXPORTS, IMPORTS, EXCEPTIONS, BASE_RELOCATIONS = 0, 1, 3, 5  # the data directories this reads (EXCEPTIONS: .pdata)
DEBUG = 6  # the debug directory, which debuginfo.codeview reads for the program's CodeView record
# the base relocation table: blocks of a page's address relative to the image base, its size, and 16-bit entries (the
# type in the top 4 bits, the offset in the page in the rest): HIGHLOW a 32-bit address, DIR64 a 64-bit one
RELOC_BLOCK_BYTES, HIGHLOW, DIR64 = 8, 3, 10
SECTION_HEADER_BYTES, SECTION_FLAGS_AT = 40, 36
CODE_AND_EXECUTABLE = 0x20000020  # IMAGE_SCN_CNT_CODE | IMAGE_SCN_MEM_EXECUTE
PE_PROBE_BYTES, PE_HEADERS_BYTES = 0x1000, 0x200  # is_pe reads this much of a file, or the PE header and this much more
LINKER_FIELDS_BYTES = 4  # the optional header's magic and linker version, which describe reads of any program
# a program whose headers say more than the file holds: a download cut off, a damaged copy (headers_fit). Windows
# runs some such (a hand-made 133-byte "tiny PE" whose data directories run past its end), but no game is one
CUT_SHORT = ("its headers say more than the file holds, so it looks cut short or damaged: PC games start from the "
             "game's own .exe or .dll, as its install put it")
# an Xbox game's view (consoles/xbox/scratch.py pe_view) holds its XBE whole, and says in the DOS header where: "XBEH",
# then its place and size in the view. In the XBE: the base address at 0x104, the section count and the section
# headers' address at 0x11C, and 56-byte section headers (flags, address, VirtualSize...)
XBE_MARK, XBE_MAGIC = 0x28, b"XBEH"
XBE_BASE_AT, XBE_SECTIONS_AT, XBE_SECTION_BYTES = 0x104, 0x11C, 56
# the import directory: 20-byte descriptors, each with a table of entries (a name's address, or an ordinal): 4 bytes
# each in a 32-bit program, the ordinal flag their top bit; 8 bytes in a 64-bit one
IMPORT_DESCRIPTOR_BYTES = 20
MAX_IMPORT_DLLS, MAX_IMPORTS_PER_DLL = 4096, 65536  # a broken table stops here
BY_ORDINAL, ORDINAL_BITS = 0x80000000, 0xFFFF
BY_ORDINAL_64 = 1 << 63
DLL_NAME_BYTES, IMPORT_NAME_BYTES = 64, 256
IMPORT_HINT_BYTES = 2  # an import's name follows its 2-byte hint
# the Rich header: the tools that built the program, XORed with a key, between the DOS stub and "Rich"
RICH_START = 0x80
RICH_ENTRIES_AT, RICH_ENTRY_BYTES = 16, 8  # after "DanS" and its padding: (product << 16 | build, count)
# read_data
READ_DEFAULT_BYTES, READ_MIN_BYTES, READ_MAX_BYTES = 64, 4, 512
HEX_ROW_BYTES = 16
POINTERS_SHOWN, FLOATS_SHOWN = 24, 8
PLAUSIBLE_FLOAT = (1e-6, 1e7)  # magnitudes a float in game data has; other words aren't floats
MIN_STRING_CHARS = 3
PRINTABLE = range(32, 127)
# exception_stubs: C++ built with /GX (as games of the time were) puts the code that destroys a function's local objects
# when an exception passes through it, and the function's handler, in a section of its own, .text$x, which the linker
# puts after all of the program's code. Ghidra takes each stub for a function, the smallest of the project, so agents
# were handed them first, though compiling the function they belong to is what makes them (a 2000s Visual C++ 6.0
# game: 4,677 of its 11,877 functions)
EH_STUB_WHY = ("exception-handling code Visual C++ makes (its .text$x): it comes out of compiling the function it "
               "belongs to, so no C of its own makes it")
EH_STUB_GAP = 4  # functions without the shape the run of stubs may hold in a row (Ghidra merged or cut a few)
# a run of stubs that code follows (Visual C++ 2005 on: the linker puts the dynamic initializers' .text$yc and
# .text$yd after .text$x) has at least this many, so a few pieces cut off near the end of the main body never pass
EH_STUB_FOLLOWED_RUN = 64
EH_STUB_BYTES = 32  # how much of a function's start its shape is read from (an array funclet's pushes and lea)
EH_HANDLER_BYTES = 48  # a 2017 handler's: a cookie check (17 bytes) or two before its mov and jmp (10)
# import thunks: a call to a DLL's function declared without __declspec(dllimport) goes to a `jmp dword ptr
# [__imp__Name]` the linker adds from the import library, 6 bytes each, in runs. Ghidra marks them thunks and analyse
# left them out, so their bytes became one function with the code before them (on a Visual C++ 6.0 game, 8 thunks,
# a table and 8 more in one 799-byte "function"), and calls to them were calls into its middle (`_D_0062F7A6`)
IMPORT_JUMP, THUNK_BYTES = b"\xff\x25", 6
THUNK_WHY = "an import thunk the linker adds for calls to {name}, a DLL's function: no C of its own makes it"
PADDING = b"\x90\xcc"  # what pads code: Visual C++ 6's nops, the linker's int3
MAX_PURGE = 0x400  # what a __stdcall function's arguments can take off the stack; Ghidra says 2147483647 when unsure
TOOL_SECONDS = 3600  # Ghidra on a big game, the project's build
ERROR_TAIL = 1500  # how much of a tool's output an error shows


def _pe_header(head: bytes) -> int | None:
    if len(head) < DOS_HEADER_BYTES or head[:2] != b"MZ":
        return None
    at = struct.unpack_from("<I", head, PE_OFFSET_AT)[0]
    if at + PE_HEADER_BYTES > len(head) or head[at:at + 4] != b"PE\0\0":
        return None
    return at


def is_pe(head: bytes) -> bool:
    """A 32-bit x86 or 64-bit x64 Windows program (the first 4 KiB of the file are enough)."""
    at = _pe_header(head)
    return at is not None and len(head) >= at + OPTIONAL_HEADER_AT + 2 and \
        (struct.unpack_from("<H", head, at + MACHINE_AT)[0],
         struct.unpack_from("<H", head, at + OPTIONAL_HEADER_AT)[0]) in PE_KINDS


def is_dll(data: bytes) -> bool:
    """Whether a Windows program is a DLL, by its header: its file's name says nothing."""
    at = _pe_header(data)
    return at is not None and bool(struct.unpack_from("<H", data, at + 4 + CHARACTERISTICS_AT)[0] & IMAGE_FILE_DLL)


def headers_fit(data: bytes) -> bool:
    """Whether a Windows program's headers are in the file: the optional header (as long as the COFF header says, and
    at least to the data directories this reads, EXPORTS to BASE_RELOCATIONS), then the section table. A program
    cut short or damaged has headers that run past its end."""
    at = _pe_header(data)
    if at is None:
        return False
    count, opt_size = (struct.unpack_from("<H", data, at + field)[0]
                       for field in (SECTION_COUNT_AT, OPTIONAL_HEADER_SIZE_AT))
    opt = at + OPTIONAL_HEADER_AT
    if opt + LINKER_FIELDS_BYTES > len(data):
        return False
    magic = struct.unpack_from("<H", data, opt)[0]
    read = opt + DIRECTORIES_AT[magic] + DIRECTORY_BYTES * (BASE_RELOCATIONS + 1) if magic in DIRECTORIES_AT else 0
    return max(opt + opt_size + SECTION_HEADER_BYTES * count, read) <= len(data)


def read_pe(data: bytes) -> PE:
    at = _pe_header(data)
    if at is None or not is_pe(data[:max(PE_PROBE_BYTES, at + PE_HEADERS_BYTES)]):
        raise ForkError("this isn't a 32-bit or 64-bit x86 Windows program: PC games start from their "
                        ".exe or a .dll")
    if not headers_fit(data):
        raise ForkError(f"decompdecomp can't start this program: {CUT_SHORT}.")
    count, _, _, _, opt_size = struct.unpack_from("<HIIIH", data, at + SECTION_COUNT_AT)
    timestamp = struct.unpack_from("<I", data, at + TIMESTAMP_AT)[0]
    opt = at + OPTIONAL_HEADER_AT
    magic = struct.unpack_from("<H", data, opt)[0]
    entry_rva, image_size = (struct.unpack_from("<I", data, opt + field)[0] for field in (ENTRY_AT, IMAGE_SIZE_AT))
    base = struct.unpack_from("<Q", data, opt + IMAGE_BASE_64_AT)[0] if magic == PE32_PLUS_MAGIC else \
        struct.unpack_from("<I", data, opt + IMAGE_BASE_AT)[0]
    sections = []
    for number in range(count):
        header = opt + opt_size + SECTION_HEADER_BYTES * number
        name, vsize, va, size, offset = struct.unpack_from("<8sIIII", data, header)
        flags = struct.unpack_from("<I", data, header + SECTION_FLAGS_AT)[0]
        sections.append(Section(name.rstrip(b"\0").decode("latin-1"), base + va, vsize, offset,
                                min(size, max(0, len(data) - offset)), bool(flags & CODE_AND_EXECUTABLE)))
    xbe = _xbe_vsizes(data, count)  # (an Xbox game's view: each section as the XBE maps it, for loaded_size)
    for s in sections:
        if 0 < xbe.get(s.va, 0) < s.vsize:
            s.vsize = xbe[s.va]
    pe = PE(data, base, image_size, base + entry_rva, timestamp, sections, x64=magic == PE32_PLUS_MAGIC,
            directories=opt + DIRECTORIES_AT[magic])
    pe.imports = _imports(pe)
    return pe


def _xbe_vsizes(data: bytes, most: int) -> dict[int, int]:
    """An Xbox game's view: the XBE's own VirtualSize of each of its sections, by address (empty for a Windows
    program). The view writes each section's VirtualSize as at least its bytes in the file, and can't say less: its
    bytes' SHA-1 is the game's identity. So the XBE inside it, kept whole, says how much of each the loader maps."""
    if data[XBE_MARK:XBE_MARK + 4] != XBE_MAGIC or len(data) < XBE_MARK + 12:
        return {}
    at, size = struct.unpack_from("<II", data, XBE_MARK + 4)
    xbe = data[at:at + size]
    if len(xbe) < XBE_SECTIONS_AT + 8 or xbe[:4] != XBE_MAGIC:
        return {}
    base = struct.unpack_from("<I", xbe, XBE_BASE_AT)[0]
    count, table = struct.unpack_from("<II", xbe, XBE_SECTIONS_AT)
    out = {}
    for number in range(min(count, most)):  # (no more than the view's own sections)
        header = table - base + XBE_SECTION_BYTES * number
        if header < 0 or header + 12 > len(xbe):
            break
        va, vsize = struct.unpack_from("<II", xbe, header + 4)
        out[va] = vsize
    return out


def _imports(pe: PE) -> dict[int, str]:
    """Import address table slot -> the function's name (or DLL ordinal), from the import directory: a C++ name as
    the DLL exports it, decorated (_IMPORT_NAME)."""
    rva = pe.directory(IMPORTS)[0]
    out: dict[int, str] = {}
    if not rva:
        return out
    width, form, ordinal = (8, "<Q", BY_ORDINAL_64) if pe.x64 else (4, "<I", BY_ORDINAL)
    at = pe.image_base + rva
    for _ in range(MAX_IMPORT_DLLS):
        desc = pe.read(at, IMPORT_DESCRIPTOR_BYTES)
        if len(desc) < IMPORT_DESCRIPTOR_BYTES or desc == bytes(IMPORT_DESCRIPTOR_BYTES):
            break
        lookup, _, _, name_rva, iat = struct.unpack("<IIIII", desc)
        dll = pe.read(pe.image_base + name_rva, DLL_NAME_BYTES).split(b"\0", 1)[0].decode("latin-1")
        pe.dlls.append(dll)
        lookup = lookup or iat
        for k in range(MAX_IMPORTS_PER_DLL):
            entry = pe.read(pe.image_base + lookup + width * k, width)
            if len(entry) < width or not struct.unpack(form, entry)[0]:
                break
            value = struct.unpack(form, entry)[0]
            if value & ordinal:
                name = f"{Path(dll).stem}_{value & ORDINAL_BITS}"
            else:
                address = pe.image_base + (value & 0x7FFFFFFF) + IMPORT_HINT_BYTES
                name = pe.read(address, IMPORT_NAME_BYTES).split(b"\0", 1)[0].decode("latin-1")
            out[pe.image_base + iat + width * k] = name if _IMPORT_NAME.fullmatch(name) else f"{Path(dll).stem}_{k}"
        at += IMPORT_DESCRIPTOR_BYTES
    return out


def rich_builds(data: bytes) -> list[tuple[int, int, int]]:
    """(product id, build number, count) of every tool the Rich header says built a part of the program."""
    at = _pe_header(data)
    end = data.find(b"Rich", RICH_START, at)
    if end < 0:
        return []
    key = data[end + 4:end + 8]
    # "DanS", XORed with the key, starts it: usually at 0x80, after the DOS stub, but a longer stub moves it
    start = data.rfind(bytes(a ^ b for a, b in zip(b"DanS", key)), 0, end)
    if start < 0:
        return []
    plain = bytes(byte ^ key[i % 4] for i, byte in enumerate(data[start:end]))
    out = []
    for entry in range(RICH_ENTRIES_AT, len(plain) - RICH_ENTRY_BYTES + 1, RICH_ENTRY_BYTES):
        comp, count = struct.unpack_from("<II", plain, entry)
        out.append((comp >> 16, comp & 0xFFFF, count))
    return out


def _version_key(version: str) -> tuple[int, ...]:
    return tuple(int(part) for part in version.split("."))


@dataclass
class Build:
    """What a Windows program says about how it was built (describe)."""
    machine: str  # X86, "64-bit (x64)"...
    version: str | None  # the Visual C++ that compiled the game's own code, "9.0"; None: the program doesn't say
    build: int | None  # that compiler's build number (the Rich header's); None: only the linker's version said
    whole_program: int = 0  # compiled files built for link-time code generation (/GL)
    compiled: int = 0  # every compiled file the Rich header counts
    wrapper: str | None = None  # the DRM or packer it's recognised by
    own: kits.OwnCompiler | None = None  # the user's own Visual C++ that builds it, when the packs' don't (own_copy)
    damaged: bool = False  # its headers say more than the file holds (headers_fit): it looks cut short or damaged

    @property
    def compiler(self) -> str:
        """Its name, release and build: "Visual C++ 2008 SP1 (9.0, build 30729)"."""
        if self.version is None:
            return "a compiler it doesn't name"
        detail = [self.version] if VISUAL_STUDIO[self.version] != self.version else []
        detail.append(f"build {self.build}" if self.build else "by its linker's version")
        return f"{product_name(self.version, self.build)} ({', '.join(detail)})"

    @property
    def packed(self) -> bool:
        return self.wrapper in PACKER_SECTIONS.values()

    @property
    def x64(self) -> bool:
        return self.machine == X64

    @property
    def builds(self) -> dict[tuple[str, int], str]:
        """The packs' compilers for its processor (RICH_BUILDS: 32-bit x86's; RICH_BUILDS_X64: x64's)."""
        return RICH_BUILDS_X64 if self.x64 else RICH_BUILDS

    @property
    def newer_than_pack(self) -> bool:
        return self.version is not None and \
            _version_key(self.version) > max(_version_key(version) for version, _ in self.builds)

    @property
    def stand_in(self) -> tuple[str, int] | None:
        """The packs' Visual C++ (a key of `builds`) that builds a game whose version they don't have: the nearest by
        year (2015's with 2017's, 2013's with 2010 SP1; a 64-bit game's, 2017's 64-bit one); None: they have its
        version, or it names none."""
        if self.version is None or any(version == self.version for version, _ in self.builds):
            return None
        return _nearest(self.version, self.builds)

    @property
    def pack_version(self) -> str:
        """The compiler packs' Visual C++ to build with: the program's own build, or the closest build of its version
        (the newest, when only its linker's version names it), or the nearest version the packs have (stand_in). The
        user's own copy of the build, when the packs have none of it. A 64-bit program builds with a 64-bit compiler."""
        if self.own is not None:
            return self.own.version
        same = [(build, name) for (version, build), name in self.builds.items() if version == self.version]
        if same:
            return min(same, key=lambda b: abs(b[0] - self.build) if self.build else -b[0])[1]
        return self.builds[self.stand_in] if self.stand_in else X64_DEFAULT if self.x64 else MSVC_DEFAULT

    @property
    def exact(self) -> bool:
        """The packs have the very build that compiled it."""
        return (self.version, self.build) in self.builds

    @property
    def mostly_whole_program(self) -> bool:
        """More than half of its compiled files were built for whole-program optimisation (/GL)."""
        return self.whole_program * 2 > self.compiled > 0

    def harness(self, ltcg: bool | None = None) -> bool:
        """Whether the game builds in harness mode (tools/ltcg.py): its units with a driver that defines HarnessEntry
        link with /GL and /LTCG, as an Xbox game's do. `ltcg`: the user's choice (None: from the Rich header; True:
        always; False: never). 64-bit games can't: the harness reads 32-bit x86 calling conventions."""
        return not self.x64 and ltcg is not False and (self.whole_program > 0 or ltcg is True)

    def summary(self) -> str:
        """What the program is, in one line, for the import's log."""
        made = (f"built with {self.compiler}" if self.version else
                "its Rich header and linker don't say which Visual C++ built it")
        glued = (f"{self.whole_program} of its {self.compiled} compiled files with whole-program optimisation (/GL)"
                 if self.whole_program else "no whole-program optimisation")
        return f"{self.machine}, {made}, {glued}, {f'wrapped in {self.wrapper}' if self.wrapper else 'no DRM or packer found'}"

    def blockers(self, ltcg: bool | None = None) -> list[str]:
        """Why decompdecomp can't start a project for this program, each with what it means: none, it can. `ltcg`: the
        user's answer to the import's link-time code generation question (None: from the Rich header)."""
        out = []
        if self.damaged:
            out.append(CUT_SHORT)
        if self.machine not in (X86, X64):
            out.append(f"it's a {self.machine} program, and decompdecomp starts PC games from 32-bit x86 and 64-bit "
                       "x64 ones, the processors Visual C++ games were built for")
        if self.packed:
            out.append(f"it's compressed with {self.wrapper}, so its code only appears when it runs, and decompdecomp "
                       "reads a program as it is on disk")
        elif self.wrapper:
            out.append(f"it's wrapped in {self.wrapper}, DRM that encrypts or hides its code: decompdecomp never removes "
                       "or gets around protection, so it works only on programs without it, such as a DRM-free release")
        # a game that is mostly LTCG builds in harness mode (forks/ltcg.py: each unit's driver, /GL and /LTCG); one
        # told not to, or a 64-bit one (whose harness the template can't build), is refused rather than left to agents
        # for weeks: most of it can't match on its own. A few such files (a library built with /GL) are left to
        # cannot_match's sentence
        if self.mostly_whole_program and not self.harness(ltcg):
            out.append(f"{self.whole_program} of its {self.compiled} compiled files were built with whole-program "
                       "optimisation (/GL and /LTCG): the linker made their code for the whole program at once, "
                       "inlining across files, so no file's code can be matched on its own")
        return out

    def cannot_match(self, ltcg: bool | None = None) -> list[str]:
        """Why a program decompdecomp does start can't match (all of it, or some): none, it can."""
        out = []
        # before 6.0 only the user's own copy builds it (no pack has one: its own word); 2015 builds with 2017's
        # without a word here: the same toolset's next version, much of its code the same (the import's log names
        # the compiler it builds with all the same); the user's own copy builds its own build exactly, so none of
        # this is news then
        if self.version is not None and self.own is None and _version_key(self.version) < (6, 0):
            out.append(f"it was built with {self.compiler}, which the compiler packs don't have: nothing matches until "
                       f"you set up your own Visual C++ {self.version} copy in Setup (the Visual C++ kit)")
        elif self.own is None and (near := self.stand_in):
            bits = "64-bit " if self.x64 else ""
            year, theirs = VISUAL_STUDIO[self.version], f"{Build(self.machine, *near).compiler}{bits and ', 64-bit'}"
            # (#278: the user's own copy of its version builds such a game, with the nearest build of it they have
            # (own_copy), and only with the copy's compiler for the game's width: kits/visualcpp.py reads each)
            own = (f"; or set up your own Visual C++ {year} copy with its {'64' if self.x64 else '32'}-bit compiler in "
                   "Setup (the Visual C++ kit)")
            if self.newer_than_pack:
                newest = "64-bit compiler decompdecomp has" if self.x64 else "decompdecomp has"
                out.append(f"it was built with {self.compiler}, newer than any {newest}: it builds with {theirs}, and "
                           f"what {year}'s compiler generates differently won't match until decompdecomp has it "
                           f"(ROADMAP.md, Newer Windows games){own}")
            elif _version_key(self.version)[0] != _version_key(near[0])[0]:
                out.append(f"it was built with {self.compiler}, and decompdecomp has no {bits}Visual C++ {year} "
                           f"yet: it builds with {theirs}, the nearest it has, so little of it matches until {year}'s "
                           f"comes (ROADMAP.md, Newer Windows games){own}")
        if self.whole_program and self.harness(ltcg):
            out.append(f"{self.whole_program} of its {self.compiled} compiled files were built with whole-program "
                       "optimisation (/GL): their functions match in harness mode (tools/ltcg.py), when their unit's "
                       "driver in harness/ calls them")
        elif self.whole_program:
            out.append(f"{self.whole_program} of its {self.compiled} compiled files were built with whole-program "
                       "optimisation (/GL): their functions can't match")
        return out


def _whole_program_plan():
    """pc.create's `plan` for a game built with whole-program optimisation (/GL): the template's LTCG setting and a
    driver skeleton per unit (forks/ltcg.py prepare), so each unit whose driver calls its functions builds in harness
    mode (tools/ltcg.py: /GL, /LTCG through Visual C++'s linker). The game's own compiler flags stay its own."""
    from ...forks import ltcg as ltcg_mode

    def plan(pe, functions) -> dict:
        return {"manifest": {"ltcg": True},
                "prepare": lambda root, groups: ltcg_mode.prepare(root, groups)}
    return plan


def _pack() -> list[str]:
    from . import MSVC_VERSIONS

    return [v.removeprefix("MSVC/") for v in MSVC_VERSIONS]


def _year(version: str) -> int:
    return int(m.group()) if (m := re.search(r"\d{4}", VISUAL_STUDIO[version])) else FIRST_YEAR


def _nearest(version: str, builds: dict = RICH_BUILDS) -> tuple[str, int]:
    """The key of `builds` (RICH_BUILDS: the packs' 32-bit compilers) nearest a Visual C++ by year (a tie: the newer),
    its newest build."""
    return min(builds, key=lambda vb: (abs(_year(vb[0]) - _year(version)), -_year(vb[0]), -vb[1]))


def own_copy(version: str | None, number: int | None, target: str) -> kits.OwnCompiler | None:
    """The user's own Visual C++ that should build a game the packs have no exact build for: the copy of its build,
    else the nearest build of the same version (Visual Studio's, "9.0"); none: they have no copy of that version.
    Only copies for the requested `target` ("x86" or "x64") participate, so the caller passes the program's
    architecture. A game that names only its linker's version (number None) takes the newest copy of it."""
    if target not in ("x86", "x64"):
        return None
    builds = RICH_BUILDS if target == "x86" else RICH_BUILDS_X64  # the exact downloadable builds for this target
    if version is None or (version, number) in builds:
        return None
    same = [(rich_version(c.build)[1], c) for c in kits.compilers((KIT,)) if c.build
            and c.version.endswith("-x64") == (target == "x64") and rich_version(c.build)[0] == version]
    if not same:
        return None
    return (min(same, key=lambda nc: (abs(nc[0] - number), -nc[0])) if number else max(same, key=lambda nc: nc[0]))[1]


def is_windows_program(head: bytes) -> bool:
    """Any Windows program: the console takes them all, so one it can't start is told exactly why (Build.blockers)."""
    return _pe_header(head) is not None


def describe(data: bytes) -> Build:
    """What the program's headers say about how it was built: its processor, the Visual C++ that compiled most of it
    (the Rich header's compilers, counted by file; without one, the linker's version), how much of it was built for
    link-time code generation, the DRM or packer its sections show, and whether its headers fit in the file."""
    at = _pe_header(data)
    if at is None:
        raise ForkError("this isn't a Windows program: PC games start from their .exe or a .dll")
    machine_id, count = struct.unpack_from("<HH", data, at + MACHINE_AT)
    opt_size = struct.unpack_from("<H", data, at + OPTIONAL_HEADER_SIZE_AT)[0]
    files: dict[tuple[str, int], int] = {}
    whole = 0
    rich = rich_builds(data)
    for product, number, n in rich:
        for version, compilers, glued in RICH_COMPILERS:
            if product in compilers or product in glued:
                if version == "14":
                    version = next(v for first, v in VC14_BUILDS if number >= first)
                files[version, number] = files.get((version, number), 0) + n
                whole += n if product in glued else 0
    linked = [k for k in files if k[1] in {number for product, number, _ in rich if product in RICH_LINKERS}]
    if linked:
        version, number = max(linked, key=files.get)
    elif files:
        by_version: dict[str, int] = {}
        for (version, _), n in files.items():
            by_version[version] = by_version.get(version, 0) + n
        version = max(by_version, key=by_version.get)
        number = max(k[1] for k in files if k[0] == version and files[k] * MAIN_BUILD_SHARE >= by_version[version])
    else:  # no Rich header (stripped, or a store's signature in its place): the linker's version names the toolset
        linker = data[at + OPTIONAL_HEADER_AT + LINKER_VERSION_AT:at + OPTIONAL_HEADER_AT + LINKER_VERSION_AT + 2]
        major, minor = linker if len(linker) == 2 else (0, 0)  # (a file cut short before it: headers_fit says so)
        # (Visual C++ 2.x's linker is 2.5x, 4.x's 3.0 to 4.2, 5.0's 5.0; a Rich header began with 6.0's tools)
        version = {2: "2.0", 3: "4.0", 4: f"4.{min(minor // 10, 2)}", 5: "5.0", 6: "6.0",
                   7: "7.1" if minor >= 10 else "7.0"}.get(major, f"{major}.{minor // 10 if major == 14 else 0}")
        version, number = (version if version in VISUAL_STUDIO else None), None
    first = at + OPTIONAL_HEADER_AT + opt_size
    names = [data[first + SECTION_HEADER_BYTES * i:first + SECTION_HEADER_BYTES * i + 8].rstrip(b"\0").decode("latin-1")
             for i in range(count)]
    known = {**WRAPPER_SECTIONS, **PACKER_SECTIONS}
    wrapper = next((known[name] for name in names if name in known), None)
    if wrapper is None and len(names) >= DENUVO_MIN_SECTIONS and \
            len({n for n in names if DENUVO_SECTION.fullmatch(n)}) >= DENUVO_MIN_NAMES:
        wrapper = "Denuvo"
    # (a copy of the user's own is read for the program's target, x86 or x64: kits/visualcpp.py reads both)
    machine = MACHINES.get(machine_id, f"machine type {machine_id:#x}")
    return Build(machine, version, number, whole, sum(files.values()), wrapper,
                 own_copy(version, number, "x64" if machine == X64 else "x86"), not headers_fit(data))


def program_compilers(data: bytes) -> list[tuple[str, int, str, bool]]:
    """The Visual C++ builds the Rich header says compiled the program's files: (the packs' version that builds them,
    as the console names it, how many files, "Visual C++ 6.0 SP5 (build 8966)", whether its pack is installed),
    most files first."""
    files: dict[tuple[str, int], int] = {}
    for product, number, n in rich_builds(data):
        for version, compilers, glued in RICH_COMPILERS:
            if product in compilers or product in glued:
                if version == "14":
                    version = next(v for first, v in VC14_BUILDS if number >= first)
                files[version, number] = files.get((version, number), 0) + n
    out = []
    machine = describe(data).machine  # (a 64-bit program's files build with a 64-bit compiler)
    for (version, number), n in sorted(files.items(), key=lambda item: -item[1]):
        built = Build(machine, version, number, own=own_copy(version, number, "x64" if machine == X64 else "x86"))
        try:
            installed = built.own is not None or toolchains.installed(compiler_pack(built.pack_version)) is not None
        except ForkError:
            installed = False
        out.append((f"MSVC/{built.pack_version}", n, built.compiler, installed))
    return out


def game_info(path: Path, ltcg: bool | None = None) -> dict:
    """The game's facts, after its headers say decompdecomp can start it (a ForkError says why not). `ltcg`: the
    user's answer to the import's link-time code generation question (None: from the Rich header)."""
    data = path.read_bytes()
    built = describe(data)
    if why := built.blockers(ltcg):
        raise ForkError(f"decompdecomp can't start this program: {'; and '.join(why)}.")
    pe = read_pe(data)
    stem = re.sub(r"[^a-z0-9]+", "", path.stem.lower()) or "game"
    version = built.pack_version
    exact = built.exact  # (the packs' very build, or a copy of the user's own of it)
    if built.version is None:
        why = ("the program doesn't say which Visual C++ built it; " +
               ("2017's 64-bit compiler is the only 64-bit one the compiler packs have" if built.x64 else
                "6.0 built most games of its time"))
    elif built.exact:
        why = f"it was built with {built.compiler}"
    elif built.own is not None:  # a build of the user's own: the very one, or the nearest of that Visual C++
        same = rich_version(built.own.build)[1] == built.build
        exact = same
        why = (f"it was built with {built.compiler}; your newest copy of it, {built.own.name}, builds it" if not built.build
               else f"it was built with {built.compiler}; {built.own.name} builds it" if same else
               f"it was built with {built.compiler}; the nearest of your copies is {built.own.name}")
    elif _version_key(built.version) < (6, 0):  # Visual C++ 2.x to 5.0: no pack, only the user's own copy (#137)
        why = (f"it was built with {built.compiler}, and no compiler pack has that Visual C++: set up your own Visual "
               f"C++ {built.version} copy in Setup (Visual C++, your own copy); until then the closest the packs have is")
    else:  # another update of its version (the packs have the common ones), or a version they don't have yet
        why = f"it was built with {built.compiler}; the closest the compiler packs have is"
    return {"platform": "pc", "id": stem, "title": path.stem, "region": "PC", "sha1": hashlib.sha1(data).hexdigest(),
            "timestamp": pe.timestamp, "compiler": version, "compiler_why": why, "summary": built.summary(),
            "cannot_match": built.cannot_match(ltcg), "exact": exact, "ltcg": built.harness(ltcg),
            "modern_eh": built.own is not None and _version_key(built.version) >= (8, 0),
            "target": "x64" if built.machine == MACHINES[X64_MACHINE] else "x86"}

# ---------------------------------------------------------------------------------------------------- the game's DLLs
# Many games keep much of their code in DLLs of their own beside the .exe (#12: a 2010 racing game's .exe is small;
# an engine and its game logic are two DLLs). Each is a program of the project: its source files in a folder of its
# name, its functions delinked from it. DLLs are relocatable, and many prefer the same address (0x10000000, the
# linker's default): the first keeps its own, a later one that would overlap the program or a DLL before it is moved
# by its base relocations to the next free 64 KiB, as Windows' loader moves it. So no two functions or data share an
# address, and func_<address> and D_<address> stay names no two programs have.
DLL_GRANULARITY = 0x10000  # where Windows puts a DLL it moves: its allocation granularity
MODULE_DEPTH = 2  # folders below the game's a DLL is looked for in (a game's own: <game>/<mod>/dlls/)
# the COFF header's flags: linked /FIXED (it can't move); a DLL
CHARACTERISTICS_AT, RELOCS_STRIPPED, IMAGE_FILE_DLL = 18, 0x0001, 0x2000
EXPORT_DIRECTORY_BYTES, MAX_EXPORTS = 40, 65536
MODULE_YEAR = 365 * 24 * 3600
PLAUSIBLE_TIMESTAMPS = (788918400, 2208988800)  # 1995 to 2040: a build's time (reproducible builds hash it instead)
RUNTIME, STAND_IN, MIDDLEWARE, PROTECTION, PLUGIN = "runtime", "stand-in", "middleware", "protection", "plugin"
LATER, NO_ROOM, NOT_PROGRAM, OTHER_MACHINE = "later", "no room", "not a program", "other processor"
DAMAGED = "damaged"
# what's not the game's own, by the DLL's name: what Windows and Visual C++ install, what a wrapper or a fix replaces
# (in a game's folder a ddraw.dll is dgVoodoo's or a widescreen fix's: the real one is Windows'), licensed middleware
# (sound, video, physics, a store's SDK) and copy protection
OTHERS_DLLS = (
    (RUNTIME, re.compile(r"msvc[rp]\w*|msvcirt|mfc\d+\w*|vcruntime\w*|ucrtbased?|api_ms_win_\w*|concrt\w*|vcomp\w*"
                         r"|atl\d+|msvbvm\w*|unicows|vcamp\w*|vccorlib\w*")),
    (STAND_IN, re.compile(r"d3d\w*|ddraw|dinput8?|dsound|dxgi|xinput\w*|x3daudio\w*|xaudio\w*|winmm|version|dbghelp"
                          r"|opengl32|glu32|wsock32|ws2_32|msacm32|dplayx|dsetup\w*|xlive|gdiplus|comctl32|wininet"
                          r"|winhttp|kernel32|user32|gdi32|advapi32|ole32|oleaut32|shell32|msvfw32|avifil32")),
    (MIDDLEWARE, re.compile(r"binkw32|bink2w32|binkawin|smackw32|mss\w*|mp3dec|fmod\w*|bass\w*|eax\w*|ogg|vorbis\w*"
                            r"|libogg\w*|libvorbis\w*|theora\w*|openal32|wrap_oal|soft_oal|physx\w*|nvcuda|cudart\w*"
                            r"|cg|cggl|cgd3d\w*|steam_api\w*|steamclient\w*|galaxy\w*|discord\w*|sdl\d*(_\w+)?"
                            r"|libcef|chromehtml|icu\w*|avcodec\w*|avformat\w*|avutil\w*|swscale\w*|swresample\w*"
                            r"|zlib\w*|libpng\w*|jpeg\w*|ijl\d+|lua\d*\w*|python\d+\w*|granny2|iconv|xvid\w*|divx\w*"
                            r"|a3dapi|nvapi\w*|gfsdk\w*|amd_ags\w*|crashrpt\w*|bugsplat\w*|havok\w*|speedtree\w*"
                            r"|scaleform\w*|awesomium\w*|gameux\w*|wmvcore|quartz")),
    (PROTECTION, re.compile(r"drvmgt|dvm|secdrv|pbsv|pbcl|pbag|cdac\w*|starforce\w*|protect\w*")),
)
LEFT_OUT = {
    RUNTIME: "Microsoft's C and C++ runtime or Windows' own: they come with Visual C++ and Windows, not with the game",
    STAND_IN: "named as Windows' own (DirectX, input, sound): in a game's folder, a wrapper or a fix someone added, as "
              "the real one comes with Windows",
    MIDDLEWARE: "middleware the game licensed (sound, video, physics, a store's SDK), not the game's own code",
    PROTECTION: "copy protection's: decompdecomp never works on protection",
    PLUGIN: "ASI plugins: mods an ASI loader puts into the game (or a sound library's codecs), not the game's own code",
    LATER: "built a year or more after the program: a mod's, a fix's or a launcher's, not the game's own",
    NO_ROOM: "their addresses are the program's or another DLL's, and without base relocations they can't move",
    NOT_PROGRAM: "not 32-bit x86 or 64-bit x64 Windows programs decompdecomp reads",
    DAMAGED: "cut short or damaged: their headers say more than the file holds",
    OTHER_MACHINE: "built for another processor than the program (a 32-bit DLL beside a 64-bit program, or the other "
                   "way): the game's program can't load them",
}


@dataclass
class Module:
    """One of the game's own DLLs, as the project has it."""
    path: Path  # the user's copy
    rel: str  # where it is in the game's folder: "valve/dlls/hl.dll"
    name: str  # its source files' folder, src/auto/<name>/
    pe: PE  # at the address the project gives it
    built: Build
    preferred: int  # the address its header prefers


@functools.cache
def _delink_tool():
    """The project's tools/delink.py (standard library only), whose rebase and programs the analysis shares."""
    spec = importlib.util.spec_from_file_location("decompdecomp_pc_delink", TEMPLATE / "tools" / "delink.py")
    tool = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(tool)
    return tool


def rebase(data: bytes, base: int) -> bytes:
    return _delink_tool().rebase(data, base)


def unit_module(unit: str) -> str:
    """The program a unit is of: its folder, a DLL's name ("" for the .exe's)."""
    return _delink_tool().module(unit)


def module_name(path: Path) -> str:
    """The folder of a DLL's source files, src/auto/<name>/, by its file's name: one rule for a DLL beside a game's
    .exe and for one a project was started from, so its files are in the same place in both. A name whose folder
    agents may not write in, or that isn't searched (config.dll, tools.dll), gets an underscore."""
    name = re.sub(r"[^a-z0-9_]+", "_", path.stem.lower()).strip("_") or "dll"
    return f"{name}_" if name in FORBIDDEN_PARTS | NOT_SEARCHED else name


def export_name(raw: str) -> str | None:
    """The real name of what a DLL exports as `raw`: a C name as it is, a decorated one bare (_Init@4 is Init), a
    C++ function by its name and a method by its class's too (?start@App@@QAEXXZ is App::start, as tools/names.py
    reads it); None: none to write (an operator, a constructor, a template's)."""
    if raw.startswith("?"):
        word, _, rest = raw[1:].partition("@")
        scopes = [] if rest.startswith("@") else rest.split("@@", 1)[0].split("@")[::-1]
        return "::".join([*scopes, word]) if all(_IDENT.fullmatch(n) for n in (*scopes, word)) else None
    m = re.fullmatch(r"[_@]?([A-Za-z_][A-Za-z0-9_]*)(?:@\d+)?", raw)
    return m.group(1) if m else None


def exports(pe: PE) -> dict[int, str]:
    """Address -> the name a DLL exports it by, from its export table (export_name); forwarded exports (code of
    another DLL) left out."""
    rva, size = pe.directory(EXPORTS)
    table = pe.read(pe.image_base + rva, EXPORT_DIRECTORY_BYTES) if rva else b""
    if len(table) < EXPORT_DIRECTORY_BYTES:
        return {}
    _, _, _, _, _, _, count, named, functions, names, ordinals = struct.unpack("<IIHHIIIIIII", table)
    out = {}
    for k in range(min(named, MAX_EXPORTS)):
        word, number = pe.read(pe.image_base + names + 4 * k, 4), pe.read(pe.image_base + ordinals + 2 * k, 2)
        if len(word) < 4 or len(number) < 2 or (index := struct.unpack("<H", number)[0]) >= count:
            continue
        target = struct.unpack("<I", pe.read(pe.image_base + functions + 4 * index, 4).ljust(4, b"\0"))[0]
        raw = pe.read(pe.image_base + struct.unpack("<I", word)[0], IMPORT_NAME_BYTES).split(b"\0", 1)[0]
        name = export_name(raw.decode("latin-1"))
        if name and target and not rva <= target < rva + size:
            out.setdefault(pe.image_base + target, name)
    return out


def program_in(folder: Path) -> Path | None:
    """The game's program in a folder the user pointed at: the biggest x86 or x64 .exe in it decompdecomp can start
    (a launcher, a tool or an uninstaller is smaller than the game), else the biggest it can't (whose import then says
    why); None: no Windows program in it."""
    found = []
    for path in sorted(folder.glob("*")):
        if path.suffix.lower() == ".exe" and path.is_file():
            with open(path, "rb") as f:
                head = f.read(PE_PROBE_BYTES)
            if is_windows_program(head):
                data = path.read_bytes()
                found.append((not is_pe(head) or bool(describe(data).blockers()), -len(data), path))
    return min(found)[2] if found else None


def _others(path: Path) -> str | None:
    """Why a DLL isn't the game's own, by its name; None: nothing says so."""
    if path.suffix.lower() == ".asi":
        return PLUGIN
    stem = path.stem.lower().replace("-", "_")  # (avcodec-53, api-ms-win-crt-heap-l1-1-0)
    return next((why for why, names in OTHERS_DLLS if names.fullmatch(stem)), None)


def _overlaps(start: int, size: int, taken: list[tuple[int, int]]) -> tuple[int, int] | None:
    return next(((a, b) for a, b in taken if start < b and a < start + size), None)


def find_modules(game: Path, main: PE) -> tuple[list[Module], list[tuple[str, str]]]:
    """The game's own DLLs beside its program `game` (in its folder and MODULE_DEPTH below, not in a folder with a
    program of its own: a launcher's, a tool's, an installer's), each at the address the project gives it, in the
    order Windows would load them (the game's folder first); and (where, why) of each DLL left out: someone else's by
    its name (OTHERS_DLLS), an ASI plugin, one the import can't start (Build.blockers), or built long after the
    program (a mod's or a fix's)."""
    top = game.parent
    taken = [(main.image_base, main.image_base + main.image_size)]
    found: list[Module] = []
    left_out: list[tuple[str, str]] = []
    names = {""}
    candidates = [p for depth in range(MODULE_DEPTH + 1) for p in sorted(top.glob("/".join(["*"] * (depth + 1))),
                                                                         key=lambda p: p.as_posix().lower())
                  if p.suffix.lower() in (".dll", ".asi") and p.is_file()]
    for path in candidates:
        rel = path.relative_to(top)
        folders = [top.joinpath(*rel.parts[:k]) for k in range(1, len(rel.parts))]
        if any(f.name.startswith(".") or any(p.suffix.lower() == ".exe" for p in f.iterdir()) for f in folders):
            continue
        if why := _others(path):
            left_out.append((rel.as_posix(), why))
            continue
        data = path.read_bytes()
        if not is_pe(data[:PE_PROBE_BYTES]):
            left_out.append((rel.as_posix(), NOT_PROGRAM))
            continue
        built = describe(data)
        if built.damaged:
            left_out.append((rel.as_posix(), DAMAGED))
            continue
        if blockers := built.blockers():
            left_out.append((rel.as_posix(), "; ".join(blockers)))
            continue
        pe = read_pe(data)
        if pe.x64 != main.x64:
            left_out.append((rel.as_posix(), OTHER_MACHINE))
            continue
        stamps = (main.timestamp, pe.timestamp)
        if all(PLAUSIBLE_TIMESTAMPS[0] < t < PLAUSIBLE_TIMESTAMPS[1] for t in stamps) and \
                pe.timestamp - main.timestamp > MODULE_YEAR:
            left_out.append((rel.as_posix(), LATER))
            continue
        base, preferred = pe.image_base, pe.image_base
        while (hit := _overlaps(base, pe.image_size, taken)) is not None:
            base = -(-hit[1] // DLL_GRANULARITY) * DLL_GRANULARITY
        if base != preferred:
            if pe.fixed or not pe.directory(BASE_RELOCATIONS)[1]:
                left_out.append((rel.as_posix(), NO_ROOM))
                continue
            pe = read_pe(rebase(data, base))
        taken.append((base, base + pe.image_size))
        name = module_name(path)
        while name in names:
            name += "_"
        names.add(name)
        found.append(Module(path, rel.as_posix(), name, pe, built, preferred))
    return found, left_out


def left_out_lines(left_out: list[tuple[str, str]]) -> list[str]:
    """What the import log says of the DLLs left out: a line for each reason, naming them."""
    reasons = dict.fromkeys(why for _, why in left_out)
    return [f"left out, {LEFT_OUT.get(why, why)}: {', '.join(rel for rel, w in left_out if w == why)}"
            for why in reasons]


def missing(root: Path, version: str) -> list[str]:
    """The user's copies a project's programs need that aren't in it (yet): its .exe (or the DLL it's of), its DLLs."""
    try:
        info = json.loads((root / "config" / version / "functions.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [exe for exe, _, _ in _delink_tool().programs(info).values() if not (root / exe).is_file()]


class Programs:
    """A project's programs as one address space (the .exe and the game's DLLs, at the addresses the project gives
    them, which no two share), for what reads code and data by address only: the classes and struct layouts."""

    def __init__(self, pes):
        self.pes = list(pes)
        self.x64 = any(pe.x64 for pe in self.pes)  # (a game's programs are all of one processor: find_modules)

    def program_at(self, addr: int) -> PE | None:
        return next((pe for pe in self.pes if pe.section_at(addr) is not None), None)

    def section_at(self, addr: int) -> Section | None:
        pe = self.program_at(addr)
        return None if pe is None else pe.section_at(addr)

    def read(self, addr: int, n: int) -> bytes:
        pe = self.program_at(addr)
        return b"" if pe is None else pe.read(addr, n)


def program(root: Path, path: str, base: int | None) -> PE:
    """One program of a project, at the address the project gives it (`base`: None, the one its header prefers)."""
    data = (root / path).read_bytes()
    return read_pe(data if base is None else rebase(data, base))


def programs(root: Path, info: dict) -> dict[str, PE]:
    """Each program of a project (functions.json's `info`) by its source files' folder ("" for the .exe), the one it
    was started from first, at the address the project gives it."""
    return {name: program(root, path, base) for name, (path, _, base) in _delink_tool().programs(info).items()}


# ---------------------------------------------------------------------------------------------------- analysis


@dataclass
class Function:
    addr: int
    size: int
    name: str  # the symbol, decorated as MSVC decorates the C name
    relocs: list[tuple[int, int, str | None, int]] = field(default_factory=list)  # (offset, type, symbol, addend)
    unit: str = ""  # its source file (functions.json's unit), once the project has them


def decorate(name: str, convention: str, purge: int, params: int) -> str:
    """The symbol MSVC makes for a C function: _f (__cdecl), _f@8 (__stdcall), @f@8 (__fastcall). __thiscall
    functions (C++ methods, `this` in ecx) are written in C as __fastcall with an unused second argument (edx).
    A purge Ghidra couldn't work out comes as 2147483647 (it made `_func_0001190E@2147483647` on an Xbox program):
    no function pops that many bytes, so it counts as none."""
    if not 0 <= purge <= 0xFFFF:
        purge = 0
    if convention == "__thiscall":
        return f"@{name}@{purge + 8}"
    if convention == "__fastcall":
        return f"@{name}@{purge + 4 * min(max(params, 1), 2)}"
    if purge > 0:
        return f"_{name}@{purge}"
    return f"_{name}"


def symbol_of(pe: PE, name: str, convention: str = "", purge: int = 0, params: int = 0) -> str:
    """The symbol MSVC makes for a C function of this program: decorated on 32-bit x86 (decorate); a 64-bit program's
    are its C names as they are (x64 has one calling convention, and no underscore in front)."""
    return name if pe.x64 else decorate(name, convention, purge, params)


def data_symbol(pe: PE, addr: int) -> str:
    """The symbol of the program's data at an address: _D_00402034 (C's D_00402034, as MSVC decorates it on 32-bit
    x86), D_140003000 on x64."""
    return f"{'' if pe.x64 else '_'}D_{addr:08X}"


def import_symbol(pe: PE, name: str) -> str:
    """The symbol of an import's slot in the import address table, as the compiler refers to it: __imp__Sleep (32-bit
    x86, where a C name has an underscore in front), __imp_Sleep (x64); a C++ name's with one underscore on both
    (?start@App@@QAEXXZ, a method a DLL exports: __imp_?start@App@@QAEXXZ), as a decorated name has none to double."""
    return f"__imp_{'' if pe.x64 or name.startswith('?') else '_'}{name}"


def reader(pe: PE):
    """capstone, reading the program's code: 32-bit x86, or x64 for a 64-bit program."""
    md = capstone.Cs(capstone.CS_ARCH_X86, capstone.CS_MODE_64 if pe.x64 else capstone.CS_MODE_32)
    md.detail = True
    return md


def _disasm(md, code: bytes, addr: int):
    """Instructions, stopping at bytes that don't decode."""
    return md.disasm(code, addr)


# ---------------------------------------------------------------------------------------------- 64-bit programs (x64)
# A 64-bit program says where its functions are: its exception directory (.pdata) has an entry for every function
# that touches the stack or calls another (Windows unwinds through them), its start, its end and its unwind
# information. So the analysis takes those extents as they are, Ghidra only naming them (and finding the functions
# between them: the leaf functions, which have no entry, the import thunks, the unwind funclets), instead of guessing
# them as on 32-bit x86. A function Visual C++ split in parts has an entry per part, each after the first chained to
# it (UNWIND_CHAINED): they're joined. The jump tables of a switch are in the function's extent: tables of addresses
# relative to the image base (RVAs), read through a register holding __ImageBase (`lea rdx, [__ImageBase]; mov ecx,
# [rdx + rax*4 + <table>]`). C++ exception handling's funclets (catch blocks, the code that destroys a function's
# local objects) are in .text$x, after the program's code, as on 32-bit; the function's own exception data (its
# FuncInfo) names each one, so they're set aside exactly (funclets_x64).
RUNTIME_FUNCTION_BYTES = 12  # (start, end, unwind information), each an address relative to the image base
UNWIND_HANDLER, UNWIND_CHAINED = 0x3, 0x4  # an unwind information's flags (its first byte's top 5 bits)
UNWIND_FLAGS_SHIFT, UNWIND_CODES_AT, UNWIND_CODE_BYTES = 3, 4, 2
MAX_UNWIND_CHAIN = 32  # a broken chain stops here
CXX_MAGIC = range(0x19930520, 0x19930523)  # a FuncInfo's first word (Visual C++'s exception data; low 29 bits)
FUNC_INFO_BYTES, UNWIND_MAP_ENTRY_BYTES, TRY_BLOCK_BYTES, HANDLER_TYPE_BYTES = 28, 8, 20, 20
MAX_EH_ENTRIES = 4096  # a FuncInfo with more states or catch blocks than this isn't one
MAX_SCOPES = 256  # an __except or __finally scope table (__C_specific_handler's) with more than this isn't one
SCOPE_BYTES = 16  # (try start, try end, filter or __finally block, __except block or 0)
FUNCTION_ALIGN_X64 = 16
# AMD64 COFF relocation types (a 64-bit program's code): ADDR64 a pointer, ADDR32 a 32-bit address, ADDR32NB an
# address relative to the image base (Visual C++'s tables, read through __ImageBase), REL32 an address relative to
# the end of the 4 bytes (rip-relative), REL32_1 to REL32_5 when 1 to 5 bytes of the instruction follow them (an
# immediate: `mov dword ptr [rip + x], 5` is REL32_4)
ADDR64, ADDR32, ADDR32NB, REL32_64 = 1, 2, 3, 4
REL32_64_LAST = REL32_64 + 5
IMAGE_BASE_SYMBOL = "__ImageBase"  # the linker's symbol for the image base


def pdata(pe: PE) -> list[tuple[int, int, int]]:
    """The program's exception directory (.pdata): (start, end, unwind information's address) of every function and
    part of one that has an entry, as the program has them."""
    rva, size = pe.directory(EXCEPTIONS)
    table = pe.read(pe.image_base + rva, size) if rva else b""
    out = []
    for k in range(len(table) // RUNTIME_FUNCTION_BYTES):
        start, end, unwind = struct.unpack_from("<III", table, RUNTIME_FUNCTION_BYTES * k)
        if start and end > start:
            out.append((pe.image_base + start, pe.image_base + end, pe.image_base + unwind))
    return out


def _unwind(pe: PE, unwind: int) -> tuple[int, int]:
    """An unwind information's flags, and where what follows its unwind codes is (a chained entry's parent, or the
    exception handler and its data)."""
    head = pe.read(unwind, UNWIND_CODES_AT)
    if len(head) < UNWIND_CODES_AT:
        return 0, 0
    codes = head[2]
    return head[0] >> UNWIND_FLAGS_SHIFT, unwind + UNWIND_CODES_AT + UNWIND_CODE_BYTES * (codes + (codes & 1))


def _chained_to(pe: PE, unwind: int) -> int | None:
    """The start of the entry a chained entry's unwind information continues (the function's first part), or None:
    not a chained one. An address with its lowest bit set is itself the parent's entry (older linkers)."""
    if unwind & 1:
        parent = pe.read(unwind - 1, 4)
        return pe.image_base + struct.unpack("<I", parent)[0] if len(parent) == 4 else None
    flags, after = _unwind(pe, unwind)
    if not flags & UNWIND_CHAINED:
        return None
    parent = pe.read(after, 4)
    return pe.image_base + struct.unpack("<I", parent)[0] if len(parent) == 4 else None


def pdata_extents(pe: PE) -> list[tuple[int, int]]:
    """(start, end) of every function .pdata has, in address order, each of a function's chained parts joined to it
    where it follows it (with nothing between them but padding). A part that doesn't follow its function (a
    whole-program optimised one's cold code, moved away) stays a function of its own."""
    entries = sorted(pdata(pe))
    unwind_of = {start: unwind for start, _, unwind in entries}

    def first_part(start: int) -> int:
        for _ in range(MAX_UNWIND_CHAIN):
            parent = _chained_to(pe, unwind_of[start])
            if parent is None or parent == start or parent not in unwind_of:
                break
            start = parent
        return start
    out: list[tuple[int, int]] = []
    firsts: list[int] = []
    for start, end, _ in entries:
        first = first_part(start)
        if out and first != start and firsts[-1] == first and out[-1][1] <= start and \
                not pe.read(out[-1][1], start - out[-1][1]).strip(b"\xcc\x90"):
            out[-1] = (out[-1][0], max(end, out[-1][1]))
            continue
        out.append((start, end))
        firsts.append(first)
    return out


def funclets_x64(pe: PE) -> set[int]:
    """Where the program's exception-handling funclets start (catch blocks, the code that destroys a function's
    objects when an exception passes, __finally blocks and __except filters), as the exception data of the functions
    they belong to names them: a C++ function's FuncInfo (__CxxFrameHandler3's, and __GSHandlerCheck_EH's, which
    checks the /GS cookie first: its unwind map's actions and its catch blocks' handlers), or a scope table
    (__C_specific_handler's: __try's filters and __finally blocks). Compiling the function makes them; no C of their
    own does."""
    found: set[int] = set()
    for _, _, unwind in pdata(pe):
        flags, after = _unwind(pe, unwind)
        if not flags & UNWIND_HANDLER or flags & UNWIND_CHAINED:
            continue
        data = pe.read(after + 4, 4)  # (after the handler's address: its data)
        if len(data) < 4:
            continue
        found |= _cxx_funclets(pe, pe.image_base + struct.unpack("<I", data)[0]) or _scope_funclets(pe, after + 4)
    return found


def _cxx_funclets(pe: PE, info: int) -> set[int]:
    """The funclets a FuncInfo names (none: it isn't one)."""
    head = pe.read(info, FUNC_INFO_BYTES)
    if len(head) < FUNC_INFO_BYTES:
        return set()
    magic, states, unwind_map, tries, try_map = struct.unpack_from("<IiIII", head)
    if magic & 0x1FFFFFFF not in CXX_MAGIC or not 0 <= states <= MAX_EH_ENTRIES or tries > MAX_EH_ENTRIES:
        return set()
    out = set()
    for k in range(states):
        action = pe.read(pe.image_base + unwind_map + UNWIND_MAP_ENTRY_BYTES * k + 4, 4)
        if len(action) == 4 and (rva := struct.unpack("<I", action)[0]):
            out.add(pe.image_base + rva)
    for t in range(tries):
        block = pe.read(pe.image_base + try_map + TRY_BLOCK_BYTES * t, TRY_BLOCK_BYTES)
        if len(block) < TRY_BLOCK_BYTES:
            break
        catches, handlers = struct.unpack_from("<iI", block, 12)
        for c in range(min(max(catches, 0), MAX_EH_ENTRIES)):
            handler = pe.read(pe.image_base + handlers + HANDLER_TYPE_BYTES * c + 12, 4)
            if len(handler) == 4 and (rva := struct.unpack("<I", handler)[0]):
                out.add(pe.image_base + rva)
    return {a for a in out if (s := pe.section_at(a)) is not None and s.code}


def _scope_funclets(pe: PE, table: int) -> set[int]:
    """The filters and __finally blocks a scope table names (none: it isn't one, or its handlers are all
    EXCEPTION_EXECUTE_HANDLER, 1)."""
    head = pe.read(table, 4)
    count = struct.unpack("<I", head)[0] if len(head) == 4 else 0
    if not 0 < count <= MAX_SCOPES:
        return set()
    out = set()
    for k in range(count):
        scope = pe.read(table + 4 + SCOPE_BYTES * k, SCOPE_BYTES)
        if len(scope) < SCOPE_BYTES:
            return set()
        start, end, handler, _ = struct.unpack("<IIII", scope)
        code = pe.section_at(pe.image_base + handler) if handler > 1 else None
        if not start <= end or handler > 1 and (code is None or not code.code):
            return set()  # (not a scope table: GS data, another handler's)
        if handler > 1:
            out.add(pe.image_base + handler)
    return out


def _image_base_registers(ins, pe: PE, held: set[int]) -> None:
    """Keeps `held`, the registers that hold __ImageBase (`lea rdx, [rip + <the image base>]`), up to date with an
    instruction, once its operands are read: `mov rax, [rax + rcx*8 + x]` reads through the __ImageBase rax held."""
    ops = ins.operands
    if not ops or ops[0].type != x86.X86_OP_REG:
        return
    if ins.id == x86.X86_INS_LEA and ops[1].mem.base == x86.X86_REG_RIP and \
            ins.address + ins.size + ops[1].mem.disp == pe.image_base:
        held.add(ops[0].reg)
        return
    _, written = ins.regs_access()
    held.difference_update(written)


def _tables_x64(md, pe: PE, start: int, limit: int, sweep: bool) -> tuple[int, int, list[int]]:
    """(where a 64-bit function's code ends, where its data ends, its jump tables' entries' offsets), for the function
    at `start`: up to `limit` (its .pdata end), or, with `sweep` (a function between .pdata's, which says nothing of
    where it ends), up to its last instruction: a ret or a jmp that nothing in it branches past (or an int3 after a
    call that never returns, which Visual C++ puts in the function), or the instruction before `limit`. A switch's
    tables follow its code: a table of RVAs into the function (its cases), read through __ImageBase with a scale of
    4, and a byte table of case numbers, with a scale of 1."""
    held: set[int] = set()
    tables, bytes_at = set(), set()
    furthest, last, calls_last, ended = start, None, False, None
    for ins in _disasm(md, pe.read(start, limit - start), start):
        if (tables or bytes_at) and ins.address >= min(tables | bytes_at):
            ended = ins.address
            break
        for op in ins.operands:
            if op.type == x86.X86_OP_MEM and op.mem.base in held and ins.disp_size == 4 and \
                    ins.address < (at := pe.image_base + (op.mem.disp & 0xFFFFFFFF)) < limit:
                if op.mem.scale == 4:
                    tables.add(at)
                    k = at  # (its cases are branches)
                    while k + 4 <= limit and start <= (value := pe.image_base + struct.unpack(
                            "<I", pe.read(k, 4).ljust(4, b"\0"))[0]) < at:
                        furthest, k = max(furthest, value), k + 4
                elif op.mem.scale == 1:
                    bytes_at.add(at)
        _image_base_registers(ins, pe, held)
        if x86.X86_GRP_JUMP in ins.groups and ins.operands and ins.operands[0].type == x86.X86_OP_IMM and \
                start <= ins.operands[0].imm < limit:
            furthest = max(furthest, ins.operands[0].imm)
        last = ins
        if sweep and ins.address + ins.size > furthest and (
                ins.mnemonic in ("ret", "retf") or ins.id == x86.X86_INS_JMP or
                ins.id == x86.X86_INS_INT3 and calls_last):
            ended = ins.address + ins.size
            break
        calls_last = ins.id == x86.X86_INS_CALL
    if ended is None:
        ended = limit if not sweep else start if last is None else last.address + last.size
    code_end = min([ended, *tables, *bytes_at])
    data_end, entries = code_end, []
    for t in sorted(tables):
        at = t
        while at + 4 <= limit and (at == t or at not in tables | bytes_at):
            value = pe.image_base + struct.unpack("<I", pe.read(at, 4).ljust(4, b"\0"))[0]
            if not start <= value < code_end:
                break
            entries.append(at - start)
            at += 4
        data_end = max(data_end, at)
    for b in sorted(bytes_at):  # a byte table runs to the next table, or the padding before an aligned start
        at = b + 1
        while at < limit and at not in tables and \
                pe.read(at, -at % FUNCTION_ALIGN_X64 or FUNCTION_ALIGN_X64).strip(b"\xcc") != b"":
            at += 1
        data_end = max(data_end, at)
    if not sweep:
        data_end = max(data_end, limit)  # (.pdata's end: the tables are in it)
    return code_end, data_end, entries


def _analyse_x64(pe: PE, found: list[dict]) -> list[Function]:
    """analyse for a 64-bit program: each function's extent from .pdata (pdata_extents); between them, the
    functions it has no entry for, read one after another (_tables_x64's sweep), each starting where Ghidra found a
    function, where code calls or jumps to (or takes the address of) one, where a funclet starts, or after the last
    one's end and its padding. Ghidra names them where it knows their names (imports' thunks, exports)."""
    md = reader(pe)
    rows = {r["entry"]: r for r in found if (s := pe.section_at(r["entry"])) is not None and s.code}
    extents: dict[int, tuple[int, int, list[int]]] = {}
    for start, end in pdata_extents(pe):
        if (s := pe.section_at(start)) is not None and s.code:
            extents[start] = _tables_x64(md, pe, start, end, sweep=False)
    # (an incrementally linked program's thunk table, thunk_tables: up to the first function .pdata has, the rest of
    # the section if none; no function, nor are Ghidra's rows in it, the entry point's included)
    tables, thunks = thunk_tables(pe)
    rows = {a: r for a, r in rows.items() if not _in_table(tables, a)}
    starts = {a for a in set(rows) | funclets_x64(pe) | {pe.entry} if not _in_table(tables, a)}
    data: dict[int, int] = {}
    for start, (code_end, _, _) in extents.items():  # what the functions' code calls, jumps to or points at
        _code_references_x64(md, pe, start, code_end, starts, data)
    data = {at: end for at, end in data.items() if at not in starts}  # (a call or jump says it's code)
    ordered = sorted(starts | set(data))  # (the next start after an address, by bisect: a game has tens of thousands)
    for sec in (s for s in pe.sections if s.code):  # (up to what the loader maps: the file's alignment is no code)
        known = sorted((a, e) for a, (_, e, _) in extents.items() if sec.va <= a < sec.va + sec.loaded_size)
        bounds = [tables[sec.va], *(x for a, e in known for x in (a, e)), sec.va + sec.loaded_size]
        for lo, hi in zip(bounds[::2], bounds[1::2]):
            _sweep(md, pe, lo, hi, ordered, extents, data)
    names = {}
    for start in extents:
        r = rows.get(start, {})
        base = r.get("name", "")
        named = r.get("source") in ("IMPORTED", "USER_DEFINED") and _IDENT.fullmatch(base) and base != "entry"
        names[start] = base if named else f"func_{start:08X}"
    for start in extents:  # an import thunk by its import's name, once
        if (name := import_thunk(pe, start)) is not None and name not in names.values():
            names[start] = name
    return [Function(start, end - start, names[start],
                     _relocations(md, pe, start, code_end, end, entries, names, thunks))
            for start, (code_end, end, entries) in sorted(extents.items())]


# a register's whole 64-bit register, by name (ecx, cx and cl are rcx; r8d is r8)
_WHOLE_REGISTER = {**{n: f"r{x}x" for x in "abcd" for n in (f"{x}l", f"{x}h", f"{x}x", f"e{x}x", f"r{x}x")},
                   **{n: f"r{x}" for x in ("si", "di", "bp", "sp") for n in (x, f"{x}l", f"e{x}", f"r{x}")}}


def _whole_register(ins, reg: int) -> str | None:
    """The register's whole 64-bit register, by name; None where there is no register: a memory operand with an
    index and no base (`lea eax, [rcx*4 + 7]`, which compilers use to multiply and add) has capstone's
    X86_REG_INVALID as its base, which capstone has no name for."""
    name = ins.reg_name(reg)
    if not name:
        return None
    return _WHOLE_REGISTER.get(name, name.rstrip("bdw") if name[:1] == "r" and name[1:2].isdigit() else name)


def _code_references_x64(md, pe: PE, start: int, code_end: int, starts: set[int], data: dict[int, int]) -> None:
    """What a 64-bit function's code (`start` to `code_end`) says about the code sections: the functions it calls,
    jumps to or takes the address of (`lea rcx, [rip + f]`, a callback) into `starts`, and the data it reads there
    into `data` (its start -> its end): a read through rip (`mov eax, [rip + x]`), or a table, an address taken with
    lea and read through with an index (`lea rax, [rip + t]; mov eax, [rax + rdx*4]`) or read through __ImageBase.
    A compiler can put such a table past the function's .pdata end: it isn't a function."""
    held: set[int] = set()  # (the registers holding __ImageBase)
    taken: dict[str, int] = {}  # register -> the code address a lea put in it, until it's written or read through
    in_code = (lambda at: (s := pe.section_at(at)) is not None and s.code)
    for ins in _disasm(md, pe.read(start, code_end - start), start):
        for op in ins.operands:
            if op.type == x86.X86_OP_IMM and (x86.X86_GRP_CALL in ins.groups or x86.X86_GRP_JUMP in ins.groups):
                if in_code(op.imm):
                    starts.add(op.imm)
            elif op.type != x86.X86_OP_MEM or ins.id == x86.X86_INS_LEA and op.mem.base == x86.X86_REG_RIP:
                continue
            elif op.mem.base == x86.X86_REG_RIP:
                if in_code(at := ins.address + ins.size + op.mem.disp):
                    data[at] = max(data.get(at, at), at + op.size)
            elif (base := _whole_register(ins, op.mem.base)) in taken and op.mem.index != x86.X86_REG_INVALID:
                at = taken.pop(base)
                data[at] = max(data.get(at, at), _table_end_x64(pe, at, op.mem.scale, starts))
            elif op.mem.base in held and op.mem.index != x86.X86_REG_INVALID and ins.disp_size == 4 and \
                    in_code(at := pe.image_base + (op.mem.disp & 0xFFFFFFFF)) and not start <= at < code_end:
                data[at] = max(data.get(at, at), _table_end_x64(pe, at, op.mem.scale, starts))
        ops = ins.operands
        _image_base_registers(ins, pe, held)
        _, written = ins.regs_access()
        for reg in {_whole_register(ins, r) for r in written} & set(taken):
            starts.add(taken.pop(reg))  # (a lea's address that wasn't read through: a function's, a callback)
        if ins.id == x86.X86_INS_LEA and ops[1].mem.base == x86.X86_REG_RIP and \
                in_code(at := ins.address + ins.size + ops[1].mem.disp) and at != pe.image_base:
            taken[_whole_register(ins, ops[0].reg)] = at
    starts.update(taken.values())


def _table_end_x64(pe: PE, at: int, scale: int, starts: set[int]) -> int:
    """Where a table at `at` read with this scale ends: its entries are addresses in the code (8 bytes), or RVAs or
    offsets from the table into it (4 bytes), up to one that isn't or a function's start. A byte table's end isn't
    known: up to the next function's start (`at` itself here: _sweep goes on from the next start)."""
    if scale not in (4, 8):
        return at
    end = at
    while not (end != at and end in starts) and len(raw := pe.read(end, scale)) == scale:
        value = struct.unpack("<Q" if scale == 8 else "<I", raw)[0]
        targets = [value] if scale == 8 else [pe.image_base + value, at + struct.unpack("<i", raw)[0]]
        if not any((s := pe.section_at(v)) is not None and s.code and not at <= v <= end for v in targets):
            break
        end += scale
    return end


def _sweep(md, pe: PE, lo: int, hi: int, ordered: list[int], extents: dict, data: dict[int, int]) -> None:
    """The functions between `lo` and `hi` (between two of .pdata's), one after another, into `extents`: each from
    its start (past the padding before it) to its last instruction and its tables, or up to the next of `ordered`
    (the starts known and where the data the code reads starts, sorted). The data (`data`: start -> end) is no
    function's: the sweep goes on after it, or from the next start when its end isn't known. What each function it
    finds calls and reads joins them (_code_references_x64), as the .pdata functions' did."""
    starts = set(ordered) - set(data)
    at = lo
    while at < hi:
        if at in data:
            if data[at] > at:
                at = data[at]
            else:
                k = bisect.bisect_right(ordered, at)
                at = min(ordered[k], hi) if k < len(ordered) else hi
            continue
        rest = pe.read(at, hi - at)
        if not rest:
            return
        at += len(rest) - len(rest.lstrip(b"\xcc\x90\x00"))
        if at in data:
            continue
        # (a multi-byte nop aligning hand-written code, as the C runtime's assembly has: padding too)
        while at < hi and (ins := next(_disasm(md, pe.read(at, MAX_INSTRUCTION_BYTES), at), None)) is not None \
                and ins.id == x86.X86_INS_NOP and at not in starts:
            at += ins.size
            at += len(pe.read(at, hi - at)) - len(pe.read(at, hi - at).lstrip(b"\xcc\x90\x00"))
        if at >= hi:
            return
        k = bisect.bisect_right(ordered, at)
        limit = min(ordered[k], hi) if k < len(ordered) else hi
        code_end, end, entries = _tables_x64(md, pe, at, limit, sweep=True)
        if code_end <= at:  # (bytes that aren't instructions: none of a function's, up to the next start)
            if limit >= hi:
                return
            at = limit
            continue
        extents[at] = (code_end, end, entries)
        # what a function .pdata doesn't have reads and calls (a leaf's constant past its ret): as the others'
        called, read = set(starts), {}
        _code_references_x64(md, pe, at, code_end, called, read)
        for new in called - starts:
            if new not in data:
                starts.add(new)
                bisect.insort(ordered, new)
        for d, d_end in read.items():
            if d >= end and d not in starts:
                if d not in data:
                    bisect.insort(ordered, d)
                data[d] = max(data.get(d, d), d_end)
        at = end


def _full_reg(md, reg: int) -> str:
    """A register's 32-bit name: `al` and `ax` are eax, as a byte loaded into one indexes a table by the other."""
    name = md.reg_name(reg) or ""
    return {"al": "eax", "ah": "eax", "ax": "eax", "bl": "ebx", "bh": "ebx", "bx": "ebx", "cl": "ecx", "ch": "ecx",
            "cx": "ecx", "dl": "edx", "dh": "edx", "dx": "edx", "si": "esi", "di": "edi", "bp": "ebp"}.get(name, name)


_LOADS = frozenset({x86.X86_INS_MOV, x86.X86_INS_MOVZX, x86.X86_INS_MOVSX})


def _tables(md, pe: PE, start: int, code_end: int, limit: int) -> tuple[int, int, list[int]]:
    """(where the function's code ends, where its data ends, the jump table entries' offsets): MSVC puts a switch's
    jump table (and its byte index table) right after the function's code (a 64-bit one's: _tables_x64)."""
    if pe.x64:
        return _tables_x64(md, pe, start, code_end, sweep=False)
    tables, bytes_at = [], []
    # which byte table's byte each register holds now (a load puts it there, a plain `mov` moves it on, anything else
    # that writes the register ends it), and the byte tables a jump's index came from
    holds, indexing = {}, defaultdict(set)  # (indexing: byte table -> the jump tables it indexes; one byte table
    # can index several, `switch`es on one value)
    for ins in _disasm(md, pe.read(start, code_end - start), start):
        ops = ins.operands
        load = ins.id in _LOADS and len(ops) == 2 and ops[0].type == x86.X86_OP_REG
        gets = holds.get(_full_reg(md, ops[1].reg)) if load and ops[1].type == x86.X86_OP_REG else None
        for i, op in enumerate(ops):
            if op.type != x86.X86_OP_MEM or ins.disp_size != 4:
                continue
            disp = op.mem.disp & 0xFFFFFFFF
            if not start < disp < limit or disp <= ins.address:
                continue
            if op.mem.scale == 4 and ins.id == x86.X86_INS_JMP:
                tables.append(disp)
                if (b := holds.get(_full_reg(md, op.mem.index))) is not None:
                    indexing[b].add(disp)
            elif op.size == 1:
                bytes_at.append(disp)
                if load and i == 1:
                    gets = disp
        for reg in ins.regs_access()[1]:
            holds.pop(_full_reg(md, reg), None)
        if gets is not None:
            holds[_full_reg(md, ops[0].reg)] = gets
    code_end = min([code_end, *tables, *bytes_at])
    data_end, entries, cases = code_end, [], {}  # (cases: each jump table's entry count)
    for t in sorted(set(tables)):
        at = t
        while at + 4 <= limit and (at == t or at not in tables):  # (one table ends where the next one starts: its
            # entries were relocated twice, and the code rebuilt from the objects had them doubled)
            value = struct.unpack("<I", pe.read(at, 4).ljust(4, b"\0"))[0]
            if not start <= value < code_end:
                break
            entries.append(at - start)
            at += 4
        cases[t] = (at - t) // 4
        data_end = max(data_end, at)
    for b in sorted(set(bytes_at)):  # a byte table runs to the next function, less its padding
        tail = pe.read(b, limit - b).rstrip(b"\x90\xcc")
        if n := max((cases[t] for t in indexing.get(b, ())), default=0):
            # a byte table that indexes a jump table (the byte it loads is the jump's index) has every byte below that
            # table's entry count (the largest, of tables it indexes): the first one that isn't is past the table (an
            # x86 game: code that only a vtable reaches followed a byte table and was swallowed). Any other byte table
            # (a lookup) keeps its whole run
            tail = tail[:next((k for k, v in enumerate(tail) if v >= n), len(tail))]
        data_end = max(data_end, b + len(tail))
    return code_end, data_end, entries


def flow_end(md, pe: PE, start: int, limit: int) -> int:
    """Where a function's code ends, by following it: linear disassembly up to a ret, or an unconditional jump, that
    no earlier branch jumps past. A jump out of [start, limit) is a tail call and doesn't extend it, a switch's jump
    table extends it to its furthest case and ends the code (MSVC puts the tables after the code), and an int3 or
    bytes that don't decode end it too."""
    code = pe.read(start, limit - start)
    reach, table_at, end = start, None, start
    for ins in _disasm(md, code, start):
        if (table_at is not None and ins.address >= table_at) or ins.id == x86.X86_INS_INT3:
            break
        end = ins.address + ins.size
        ops = ins.operands
        imm = bool(ops) and ops[0].type == x86.X86_OP_IMM
        if ins.id == x86.X86_INS_JMP and ops and ops[0].type == x86.X86_OP_MEM and ops[0].mem.scale == 4 \
                and ops[0].mem.base == 0 and start < (ops[0].mem.disp & 0xFFFFFFFF) < limit:
            table = ops[0].mem.disp & 0xFFFFFFFF
            table_at = table if table_at is None else min(table_at, table)
            at = table
            while at + 4 <= limit:
                value = struct.unpack("<I", pe.read(at, 4).ljust(4, b"\0"))[0]
                if not start <= value < table:
                    break
                reach, at = max(reach, value), at + 4
        if imm and x86.X86_GRP_JUMP in ins.groups:
            target = ops[0].imm & 0xFFFFFFFF
            if start < target < limit:
                reach = max(reach, target)
            elif ins.id == x86.X86_INS_JMP and ins.address >= reach:
                break  # a tail call
        if ins.address >= reach and (ins.id in (x86.X86_INS_RET, x86.X86_INS_RETF) or (
                ins.id == x86.X86_INS_JMP and (not imm or ops[0].imm & 0xFFFFFFFF <= ins.address))):
            break  # nothing falls through: a ret, an indirect jump, or a jump back (a loop's or a shared tail)
    return end


def _flow_end(md, pe: PE, start: int, limit: int) -> int:
    """flow_end, reading a small window first and a bigger one only when the code reaches its end: the last
    function's surroundings run to its section's end, and reading all of that for each function was quadratic."""
    size = 0x1000
    while True:
        stop = min(limit, start + size)
        end = flow_end(md, pe, start, stop)
        if stop >= limit or end < stop - 16:
            return end
        size *= 8


def _code_end(md, pe: PE, start: int, ghidra_end: int, limit: int) -> int:
    """Where a function's code ends: Ghidra's end, moved past an instruction it cuts, and past code the function goes
    on with after a ret in its middle.
    - Ghidra's body for a function ending in a tail call (`jmp` to another function) can stop a byte short of the
      jmp's end, and the cut byte then decodes as garbage on the original's side only (seen in an Xbox game, against
      an LTCG harness that matched it).
    - Ghidra's end stops short when a function returns in the middle and goes on after it (code an earlier jump
      reaches): taken as the end, the rest became a false start. Only then does the function's own flow move the end:
      a function Ghidra ends at a call that doesn't return keeps its end, as what follows isn't its code."""
    last = None
    for ins in _disasm(md, pe.read(start, limit - start), start):
        if ins.address >= ghidra_end:
            break
        last = ins
    if last is None:
        return ghidra_end
    end = max(ghidra_end, min(last.address + last.size, limit))
    stops = last.id in (x86.X86_INS_RET, x86.X86_INS_RETF, x86.X86_INS_JMP)
    return max(end, _flow_end(md, pe, start, limit)) if stops and end < limit else end


# a bit mask's immediate is a number even when it equals an address, a function's start among them (`and edx,
# 0x10001010`); a compare or an add can take a real address (a function pointer, a table) and stays
_MASKS = frozenset({x86.X86_INS_AND, x86.X86_INS_OR, x86.X86_INS_XOR, x86.X86_INS_TEST})


def _mid_code(pe: PE, value: int, starts, start: int, end: int) -> bool:
    """An immediate that lands inside another function's code: a constant, not an address. Xbox programs load at
    0x10000, so flag masks like `and edx, 0x70000` fall inside .text (seen in an Xbox game; the LTCG harness,
    comparing numbers, matched where objdiff saw a relocation on one side). A real code address in an immediate is
    a function (a callback) or a label of the function itself."""
    sec = pe.section_at(value)
    return sec is not None and sec.code and value not in starts and not start <= value < end


def analyse(pe: PE, found: list[dict]) -> list[Function]:
    """Every function's extent, name and relocations, from Ghidra's function list (a 64-bit program's extents from
    its .pdata: _analyse_x64)."""
    if pe.x64:
        return _analyse_x64(pe, found)
    md = reader(pe)
    built = describe(pe.data)
    traps = built.version is not None and _version_key(built.version) >= NORETURN_TRAP_FROM
    rows: dict[int, dict] = {}
    for r in found:
        s = pe.section_at(r["entry"])
        if r.get("thunk") and import_thunk(pe, r["entry"]) is None or s is None or not s.code or \
                pe.offset(r["entry"]) is None or r["entry"] >= s.va + s.loaded_size:
            continue  # (a thunk to one of the program's own functions: part of the code it's in, as Ghidra found it;
            # and a row past what the loader maps, in the file's padding: no code)
        rows[r["entry"]] = r if not r.get("thunk") else {**r, "end": r["entry"] + THUNK_BYTES}
    # (an incrementally linked program's thunk table, thunk_tables: no function, nor are Ghidra's rows in it, the
    # thunks it didn't mark as thunks included; a call through one names the function it reaches)
    tables, thunks = thunk_tables(pe)
    rows = {a: r for a, r in rows.items() if not _in_table(tables, a)}
    for sec in pe.sections:  # code before the first function of a section is looked for as gaps after one are
        first = min((s for s in rows if sec.va <= s < sec.va + sec.loaded_size), default=None)
        begin = tables.get(sec.va, sec.va)  # (from after its thunk table)
        if sec.code and first is not None and (rest := pe.read(begin, first - begin).lstrip(b"\x90\xcc\x00")):
            if rest.strip(b"\x90\xcc\x00"):
                missed = first - len(rest)
                rows[missed] = _missed(md, missed, rest)
    starts = sorted(rows)
    i = 0
    extents: dict[int, tuple[int, int, list[int]]] = {}  # start -> (code end, end, jump table entries)
    while i < len(starts):
        start = starts[i]
        sec = pe.section_at(start)
        limit = min(starts[i + 1] if i + 1 < len(starts) else sec.va + sec.loaded_size, sec.va + sec.loaded_size)
        code_end = _code_end(md, pe, start, max(start + 1, min(rows[start].get("end", limit), limit)), limit)
        code_end, end, entries = _tables(md, pe, start, code_end, limit)
        if traps and end == code_end < limit and pe.read(end, 1) == b"\xcc" and \
                [i.mnemonic for i in _disasm(md, pe.read(start, code_end - start), start)][-1:] == ["call"]:
            # (a call can end a function only if it never returns: the int3 after it is the compiler's, not padding)
            code_end = end = end + 1
        gap = pe.read(end, limit - end)
        rest = gap.lstrip(b"\x90").lstrip(b"\xcc\x00")
        if rest and not rest.strip(b"\x90\xcc\x00") == b"":
            # code nobody calls directly (callbacks, vtables) that Ghidra didn't make a function: one of its own
            missed = limit - len(rest)
            rows[missed] = _missed(md, missed, rest)
            starts.insert(i + 1, missed)
            limit = missed
            gap = pe.read(end, limit - end)
        if gap and gap.strip(b"\x90") == b"" and i + 1 < len(starts):
            end = limit  # Visual C++ 6's own padding: part of the compiled function's section too, when a function
            # follows (the program's last keeps its own end, which the moved DLL's reanalysis test expects)
        extents[start] = (code_end, end, entries)
        i += 1

    names = {}
    for start, r in rows.items():
        base = r.get("name", "")
        named = r.get("source") in ("IMPORTED", "USER_DEFINED") and _IDENT.fullmatch(base) and base != "entry"
        names[start] = decorate(base if named else f"func_{start:08X}", r.get("convention", ""),
                                int(r.get("purge") or 0), int(r.get("params") or 0))
    for start, r in rows.items():  # an import thunk by its import's name (`_RtlUnwind@16`), once
        if r.get("thunk") and (symbol := _thunk_symbol(import_thunk(pe, start), r)) not in names.values():
            names[start] = symbol

    return [Function(start, extents[start][1] - start, names[start],
                     _relocations(md, pe, start, *extents[start], names, thunks)) for start in starts]


def _thunk_table(pe: PE, at: int, stop: int) -> dict[int, int]:
    """The `jmp` thunks a code section starting at `at` starts with, up to `stop`: each one's address -> where it
    jumps to. Padding may come before and between them; the first byte that's neither ends the table."""
    code, k, found = pe.read(at, stop - at), 0, {}
    while True:
        while k < len(code) and code[k] in b"\x90\xcc\x00":
            k += 1
        if code[k:k + 1] != b"\xe9" or k + 5 > len(code):
            break
        target = at + k + 5 + struct.unpack_from("<i", code, k + 1)[0]
        if (s := pe.section_at(target)) is None or not s.code:
            break
        found[at + k] = target
        k += 5
    return found


def thunk_tables(pe: PE) -> tuple[dict[int, int], dict[int, int]]:
    """An incrementally linked program's thunk table (Visual C++'s /INCREMENTAL, on with /DEBUG): its code starts
    with one, a `jmp rel32` to each function, which the program calls through (its entry point one of them). It's
    found from the bytes alone, as Ghidra marks some of the thunks but lists others as functions: a run from a code
    section's start of padding and at least two such jumps, each to code (_thunk_table), up to the first byte that's
    neither. Returns (each code section's start -> where its table ends, the start itself if it has none), which keeps
    the table out of the function list, and (each thunk's address -> where it jumps to), for a call through one to be
    named after the function it reaches (_relocations). A lone `jmp`, or one after a function, is a function (one
    Ghidra missed, or that is only a tail call), as before. On x64 the table is read up to the first function .pdata
    has, the rest of the section if none."""
    first = [a for a, _ in pdata_extents(pe)] if pe.x64 else []
    tables, thunks = {}, {}
    for sec in (s for s in pe.sections if s.code):
        stop = min([sec.va + sec.loaded_size, *(a for a in first if sec.va <= a < sec.va + sec.loaded_size)])
        found = _thunk_table(pe, sec.va, stop)
        if len(found) >= 2:  # (fewer are functions: a lone `jmp`, or one after a function)
            thunks.update(found)
            tables[sec.va] = max(found) + 5
        else:
            tables[sec.va] = sec.va
    return tables, thunks


def _in_table(tables: dict[int, int], at: int) -> bool:
    """Whether `at` is in one of the thunk `tables` (a code section's start -> its table's end)."""
    return any(start <= at < end for start, end in tables.items())


def _missed(md, at: int, rest: bytes) -> dict:
    """A function Ghidra didn't make at `at`, whose code is `rest` up to the next function: to the padding after it,
    but not its last instruction's zeros (a `ret 8` ends with one), or up to the int3s Visual C++ 2005 and later pad
    each function of a file with: what follows them is another function (inlined everywhere, so nothing calls it:
    Ghidra missed several in a row there)."""
    body = len(rest.rstrip(b"\x90\xcc\x00"))
    body = next((i.address + i.size for i in _disasm(md, rest, 0) if i.address + i.size >= body or (
        i.mnemonic in ("ret", "jmp") and rest[i.address + i.size:i.address + i.size + 1] == b"\xcc")), body)
    return {"entry": at, "end": at + body, "name": "", "source": "DEFAULT", "purge": 0, "convention": "__cdecl"}


def _called(target: int, thunks: dict[int, int], names: dict[int, str]) -> int:
    """Where a call or jump to `target` goes: through one of an incrementally linked program's thunks (`thunks`,
    thunk_tables) to the function it reaches, when the analysis has that one (`names`); else to `target` itself. The
    program calls each function through a `jmp` of its own, but what it calls is the function: the relocation names
    that function, as a call in C does."""
    return function if (function := thunks.get(target)) is not None and function in names else target


def _address(pe: PE, table: frozenset[int] | None, field: int, value: int) -> bool:
    """Whether the 4 bytes of a program's code at `field` hold `value` as an address: its base relocation table says
    so (PE.base_relocations: exactly the fields it lists, so a constant that happens to fall in the image isn't one
    and an address a mask or another function's code holds is); a program built without relocations has none (None),
    and there a value inside the image is taken for one."""
    return field in table if table is not None else pe.contains(value)


def _relocations(md, pe: PE, start: int, code_end: int, end: int, entries: list[int],
                 names: dict[int, str], thunks: dict[int, int]) -> list[tuple[int, int, str | None, int]]:
    """The relocations of the function from `start` to `end` (its code up to `code_end`, then its jump tables, whose
    entries are at `entries`): what its code says about addresses outside it, by the symbols `names` gives
    functions' addresses; a call through one of the thunk table's jumps by the function it reaches (`thunks`,
    thunk_tables). An operand's absolute address is one where the program's base relocation table lists it (every DLL,
    and most programs from Visual C++ 2010 on); without a table it's guessed from the image's range."""
    if pe.x64:
        return _relocations_x64(md, pe, start, code_end, end, entries, names, thunks)
    table = pe.base_relocations

    def symbol(addr: int) -> tuple[str | None, int]:
        if start <= addr < end:
            return None, addr - start
        if addr in names:
            return names[addr], 0
        if addr in pe.imports:
            return import_symbol(pe, pe.imports[addr]), 0
        return f"_D_{addr:08X}", 0

    relocs = []
    for ins in _disasm(md, pe.read(start, code_end - start), start):
        at = ins.address - start
        if ins.size >= 5 and (x86.X86_GRP_JUMP in ins.groups or x86.X86_GRP_CALL in ins.groups) \
                and ins.operands and ins.operands[0].type == x86.X86_OP_IMM \
                and ins.id not in (x86.X86_INS_LCALL, x86.X86_INS_LJMP):  # rel32: not a short jump, nor a far one
            target = ins.operands[0].imm & 0xFFFFFFFF
            if not start <= target < end:  # calls, and jumps to other functions (tail calls)
                name, _ = symbol(_called(target, thunks, names))
                relocs.append((at + ins.size - 4, REL32, name, 0))
            continue
        for op in ins.operands:
            if op.type == x86.X86_OP_MEM and ins.disp_size == 4 and \
                    _address(pe, table, ins.address + ins.disp_offset, op.mem.disp & 0xFFFFFFFF):
                name, addend = symbol(op.mem.disp & 0xFFFFFFFF)
                relocs.append((at + ins.disp_offset, DIR32, name, addend))
            elif op.type == x86.X86_OP_IMM and ins.imm_size == 4 and \
                    _address(pe, table, ins.address + ins.imm_offset, op.imm & 0xFFFFFFFF) and \
                    (table is not None or ins.id not in _MASKS and not _mid_code(pe, op.imm & 0xFFFFFFFF, names, start, end)):
                # (guessed addresses only: a mask's immediate is a number even when it equals one, and so is one
                # inside another function's code; the table needs no such guess)
                name, addend = symbol(op.imm & 0xFFFFFFFF)
                relocs.append((at + ins.imm_offset, DIR32, name, addend))
    for off in sorted(set(entries)):  # a table two jumps go through is found twice (an x86 game has such switches)
        relocs.append((off, DIR32, None, struct.unpack("<I", pe.read(start + off, 4))[0] - start))
    return sorted(relocs)


def _relocations_x64(md, pe: PE, start: int, code_end: int, end: int, entries: list[int],
                     names: dict[int, str], thunks: dict[int, int]) -> list[tuple[int, int, str | None, int]]:
    """_relocations of a 64-bit function: calls and jumps to other functions and rip-relative addresses (REL32,
    REL32_1 to REL32_5 when an immediate follows), addresses relative to the image base read through __ImageBase
    (ADDR32NB: a jump table, an array), 64-bit and 32-bit absolute addresses (ADDR64, ADDR32), and its jump tables'
    entries (ADDR32NB, to its own code)."""
    table = pe.base_relocations

    def symbol(addr: int) -> tuple[str | None, int]:
        if start <= addr < end:
            return None, addr - start
        if addr in names:
            return names[addr], 0
        if addr in pe.imports:
            return import_symbol(pe, pe.imports[addr]), 0
        if addr == pe.image_base:
            return IMAGE_BASE_SYMBOL, 0
        return data_symbol(pe, addr), 0

    relocs, held = [], set()
    for ins in _disasm(md, pe.read(start, code_end - start), start):
        at = ins.address - start
        if ins.size >= 5 and (x86.X86_GRP_JUMP in ins.groups or x86.X86_GRP_CALL in ins.groups) \
                and ins.operands and ins.operands[0].type == x86.X86_OP_IMM:
            target = ins.operands[0].imm
            if not start <= target < end:  # calls, and jumps to other functions (tail calls)
                relocs.append((at + ins.size - 4, REL32_64, symbol(_called(target, thunks, names))[0], 0))
            continue
        for op in ins.operands:
            if op.type == x86.X86_OP_MEM and op.mem.base == x86.X86_REG_RIP:
                after = ins.size - ins.disp_offset - 4  # (an immediate after the displacement: REL32_1 to _5)
                name, addend = symbol(ins.address + ins.size + op.mem.disp)
                relocs.append((at + ins.disp_offset, REL32_64 + after, name, addend))
            elif op.type == x86.X86_OP_MEM and op.mem.base in held and ins.disp_size == 4:
                name, addend = symbol(pe.image_base + (op.mem.disp & 0xFFFFFFFF))
                relocs.append((at + ins.disp_offset, ADDR32NB, name, addend))
            elif op.type == x86.X86_OP_MEM and not op.mem.base and ins.disp_size == 4 and \
                    _address(pe, table, ins.address + ins.disp_offset, op.mem.disp & 0xFFFFFFFF):
                name, addend = symbol(op.mem.disp & 0xFFFFFFFF)  # (an image below 4 GB: absolute addresses)
                relocs.append((at + ins.disp_offset, ADDR32, name, addend))
            elif op.type == x86.X86_OP_IMM and ins.imm_size in (4, 8) and \
                    _address(pe, table, ins.address + ins.imm_offset, op.imm & 0xFFFFFFFFFFFFFFFF):
                name, addend = symbol(op.imm & 0xFFFFFFFFFFFFFFFF)
                relocs.append((at + ins.imm_offset, ADDR64 if ins.imm_size == 8 else ADDR32, name, addend))
        _image_base_registers(ins, pe, held)  # (after its operands: they read the registers as they were)
    for off in entries:
        relocs.append((off, ADDR32NB, None, pe.image_base + struct.unpack("<I", pe.read(start + off, 4))[0] - start))
    return sorted(relocs)


def import_thunk(pe: PE, addr: int) -> str | None:
    """The import an import thunk at `addr` jumps to (`jmp dword ptr [__imp__Name]`, or on x64 `jmp qword ptr [rip +
    __imp_Name]`: "RtlUnwind"), or None."""
    code = pe.read(addr, THUNK_BYTES)
    if len(code) < THUNK_BYTES or code[:len(IMPORT_JUMP)] != IMPORT_JUMP:
        return None
    if pe.x64:
        return pe.imports.get(addr + THUNK_BYTES + struct.unpack_from("<i", code, len(IMPORT_JUMP))[0])
    return pe.imports.get(struct.unpack_from("<I", code, len(IMPORT_JUMP))[0])


def _thunk_symbol(name: str, row: dict | None = None, pe: PE | None = None) -> str:
    """The symbol of an import thunk, as the import library names it: _Name, _Name@16 for a __stdcall one (Ghidra's
    purge, where it knows the function: Win32's, from its type libraries); a 64-bit program's, Name; a C++ name's
    itself (?start@App@@QAEXXZ, a method a DLL exports) on 32-bit x86 too, where a decorated name needs no more."""
    if (pe is not None and pe.x64) or name.startswith("?"):
        return name
    purge = int((row or {}).get("purge") or 0)
    return decorate(name, "", purge if 0 < purge <= MAX_PURGE else 0, 0)


CALL = 0xE8  # the opcode before a rel32 call's target
JMP_REL32, TWO_BYTE_OPCODE, JCC_REL32 = 0xE9, 0x0F, range(0x80, 0x90)  # the other near rel32 jumps' opcodes
MAX_INSTRUCTION_BYTES = 15


def join(pe: PE, parts: list[Function], names: dict[int, str], thunks: dict[int, int]) -> Function:
    """One function of neighbouring functions (`parts`, in order; one, to give it a new extent), under the first one's
    name, with the bytes no function claims between them, analysed again as one: what pointed from one part to
    another is the function's own now (no relocation for a jump, a label for an address), and a jump table after a
    part is read as the whole's (a function's table comes after its last piece). `names`: every function's address
    -> its symbol. `thunks`: the thunk table a call through one of its jumps is named by, as the rest of the
    project's functions had theirs (thunk_tables; a project's own: project_thunks)."""
    first, end = parts[0], parts[-1].addr + parts[-1].size
    if any(b.addr < a.addr + a.size for a, b in zip(parts, parts[1:])):
        raise ForkError("they overlap in the project's config, so they can't be joined")
    md = reader(pe)
    code_end, _, entries = _tables(md, pe, first.addr, end, end)
    return Function(first.addr, end - first.addr, first.name,
                    _relocations(md, pe, first.addr, code_end, end, entries, names, thunks), first.unit)


def merge_pieces(pe: PE, functions: list[Function], keep: set[str] = frozenset(), movable=None, log=print,
                 thunks: dict[int, int] | None = None) -> tuple[list[Function], dict[str, list[str]]]:
    """Join the pieces Ghidra cut off functions (arch/x86.piece: a lone epilogue after a call it took for one that
    never returns, a catch block or an `__except` filter after the function's return) to the function before them,
    which they continue: on a PC game 181 such pieces could never match, and neither could the functions they
    belong to. Not a piece another function calls or holds the address of (a function's start: Ghidra's guess was
    right), nor the function's own jump table (Ghidra made a function of one), nor into or out of a function of
    `keep` (matched ones: their C would no longer be the whole function; the exception-handling stubs, whose first
    one reads the frame of the function before it). Across two source files
    (`Function.unit`), a piece moves to the earlier one only when its own keeps other functions and
    `movable(piece)` says its C isn't there. Returns the functions, and each that grew with the pieces it took. A
    64-bit program's are as they are: .pdata gave their extents, not Ghidra (_analyse_x64). `thunks`: as join's;
    none: the program's own, as the new analysis these functions come from reads it."""
    if pe.x64:
        return list(functions), {}
    md = reader(pe)
    thunks = thunk_tables(pe)[1] if thunks is None else thunks
    names = {f.addr: f.name for f in functions}
    # name -> the functions whose code calls it, jumps to it or holds its address: a jump counts too, as a linker
    # that shares one tail between functions (link-time code generation: on an Xbox game, two functions jumped into
    # a "piece") leaves the other's jump naming a symbol the join took away
    reached: dict[str, set[str]] = {}
    for f in functions:
        for _, _, name, _ in f.relocs:
            if name is not None:
                reached.setdefault(name, set()).add(f.name)
    home: dict[str, str] = {}  # a piece -> the function it was joined to

    def now(name: str) -> str:
        while name in home:
            name = home[name]
        return name
    out, joined, k = list(functions), {}, 1
    while k < len(out):
        owner, part = out[k - 1], out[k]
        before = pe.read(owner.addr, part.addr - owner.addr)
        # (its own code may call it, a `__finally` block, or hold its address, where a catch block goes on)
        if owner.name in keep or part.name in keep or {now(n) for n in reached.get(part.name, ())} - {owner.name} \
                or not _ends_at(md, before, owner.size) or _reads_from(md, before, owner.addr, part.addr) or \
                not (x86_arch.piece(before, code := pe.read(part.addr, part.size)) or
                     x86_arch.resumes(code, part.addr, owner.addr, part.addr + part.size)) or \
                owner.unit != part.unit and (sum(f.unit == part.unit for f in out) < 2 or
                                             (movable is not None and not movable(part))):
            k += 1
            continue
        out[k - 1:k + 1] = [join(pe, [owner, part], names, thunks)]
        home[part.name] = owner.name
        joined[owner.name] = [*joined.get(owner.name, []), part.name, *joined.pop(part.name, [])]
        k = max(1, k - 1)  # the grown function may itself continue the one before it now
    if joined:
        log(f"{sum(len(v) for v in joined.values())} pieces of functions Ghidra cut off joined to the function they "
            "belong to")
    return out, joined


def _reads_from(md, code: bytes, at: int, addr: int) -> bool:
    """Whether the code (at address `at`) reads memory at `addr`: a jump table there (Ghidra made a function of the
    table after a switch), data, not code."""
    return any(op.type == x86.X86_OP_MEM and op.mem.disp & 0xFFFFFFFF == addr
               for ins in _disasm(md, code, at) for op in ins.operands)


def _ends_at(md, before: bytes, size: int) -> bool:
    """Whether the function whose code is `size` bytes, followed by what's up to the next function, ends right
    there: nothing between them, or only the rest of its own last instruction. Projects made before analyse knew
    that a `ret 8` ends with a zero byte lost that byte to no function."""
    if len(before) == size:
        return True
    if not 0 < len(before) - size < MAX_INSTRUCTION_BYTES:
        return False
    last = None
    for ins in _disasm(md, before, 0):
        last = ins
    return last is not None and last.address < size and last.address + last.size == len(before)


def eh_stub(md, code: bytes, addr: int) -> str | None:
    """Whether a function's code has the shape of an exception-handling stub: "handler" (`mov eax, <its FuncInfo>;
    jmp __CxxFrameHandler`; Ghidra merges a few into one function at times), "funclet" (it runs in its parent's frame:
    it uses [ebp±N] before it sets up a frame, calls anything or leaves, as `lea ecx, [ebp-N]; jmp <destructor>`, or
    destroys a global: `mov ecx, <global>; jmp <destructor>`), or None. A real function that builds its frame through
    __EH_prolog (`mov eax, <handler>; call __EH_prolog`) calls before it uses ebp: not a stub. Visual C++ 2017's
    handlers check the function's /GS cookie first (_checked_handler)."""
    if _checked_handler(list(_disasm(md, code[:EH_HANDLER_BYTES], addr))):
        return "handler"
    ins = list(_disasm(md, code[:EH_STUB_BYTES], addr))
    if len(ins) >= 2 and ins[0].id == x86.X86_INS_MOV and ins[1].id == x86.X86_INS_JMP \
            and ins[0].operands[1].type == x86.X86_OP_IMM and ins[0].operands[0].reg in (x86.X86_REG_EAX, x86.X86_REG_ECX):
        return "handler" if ins[0].operands[0].reg == x86.X86_REG_EAX else "funclet"
    for one in ins:
        first = one.operands[0] if one.operands else None
        if one.id in (x86.X86_INS_PUSH, x86.X86_INS_MOV, x86.X86_INS_LEA) and first is not None and first.type == x86.X86_OP_REG \
                and first.reg == x86.X86_REG_EBP:
            return None  # its own frame (the C runtime's __SEH_prolog: lea ebp, [esp+N])
        if any(op.type == x86.X86_OP_MEM and op.mem.base == x86.X86_REG_EBP for op in one.operands):
            return "funclet"
        if one.id in (x86.X86_INS_CALL, x86.X86_INS_RET, x86.X86_INS_JMP):
            return None
    return None


def _checked_handler(ins: list) -> bool:
    """A handler that checks its function's /GS cookie first, as Visual C++ 2017's do (`mov edx, [esp+8]; lea eax,
    [edx+N]; mov ecx, [edx-M]; xor ecx, eax; call @__security_check_cookie@4; mov eax, <FuncInfo>; jmp
    ___CxxFrameHandler3`): its frame from the handler's own arguments, never from ebp."""
    first = ins[0].operands if ins else ()
    return len(first) == 2 and ins[0].id == x86.X86_INS_MOV and first[0].type == x86.X86_OP_REG and \
        first[0].reg == x86.X86_REG_EDX and first[1].type == x86.X86_OP_MEM and \
        first[1].mem.base == x86.X86_REG_ESP and first[1].mem.disp == 8 and \
        any(a.id == x86.X86_INS_MOV and a.operands[0].type == x86.X86_OP_REG and a.operands[0].reg == x86.X86_REG_EAX
            and a.operands[1].type == x86.X86_OP_IMM and b.id == x86.X86_INS_JMP for a, b in zip(ins, ins[1:]))


def exception_stubs(pe: PE, functions: list[tuple[int, int]]) -> set[int]:
    """The addresses of the exception-handling stubs among the functions ((address, size)): those with a stub's shape
    (eh_stub) in the last run of them in a code section, where the linker puts .text$x, and only when the run has a
    handler (every function with exception handling has one). Visual C++ 6.0 to 7.1 end the section with the run; from
    2005 on, a few dynamic initializers follow it, and then the run must be long (EH_STUB_FOLLOWED_RUN). Elsewhere the
    same shapes are pieces Ghidra cut off real functions, such as a lone epilogue: on a Visual C++ 6.0 game, 204 in
    the main body. A 64-bit program's are those its functions' exception data names (funclets_x64)."""
    if pe.x64:
        funclets = funclets_x64(pe)
        return {a for a, _ in functions if a in funclets}
    md = reader(pe)
    found: set[int] = set()
    for sec in (s for s in pe.sections if s.code):
        run, kinds, gap, after = [], set(), 0, 0
        for addr, size in sorted(((a, n) for a, n in functions if sec.va <= a < sec.va + sec.size), reverse=True):
            kind = eh_stub(md, pe.read(addr, min(size, EH_HANDLER_BYTES)), addr)
            if kind is not None:
                run.append(addr)
                kinds.add(kind)
                gap = 0
            elif not run:
                after += 1
            elif (gap := gap + 1) > EH_STUB_GAP:
                if _stubs_run(kinds, after, len(run)):
                    break
                # not the run (a global's destructor among the initializers after it, say): code after it
                run, kinds, gap, after = [], set(), 0, after + len(run) + gap
        if _stubs_run(kinds, after, len(run)):
            found.update(run)
    return found


def _stubs_run(kinds: set[str], after: int, count: int) -> bool:
    """Whether a run of `count` stub shapes (`kinds`), with `after` functions after it in its section, is .text$x."""
    return "handler" in kinds and (after <= EH_STUB_GAP or count >= EH_STUB_FOLLOWED_RUN)


def mark_exception_stubs(root: Path, version: str) -> int | None:
    """Set the project's exception-handling stubs aside (exception_stubs): each one's entry in functions.json says why
    (`generated`, which the project's measuring reads: Console.generated_functions). Returns how many it marked; None
    when the user's copy of the program isn't in the project (yet)."""
    path = root / "config" / version / "functions.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    if missing(root, version):
        return None
    stubs: set[int] = set()
    for name, pe in programs(root, info).items():  # (each program's stubs end its own code)
        stubs |= exception_stubs(pe, [(fn["addr"], fn["size"]) for unit, fns in info["units"].items()
                                      if unit_module(unit) == name for fn in fns])
    entries = [fn for fns in info["units"].values() for fn in fns]
    marked = [fn for fn in entries if fn["addr"] in stubs and fn.get("generated") != EH_STUB_WHY]
    for fn in marked:
        fn["generated"] = EH_STUB_WHY
    if marked:
        path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return len(marked)


def _padding(pe: PE, end: int, start: int) -> int | None:
    """The byte the gap from `end` (a function's end) to `start` (the next one's) is filled with, when it's only what
    aligns the next one (fewer than FUNCTION_ALIGN bytes of one filler, up to an aligned start); None: no gap, or
    more than that."""
    gap = pe.read(end, start - end) if 0 < start - end < FUNCTION_ALIGN else b""
    return gap[0] if gap and start % FUNCTION_ALIGN == 0 and gap.count(gap[:1]) == len(gap) and \
        gap[0] in PADDING_BYTES else None


def _joined(pe: PE | None, filler: int | None, end: int, start: int) -> bool:
    """Whether a function at `start` is in the run of the one ending at `end`: it follows it, or only the padding the
    program's linker puts before every function (`filler`, linker_padding) lies between them."""
    return start == end or (pe is not None and filler is not None and _padding(pe, end, start) == filler)


def linker_padding(pe: PE, functions: list[Function]) -> int | None:
    """The filler the program's linker aligns every function with, when it does (Visual C++ 2005 on: int3), or None
    (Visual C++ 6.0: its compiler pads each function itself, and the linker's int3 is rare enough to mean something).
    A 64-bit program's is int3: x64's compiler aligns every function to 16 bytes (its C runtime's hand-written code
    and its import thunks, which fill no gaps, left a program of 110 functions in 57 source files, one per function
    of the game's own code)."""
    if pe.x64:
        return 0xCC
    found: dict[int, int] = {}
    for a, b in zip(functions, functions[1:]):
        if (byte := _padding(pe, a.addr + a.size, b.addr)) is not None:
            found[byte] = found.get(byte, 0) + 1
    byte = max(found, key=found.get, default=None)
    return byte if byte is not None and found[byte] * ALIGNED_SHARE >= len(functions) else None


def units(functions: list[Function], pe: PE | None = None, sources: dict[int, str] | None = None) \
        -> dict[str, list[Function]]:
    """Source files: runs of neighbouring functions of about UNIT_BYTES each. A gap between two functions ends a file
    (an object's end), unless it's only the padding the program's linker puts before every function (linker_padding:
    a 2005 game got 19,028 source files for its 20,863 functions). Where the game's debug information names the
    source file of the code at an address (`sources`, debuginfo.find), the functions from there on are that file's,
    the game's own: src/auto/game.cpp for game.c, whose functions all go in it, wherever the linker put them."""
    if sources:
        return _source_units(functions, pe, sources)
    filler = linker_padding(pe, functions) if pe is not None else None
    out: dict[str, list[Function]] = {}
    cur: list[Function] = []
    for fn in functions:
        if cur and (fn.addr + fn.size - cur[0].addr > UNIT_BYTES
                    or not _joined(pe, filler, cur[-1].addr + cur[-1].size, fn.addr)):
            out[f"text_{cur[0].addr:08X}"] = cur
            cur = []
        cur.append(fn)
    if cur:
        out[f"text_{cur[0].addr:08X}"] = cur
    return out


def runs(functions: list[Function], pe: PE | None = None, filler: int | None = None) -> list[tuple[int, int]]:
    """[(start, end)] of the runs of neighbouring functions among `functions`: each from its first function's start to
    its last function's end, two functions being in one run as units() puts them in one file (_joined)."""
    out: list[tuple[int, int]] = []
    for fn in sorted(functions, key=lambda f: f.addr):
        if out and _joined(pe, filler, out[-1][1], fn.addr):
            out[-1] = (out[-1][0], fn.addr + fn.size)
        else:
            out.append((fn.addr, fn.addr + fn.size))
    return out


def unit_spans(files: dict[str, list[Function]], pes: dict[str, PE]) -> dict[str, list[tuple[int, int]]]:
    """{source file: [(start, end)]} of where each file's functions are (runs), a gap between two of them judged as
    units() judges it: with the filler its program's linker aligns functions with (linker_padding, over the program's
    functions in `files`). A program not in `pes` has every gap end a run."""
    code: dict[str, list[Function]] = {}
    for unit, fns in files.items():
        code.setdefault(unit_module(unit), []).extend(fns)
    filler = {name: linker_padding(pe, sorted(fns, key=lambda f: f.addr)) for name, fns in code.items()
              if (pe := pes.get(name)) is not None}
    return {unit: runs(fns, pes.get(unit_module(unit)), filler.get(unit_module(unit))) for unit, fns in files.items()}


def _source_units(functions: list[Function], pe: PE | None, sources: dict[int, str]) -> dict[str, list[Function]]:
    """units() by the game's source files: a function's is the one named at its address or the closest before it
    (a function the debug information doesn't name is in the object of the one before it); functions before the
    first are in files of their own, as without debug information."""
    import bisect

    starts = sorted(sources)
    keys: dict[str, str] = {}
    taken: set[str] = set()
    out: dict[str, list[Function]] = {}
    rest = []
    for fn in functions:
        k = bisect.bisect_right(starts, fn.addr) - 1
        source = sources[starts[k]] if k >= 0 else ""
        if not source:
            rest.append(fn)
            continue
        if source not in keys:
            stem = re.sub(r"[^A-Za-z0-9_]", "_", source.replace("\\", "/").rsplit("/", 1)[-1].rsplit(".", 1)[0]) or "unit"
            key, n = stem, 2
            while _unit_taken(key, taken):
                key, n = f"{stem}_{n}", n + 1
            keys[source] = key
            taken.add(key.casefold())
        out.setdefault(keys[source], []).append(fn)
    out.update(units(rest, pe))
    return dict(sorted(out.items(), key=lambda unit: unit[1][0].addr))


# Names Windows keeps for devices: a file named con.cpp or Com1.obj can't be made there, whatever its case.
RESERVED_NAMES = frozenset({"con", "prn", "aux", "nul", *(f"com{n}" for n in range(1, 10)),
                            *(f"lpt{n}" for n in range(1, 10))})


def _unit_taken(key: str, taken: set[str]) -> bool:
    """Whether a source file's unit can't be named `key`: another file has it (`taken`, casefolded, because macOS's and
    Windows' file systems ignore case, so Util and util would write the same src/auto/Util.cpp and Util.obj), it's
    a name Windows keeps for a device, or it looks like the name of a file without debug information (text_<address>,
    any case)."""
    folded = key.casefold()
    return folded in taken or folded in RESERVED_NAMES or re.fullmatch(r"text_[0-9a-f]{8,16}", folded) is not None


def _entry(pe: PE, f: Function) -> dict:
    """A function as functions.json keeps it (tools/delink.py cuts it out of the program by its offset)."""
    return {"name": f.name, "addr": f.addr, "offset": pe.offset(f.addr), "size": f.size,
            "relocs": [list(r) for r in f.relocs]}


def thunk_calls(pes: dict[str, PE], functions: list[Function]) -> dict[str, str]:
    """functions.json's "thunks": the address of each thunk of an incrementally linked program whose `jmp` reaches a
    function of the project -> that function's address (thunk_tables). The analysis names a call through such a
    thunk after the function (_called), and the project's tools read this to send the call to the thunk again when
    they put the program back together, as the game's code does (tools/rebuild.py). Addresses as "names" spells
    them (func_00401020)."""
    starts = {f.addr for f in functions}
    return {f"{thunk:08X}": f"{function:08X}" for pe in pes.values()
            for thunk, function in thunk_tables(pe)[1].items() if function in starts}


def project_thunks(info: dict) -> dict[int, int]:
    """A project's thunk table as its functions.json says it ("thunks", thunk_calls): what a function of the project
    analysed again (join) names a call through a thunk by, as the others have theirs. {} for a project made before
    the analysis did: its calls through thunks are named as data there, and its build tools, which put the program
    back together from that, know no thunks, so they stay so until it is reimported."""
    return {int(thunk, 16): int(function, 16) for thunk, function in (info.get("thunks") or {}).items()}


def _project_functions(root: Path, version: str) -> tuple[Path, dict, dict[str, PE], list[Function]]:
    """A project's functions.json, what it holds, its programs (`programs`) and its functions in address order, each
    with its source file (whose folder says its program: unit_module)."""
    path = root / "config" / version / "functions.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    pes = programs(root, info)
    functions = sorted((Function(fn["addr"], fn["size"], fn["name"], [tuple(r) for r in fn["relocs"]], unit)
                        for unit, fns in info["units"].items() for fn in fns), key=lambda f: f.addr)
    return path, info, pes, functions


def _save_functions(path: Path, info: dict, pes: dict[str, PE], functions: list[Function]) -> None:
    """functions.json with these functions, each in its source file, the files in their order. A function that
    keeps its extent keeps why no C makes it (`generated`, mark_exception_stubs); one that grew isn't a stub."""
    was = {(fn["addr"], fn["size"]): fn["generated"] for fns in info["units"].values() for fn in fns
           if fn.get("generated")}
    grouped: dict[str, list[dict]] = {u: [] for u in info["units"]}
    for f in functions:
        why = was.get((f.addr, f.size))
        grouped[f.unit].append(_entry(pes[unit_module(f.unit)], f) | ({"generated": why} if why else {}))
    path.write_text(json.dumps({**info, "units": grouped}, indent=1), encoding="utf-8")


def _c_of(root: Path, info: dict, f: Function) -> bool:
    """Whether the C in f's source file defines it (func_0041B470, however it's spelled, or its real name)."""
    source = root / _source(root, f.unit)
    text = source.read_text(encoding="utf-8", errors="replace") if source.is_file() else ""
    key = f"func_{f.addr:08X}"
    return any(re.search(rf"\b{re.escape(n)}\s*\([^;{{]*\)\s*\{{", text)
               for n in (key, (info.get("names") or {}).get(key)) if n)


def drop_repeated_relocations(root: Path, version: str) -> int:
    """A project made before analyse stopped a jump table where the next one starts has the second table's entries
    relocated twice (in 23 functions of a PC game): the code rebuilt from its objects had them doubled, so its
    rebuild check could never pass. Drops the repeats from functions.json; returns how many functions had them."""
    path = root / "config" / version / "functions.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    repeated = 0
    for fns in info["units"].values():
        for fn in fns:
            once = [list(r) for r in dict.fromkeys(tuple(r) for r in fn["relocs"])]
            repeated += len(once) != len(fn["relocs"])
            fn["relocs"] = once
    if repeated:
        path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return repeated


def _near_rel32(pe: PE, at: int) -> bool:
    """Whether the 4 bytes at `at` are the target of a near call or jump (e8, e9, 0f 80-8f before them)."""
    before = pe.read(at - 2, 2)
    return before[1] in (CALL, JMP_REL32) or before[0] == TWO_BYTE_OPCODE and before[1] in JCC_REL32


def drop_far_call_relocations(root: Path, version: str) -> int:
    """A project made before analyse told a far call or jump (`lcall 0x300:0`, 9a or ea, in bytes Ghidra took for
    code) from a near one relocated its address as a call to another function: the code rebuilt from its objects had
    it changed (one function of a 2005 PC game), so its rebuild check could never pass. Drops those relocations from
    functions.json; returns how many functions had one."""
    path = root / "config" / version / "functions.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    pes = programs(root, info)
    changed = 0
    for unit, fns in info["units"].items():
        for fn in fns:
            pe = pes[unit_module(unit)]
            near = [r for r in fn["relocs"] if r[1] != REL32 or _near_rel32(pe, fn["addr"] + r[0])]
            changed += len(near) != len(fn["relocs"])
            fn["relocs"] = near
    if changed:
        path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return changed


def complete_last_instructions(root: Path, version: str, keep: set[str] = frozenset()) -> int:
    """A project made before analyse kept the zero bytes a function found in a gap ends with (`ret 8` is c2 08 00,
    a `jmp` forward has zeros too) has functions ending in the middle of their last instruction (on a PC game 465 of
    11,877), which no C can match. Each gets the rest of that instruction, and the padding after it, as analyse
    gives them now; not one ending in data (a jump table), nor a matched one (`keep`). Returns how many grew."""
    path, info, pes, functions = _project_functions(root, version)
    md = reader(next(iter(pes.values())))  # (the game's DLLs are of the program's processor: find_modules)
    names = {f.addr: f.name for f in functions}
    thunks = project_thunks(info)
    grown = 0
    for k, f in enumerate(functions):
        pe = pes[unit_module(f.unit)]
        sec = pe.section_at(f.addr)
        end = f.addr + f.size
        limit = min(functions[k + 1].addr if k + 1 < len(functions) else end, sec.va + sec.size if sec else end)
        if f.name in keep or limit <= end or _tables(md, pe, f.addr, end, end)[:2] != (end, end):
            continue
        last = None
        for ins in _disasm(md, pe.read(f.addr, limit - f.addr), f.addr):
            if ins.address >= end:
                break
            last = ins
        if last is None or last.address + last.size <= end:
            continue  # it ends on an instruction, or its code doesn't read as instructions
        whole = last.address + last.size
        if not pe.read(whole, limit - whole).strip(b"\x90"):
            whole = limit  # Visual C++ 6's padding after it, as analyse takes it
        functions[k] = join(pe, [Function(f.addr, whole - f.addr, f.name, f.relocs, f.unit)], names, thunks)
        grown += 1
    if grown:
        _save_functions(path, info, pes, functions)
    return grown


def merge_project_pieces(root: Path, version: str, keep: set[str] = frozenset(), log=print) -> dict[str, list[str]]:
    """merge_pieces on a project made before it: its functions.json changes, nothing else (each function keeps its
    source file; a piece first in its file moves to the file before only when no C there defines it). Returns each
    function that grew, with the pieces it took."""
    path, info, pes, functions = _project_functions(root, version)
    stubs = {fn["name"] for fns in info["units"].values() for fn in fns if fn.get("generated")}  # (none joined)
    thunks = project_thunks(info)
    out, joined = [], {}
    for name, pe in pes.items():  # (a piece is of a function of its own program)
        own, took = merge_pieces(pe, [f for f in functions if unit_module(f.unit) == name], keep | stubs,
                                 movable=lambda part: not _c_of(root, info, part), log=log, thunks=thunks)
        out += own
        joined.update(took)
    if joined:
        _save_functions(path, info, pes, sorted(out, key=lambda f: f.addr))
    return joined


def join_functions(root: Path, version: str, first: str, last: str, keep: set[str] = frozenset()) -> str:
    """Make one function of `first`, `last` and every function between them: what agents agreed Ghidra cut (join, as
    merge_pieces does). Across source files, the later files' part moves to the first one's, when their C doesn't
    define what moves and each keeps some code. Never a matched function (`keep`). Returns what changed, as a
    sentence."""
    path, info, pes, functions = _project_functions(root, version)
    at = {f.name: k for k, f in enumerate(functions)}
    if first not in at or last not in at:
        raise ForkError(f"{first if first not in at else last} isn't one of the game's functions")
    lo, hi = sorted((at[first], at[last]))
    parts = functions[lo:hi + 1]
    if lo == hi:
        raise ForkError(f"{first} and {last} must be two functions")
    if bad := [f.name for f in parts if f.name in keep]:
        raise ForkError(f"{bad[0]} is matched: joining would change it, so the join is refused")
    if len({unit_module(f.unit) for f in parts}) > 1:
        raise ForkError(f"{first} and {last} are in two programs (the .exe and a DLL, or two DLLs): only functions of "
                        "one program can be joined")
    moved = [f for f in parts if f.unit != parts[0].unit]
    for f in moved:
        if all(g in parts for g in functions if g.unit == f.unit):
            raise ForkError(f"{f.unit} would be left with no code: join only part of it")
        if _c_of(root, info, f):
            raise ForkError(f"{f.unit} has C for {f.name}: move it to {parts[0].unit} first")
    whole = join(pes[unit_module(parts[0].unit)], parts, {f.addr: f.name for f in functions}, project_thunks(info))
    _save_functions(path, info, pes, [*functions[:lo], whole, *functions[hi + 1:]])
    files = sorted({f.unit for f in moved})
    return (f"{', '.join(f.name for f in parts[1:])} joined to {parts[0].name}"
            + (f" (moved from {', '.join(files)})" if files else ""))


def cut(pe: PE, f: Function, starts: list[int], names: dict[int, str], thunks: dict[int, int]) -> list[Function]:
    """f in pieces, one from each of `starts` (addresses inside it, f's own first, in order) to the next, each analysed
    again as a function of its own (join): what one piece's code says of another's address is a relocation now.
    `names`: every function's address -> its symbol, the pieces' too. `thunks`: as join's."""
    ends = [*starts[1:], f.addr + f.size]
    return [join(pe, [Function(start, end - start, names[start], [], f.unit)], names, thunks)
            for start, end in zip(starts, ends)]


def _cut_functions(path: Path, info: dict, pes: dict[str, PE], functions: list[Function], plan: dict[int, list[int]],
                   symbols: dict[int, str]) -> list[Function]:
    """functions.json with the functions `plan` names (index -> the addresses to cut it at) in pieces (cut), each
    new piece called as `symbols` says (else `_func_<address>`), and every relocation that named a piece's address
    as data inside the function before (`_D_<address>`), or a function whose symbol changed, naming it as it is now.
    Returns the functions."""
    names = {f.addr: f.name for f in functions}
    pe = next(iter(pes.values()))  # (the game's DLLs are of the program's processor: find_modules)
    for k, starts in plan.items():
        names.update({a: symbols.get(a) or symbol_of(pe, f"func_{a:08X}") for a in starts[1:]})
        names[starts[0]] = symbols.get(starts[0], names[starts[0]])
    renamed = {f.name: names[f.addr] for k, f in enumerate(functions) if k in plan and names[f.addr] != f.name}
    renamed.update({data_symbol(pe, a): names[a] for starts in plan.values() for a in starts[1:]})
    thunks = project_thunks(info)
    out = []
    for k, f in enumerate(functions):
        out += cut(pes[unit_module(f.unit)], f, plan[k], names, thunks) if k in plan else [f]
    for f in out:
        f.relocs = [(off, kind, renamed.get(name, name), addend) for off, kind, name, addend in f.relocs]
    _save_functions(path, info, pes, out)
    return out


def _thunk_cuts(pe: PE, f: Function) -> list[int]:
    """Where a function made of import thunks the analysis took for one (it starts with one) has each of them: the
    thunks from its start, and further runs of them (two in a row or more, a table between runs); [] for any other
    function. (Only such a function: a real one can end in `jmp [__imp__free]`, a tail call.)"""
    end = f.addr + f.size
    thunk = lambda at: at + THUNK_BYTES <= end and import_thunk(pe, at) is not None  # noqa: E731
    if not thunk(f.addr):
        return []
    found, at = [], f.addr
    while at < end:
        if thunk(at):
            found.append(at)
            at += THUNK_BYTES
            continue
        at = next((k for k in range(at, end - 2 * THUNK_BYTES + 1) if thunk(k) and thunk(k + THUNK_BYTES)), end)
    return found


def name_import_thunks(root: Path, version: str, keep: set[str] = frozenset()) -> int | None:
    """Every import thunk of the project a function of its own, named after its import (`_RtlUnwind`: a call to it
    reads as one, in the brief and the draft) and set aside: functions.json says why (`generated`) and gives the
    import's name as the address's real name ("names"), so the C calls it however it's declared (`RtlUnwind`,
    `__stdcall RtlUnwind`: tools/names.py pairs them). A thunk for a C++ import is named as its import library names
    it (?start@App@@QAEXXZ, a method a DLL exports) and its real name as tools/names.py reads the decorated name
    (App::start; a constructor's ??0App@@QAE@XZ App::App), so a call to the method pairs with it; an operator's or
    a template's has no real name, and pairs by its symbol as it's spelled. A project made before has its runs of
    thunks cut out of the
    function they were taken for (_thunk_cuts), the rest a function of its own; not one a matched function (`keep`)
    is, or refers to. The game's DLLs have thunks of their own, each read by its own import table. Returns how many
    thunks were set aside; None without the user's copies of the programs."""
    if missing(root, version):
        return None
    path, info, pes, functions = _project_functions(root, version)
    reached = {name for f in functions if f.name in keep for _, _, name, _ in f.relocs if name}
    taken = {f.name for f in functions}
    plan, symbols = {}, {}
    for k, f in enumerate(functions):
        pe = pes[unit_module(f.unit)]
        starts = _thunk_cuts(pe, f) if f.name not in keep | reached else []
        cuts = [a for a in starts if a != f.addr]
        for a in starts:  # what follows a thunk is a function of its own, unless it's only padding (the thunk's)
            after = min([b for b in starts if b > a] + [f.addr + f.size])
            cuts += [a + THUNK_BYTES] if pe.read(a + THUNK_BYTES, after - a - THUNK_BYTES).strip(PADDING) else []
        if not cuts or any(data_symbol(pe, a) in reached for a in cuts):
            continue
        plan[k] = sorted({f.addr, *cuts})
        for a in starts:
            if (symbol := _thunk_symbol(import_thunk(pe, a), pe=pe)) not in taken:
                symbols[a] = symbol
                taken.add(symbol)
    if plan:
        functions = _cut_functions(path, info, pes, functions, plan, symbols)
    info = json.loads(path.read_text(encoding="utf-8"))
    names = dict(info.get("names") or {})
    marked = 0
    for pe, fn in ((pes[unit_module(unit)], fn) for unit, fns in info["units"].items() for fn in fns):
        if (name := import_thunk(pe, fn["addr"])) is None or fn["size"] < THUNK_BYTES or fn.get("generated") or \
                pe.read(fn["addr"] + THUNK_BYTES, fn["size"] - THUNK_BYTES).strip(PADDING):
            continue
        fn["generated"] = THUNK_WHY.format(name=name)
        # (a C++ name's real name is as tools/names.py reads it: ?start@App@@QAEXXZ is App::start, ??0App@@QAE@XZ
        # App::App; an operator's or a template's has none, and its symbol pairs as it's spelled)
        real = debuginfo.plain_name(name) if name.startswith("?") else name
        if real and (key := f"func_{fn['addr']:08X}") not in names and real not in names.values():
            names[key] = real
        marked += 1
    if marked:
        path.write_text(json.dumps({**info, "names": dict(sorted(names.items()))}, indent=1), encoding="utf-8")
    return marked


SET_ASIDE_FILE = "set_aside.json"  # (config/<version>/: forkengine._set_aside reads it)
# the end of the reason for every function name_library_functions sets aside: a reimport replaces those, and keeps
# the entries the user wrote
FUNCTION_ID_WHY = "as Ghidra's Function ID matches it"


def library_name(symbol: str, x64: bool) -> str | None:
    """A real name for the library function Function ID matched, by its decorated name: CFoo::Get for
    ?Get@CFoo@@QAEHXZ, strlen for _strlen; None for an operator's or a template's (debuginfo.plain_name). A 64-bit
    program's C names aren't decorated: its _fpmath is _fpmath, where a 32-bit program's is fpmath."""
    if x64 and not symbol.startswith("?"):
        return symbol if debuginfo.REAL_NAME.fullmatch(symbol) else None
    return debuginfo.plain_name(symbol)


def name_library_functions(root: Path, version: str, rows: list[dict]) -> tuple[int, int]:
    """The project's library functions as Ghidra's Function ID found them (`rows`: Ghidra's functions of the program
    and its DLLs, at the addresses the project gives them, module_rows), named and set aside. Function ID matches a
    function against its databases of Visual C++'s libraries (the C and C++ runtime, MFC, ATL, from 6.0 to 2019, 32-
    and 64-bit), so its code is the library's, which the game's authors didn't write, and agents would spend compiles
    on code they can't match without the library's own build.

    A single match gets a real name in functions.json's "names" where the function has none (debug information,
    exports and the user's own names come first). Several matches give none: Ghidra's "same" is one method name of
    any class (its base name leaves the class out), and its bookmark gives the first of them by decorated name, so
    the class would be a guess; several different names (Ghidra's FID_conflict) are a guess too. Every match is set
    aside, in set_aside.json, its reason naming the library function (a "same" match by its method's name): Function
    ID's names on test games were library code, right or not, and a project of the whole program keeps it open
    (forkengine.sync). Ghidra matches only a function with no imported or user-given name (a DLL's export is never
    in `rows`). A function no C of its own makes (`generated`: an exception-handling stub, an import thunk) stays as
    it is, and so does a function the user listed: a reimport writes set_aside.json again from its rows, keeping the
    entries the user wrote (FUNCTION_ID_WHY ends ours), by their address however it's written (0x401000, 0x00401000).
    Returns (functions named, functions set aside)."""
    path = root / "config" / version / "functions.json"
    info = json.loads(path.read_text(encoding="utf-8"))
    x64 = info.get("machine") == "x64"
    entries = {fn["addr"]: fn for fns in info["units"].values() for fn in fns}
    names = dict(info.get("names") or {})
    taken = {re.sub(r"^[_@]|@\d+$", "", fn["name"]) for fn in entries.values()} | set(names.values())
    aside, named = {}, 0
    for r in sorted(rows, key=lambda r: r["entry"]):
        fn = entries.get(r["entry"])
        if not r.get("library_match") or fn is None or fn.get("generated"):
            continue
        single = r["library_match"] == "single"
        symbol = r.get("library") or ""  # ("" for several different names: DecompWtfFunctions.java)
        real = library_name(symbol, x64) if symbol else None
        if single and real is not None and (key := f"func_{fn['addr']:08X}") not in names:
            names[key] = debuginfo._key(real, taken, fn["addr"])
            named += 1
        if single:
            what = real or symbol
        elif symbol:  # (the method's name alone: which class's it is, is the guess)
            what = f"one of several library functions named {(real or symbol).rsplit('::', 1)[-1]}"
        else:
            what = "one of several library functions of the same code"
        # (Ghidra says "6 - too many to list" for six libraries or more: nothing to name)
        where = f" ({r['library_from']})" if r.get("library_from") and "too many" not in r["library_from"] else ""
        aside[f"0x{fn['addr']:08X}"] = f"library code: {what}{where}, {FUNCTION_ID_WHY}"
    if named:
        path.write_text(json.dumps({**info, "names": dict(sorted(names.items()))}, indent=1), encoding="utf-8")
    listed = root / "config" / version / SET_ASIDE_FILE
    try:
        was = json.loads(listed.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        was = {}
    theirs = {a: why for a, why in (was.get("functions") or {}).items() if not str(why).endswith(FUNCTION_ID_WHY)}
    # (the user's entry for an address stays the only one, however they wrote it: 0x401000 is 0x00401000)
    for a in theirs:
        try:
            aside.pop(f"0x{int(str(a), 0):08X}", None)
        except ValueError:
            continue
    now = {**was, "functions": dict(sorted({**aside, **theirs}.items()))}
    if not now["functions"]:
        del now["functions"]
    if now != was:
        listed.write_text(json.dumps(now, indent=1), encoding="utf-8")
    return named, len(aside)


def unlist_generated(root: Path, version: str) -> int:
    """Take Function ID's entries (name_library_functions) out of set_aside.json for functions marked `generated`
    since, as the Xbox's XDK library code is after the import named it: a function no C of its own makes keeps its
    own reason, as a reimport, which names the library code after, has it. Returns how many it took out."""
    listed = root / "config" / version / SET_ASIDE_FILE
    try:
        was = json.loads(listed.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return 0
    info = json.loads((root / "config" / version / "functions.json").read_text(encoding="utf-8"))
    generated = {f"0x{fn['addr']:08X}" for fns in info["units"].values() for fn in fns if fn.get("generated")}
    functions = was.get("functions") or {}
    gone = [a for a, why in functions.items() if a in generated and str(why).endswith(FUNCTION_ID_WHY)]
    if gone:
        now = {**was, "functions": {a: why for a, why in functions.items() if a not in gone}}
        if not now["functions"]:
            del now["functions"]
        listed.write_text(json.dumps(now, indent=1), encoding="utf-8")
    return len(gone)


def function_id_named(root: Path, version: str) -> bool:
    """Whether the project has the library functions Ghidra's Function ID knows set aside already
    (name_library_functions, at its import or a Reimport)."""
    try:
        listed = json.loads((root / "config" / version / SET_ASIDE_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return any(str(why).endswith(FUNCTION_ID_WHY) for why in (listed.get("functions") or {}).values())


def library_said(named: int, aside: int) -> str:
    """What name_library_functions did, as the import's log and a reimport's sentence say it."""
    return (f"{aside} functions are library code Ghidra's Function ID knows (Visual C++'s runtime, MFC, ATL): set "
            f"aside, {named} of them named after their library function")


def function_extent(root: Path, version: str, name: str) -> tuple[int, int] | None:
    """(address, size) of a function of the project by its symbol, or None."""
    info = json.loads((root / "config" / version / "functions.json").read_text(encoding="utf-8"))
    return next(((fn["addr"], fn["size"]) for fns in info["units"].values() for fn in fns if fn["name"] == name), None)


def _reads_as_code(md, code: bytes) -> bool:
    """Whether bytes read as a function's code: instructions to the end (less padding), the last one a return or a
    jump, as a function's last instruction is."""
    body = code.rstrip(PADDING)
    last = None
    for ins in _disasm(md, body, 0):
        last = ins
    return last is not None and last.address + last.size == len(body) and last.mnemonic in ("ret", "retf", "jmp")


def cut_function(root: Path, version: str, name: str, at: int, keep: set[str] = frozenset(), why: str = "") -> str:
    """End `name` at `at`, what agents agreed (report_boundary): the rest becomes a function of its own, at `at`
    (`_func_<address>`), open to agents when it reads as code (the analysis merged two functions), else set aside
    with `why` (data, leftovers). Not a matched function (`keep`), nor one a matched function refers to inside it, nor
    only padding cut off (Visual C++ puts it in the function's own section: its C makes it). Returns what changed,
    as a sentence."""
    path, info, pes, functions = _project_functions(root, version)
    k = next((k for k, f in enumerate(functions) if f.name == name), None)
    if k is None:
        raise ForkError(f"{name} isn't one of the game's functions")
    f = functions[k]
    pe = pes[unit_module(f.unit)]
    if not f.addr < at < f.addr + f.size:
        raise ForkError(f"0x{at:08X} isn't inside {name} (0x{f.addr:08X}, {f.size} bytes)")
    if name in keep:
        raise ForkError(f"{name} is matched: its end is proven")
    if any(r[2] in (name, data_symbol(pe, at)) for g in functions if g.name in keep for r in g.relocs):
        raise ForkError(f"a matched function refers to {name} as it is, so it can't be cut")
    rest = pe.read(at, f.addr + f.size - at)
    if not rest.strip(PADDING):
        raise ForkError(f"what follows 0x{at:08X} is padding Visual C++ puts in the function's own section: it's "
                        f"part of {name}")
    md = reader(pe)
    if not any(ins.address + ins.size == at - f.addr for ins in _disasm(md, pe.read(f.addr, at - f.addr), 0)):
        raise ForkError(f"0x{at:08X} isn't where one of {name}'s instructions ends")
    functions = _cut_functions(path, info, pes, functions, {k: [f.addr, at]}, {})
    tail = functions[k + 1]
    code = _reads_as_code(md, rest)
    if not code:
        info = json.loads(path.read_text(encoding="utf-8"))
        for fn in (fn for fns in info["units"].values() for fn in fns if fn["addr"] == at):
            fn["generated"] = f"not code (cut off {name} by agents): {why}" if why else f"not code (cut off {name})"
        path.write_text(json.dumps(info, indent=1), encoding="utf-8")
    return (f"{name} ends at 0x{at:08X}; the {f.addr + f.size - at} bytes after it are {tail.name}, "
            + ("a function of its own" if code else "set aside as not code"))


def reanalyse_program(root: Path, version: str, found: dict[str, list[dict]], keep: set[str] = frozenset()) -> str | None:
    """A new analysis of the programs in `found` (Ghidra's function list for each, by its source files' folder: "" the
    .exe, a DLL's name, the one a project was started from too; a DLL's rows at the address the project gives it:
    module_rows), read by this analyse, the stubs set aside, the pieces joined, the thunks named, in place of the
    project's, keeping the work: every matched function (`keep`) keeps its extent, and what the new analysis has
    there yields to it; each function goes to the source file whose code held its address, so agents' C stays where
    it is; code no file held gets files of its own (in its program's folder). A program not in `found` keeps its
    functions. The real names and each file's compiler stay; the library functions Ghidra's Function ID knows get
    names where they have none, and are set aside again (name_library_functions), on a project whose functions
    didn't change too; a new source file gets /Oy- as its functions keep a frame (set_frame_flags), as the import's
    files do. Returns what changed, as a sentence; None: nothing did."""
    path, info, pes, old = _project_functions(root, version)
    # matched functions, and those of a program not analysed again, stay as they are, in their files
    kept = [f for f in old if f.name in keep or unit_module(f.unit) not in found]
    new = []
    for program, rows in found.items():
        pe = pes[program]
        fresh = analyse(pe, rows)
        stubs = exception_stubs(pe, [(f.addr, f.size) for f in fresh])
        fresh = merge_pieces(pe, fresh, keep={f.name for f in fresh if f.addr in stubs}, log=lambda *_: None)[0]
        own_symbols(fresh, {f.name for f in old if unit_module(f.unit) != program} | {f.name for f in new})
        new += fresh
    new = sorted([f for f in new if not any(f.addr < k.addr + k.size and k.addr < f.addr + f.size for k in kept)]
                 + kept, key=lambda f: f.addr)
    thunks = thunk_calls(pes, new)
    rows = [r for program_rows in found.values() for r in program_rows]
    # (the relocations and the thunks too: the same extents can be read with other relocations, as by the base
    # relocation table; and a call through a thunk, named as data by an older analyse, is named after the function
    # now, where the function isn't matched; its tools need "thunks" for C's call either way)
    if [(f.addr, f.size, f.name, f.relocs) for f in new] == [(f.addr, f.size, f.name, f.relocs) for f in old] \
            and thunks == (info.get("thunks") or {}):
        # (the same functions: a project made before Function ID's matches were kept gets them all the same)
        was = _library_state(root, version)
        library = name_library_functions(root, version, rows)
        return library_said(*library) if _library_state(root, version) != was else None
    # where each file's code is: its runs of neighbouring functions, as file_ranges has them (a file's debug
    # information puts its functions wherever the linker placed them, so one from its first to its last function
    # took in other files' code between). A new function no run holds goes to the file of the functions just before
    # and just after it when they're one file's: it's between two of that file's functions, with nothing of another
    # file's there; any other gets a file of its own.
    by_unit: dict[str, list[Function]] = {}
    for f in old:
        by_unit.setdefault(f.unit, []).append(f)
    spans = [(start, end, unit) for unit, its in unit_spans(by_unit, pes).items() for start, end in its]
    starts = [f.addr for f in old]
    stay = {id(f) for f in kept}
    homeless: dict[str, list[Function]] = {}
    for f in (f for f in new if id(f) not in stay):
        program = next((name for name, pe in pes.items() if pe.section_at(f.addr) is not None), next(iter(pes)))
        f.unit = next((unit for start, end, unit in spans if start <= f.addr < end and unit_module(unit) == program), "")
        if not f.unit:
            k = bisect.bisect_right(starts, f.addr)
            before, after = old[k - 1] if k else None, old[k] if k < len(old) else None
            if (before is not None and after is not None and before.unit == after.unit
                    and unit_module(before.unit) == program):
                f.unit = before.unit
        if not f.unit:
            homeless.setdefault(program, []).append(f)
    added = {}
    for program, fns in homeless.items():
        added.update({f"{program}/{u}" if program else u: fns for u, fns in units(fns, pes[program]).items()})
    added = {u: fns for u, fns in added.items() if u not in info["units"]}
    for unit, fns in added.items():
        for f in fns:
            f.unit = unit
        src = root / "src" / "auto" / f"{unit}.cpp"
        src.parent.mkdir(parents=True, exist_ok=True)
        src.write_text(f"/* {len(fns)} function{'s' if len(fns) != 1 else ''} from 0x{fns[0].addr:08X}, found by a new "
                       "analysis. */\n#include \"common.h\"\n", encoding="utf-8")
    info["units"] = {**{u: fns for u, fns in info["units"].items() if any(f.unit == u for f in new)},
                     **{u: [] for u in added}}
    if thunks:
        info["thunks"] = thunks
    else:
        info.pop("thunks", None)
    _save_functions(path, info, pes, new)
    mark_exception_stubs(root, version)
    name_import_thunks(root, version, keep)
    library = name_library_functions(root, version, rows)
    # (a file made here built as the project does, though its functions keep a frame: the import reads its files'
    # frames (create), and the start's step that reads them again passes a project at the newest analysis level by)
    framed = (set_frame_flags(root, version, only={_source(root, u) for u in added}) or 0) if added else 0
    before = {(f.addr, f.size): f.relocs for f in old}
    changed = sum((f.addr, f.size) not in before for f in new)
    relocated = sum(before.get((f.addr, f.size), f.relocs) != f.relocs for f in new)
    return (f"{len(new):,} functions (it had {len(old):,}), {changed:,} of them new or with another extent"
            + (f", {relocated:,} with other relocations" if relocated else "")
            + (f", {len(added)} new source files" if added else "")
            + (f", {framed} of them built with {FRAME_FLAG} now, as their functions keep an ebp frame"
               if framed else "")
            + f"; its {sum(f.name in keep for f in kept)} matched functions kept"
            + (f"; {library_said(*library)}" if library[1] else ""))


def _library_state(root: Path, version: str) -> tuple[str, str]:
    """functions.json's names and set_aside.json as they are, to tell whether name_library_functions changed them."""
    conf = root / "config" / version
    names = json.loads((conf / "functions.json").read_text(encoding="utf-8")).get("names")
    listed = conf / SET_ASIDE_FILE
    return json.dumps(names, sort_keys=True), listed.read_text(encoding="utf-8") if listed.is_file() else ""


def _source(root: Path, unit: str) -> str:
    """A unit's source file, as configure.py's source_of names it: .cpp, or .c in projects made before C++."""
    cpp = Path("src") / "auto" / f"{unit}.cpp"
    return cpp.as_posix() if (root / cpp).exists() or not (root / cpp).with_suffix(".c").exists() \
        else cpp.with_suffix(".c").as_posix()


def split_unit(root: Path, version: str, source: str, at: str, new: str, keep: set[str] = frozenset()) -> dict:
    """Divide `source`'s unit in functions.json at function `at` (its symbol): it and the functions after it go to
    `new`'s (src/auto/<unit>.cpp), right after it, with the file's compiler (file_compilers.json) and its flags
    (file_flags.json), /Oy- as the functions moved say (split_flags). `keep`: the matched functions (their symbols).
    Returns each config file changed, with what it held before."""
    path = root / "config" / version / "functions.json"
    text = path.read_text(encoding="utf-8")
    info = json.loads(text)
    unit = next((u for u in info["units"] if _source(root, u) == source), None)
    if unit is None:
        raise ForkError(f"{source} isn't one of the project's source files")
    m = re.fullmatch(r"src/auto/((?:[A-Za-z0-9_]+/)?[A-Za-z0-9_]+)\.(?:cpp|c)", new)
    if m is None or unit_module(m.group(1)) != unit_module(unit):
        folder = f"src/auto/{unit_module(unit)}/" if unit_module(unit) else "src/auto/"
        raise ForkError(f"{new}: this file's functions are in {folder} (a DLL's files are in a folder of its name): "
                        f"name it {folder}<name>.cpp (letters, digits, _)")
    if m.group(1) in info["units"]:
        raise ForkError(f"{new} exists already: pick another new_name")
    names = [fn["name"] for fn in info["units"][unit]]
    if at not in names[1:]:
        raise ForkError(f"{at} isn't one of {source}'s functions after its first")
    k = names.index(at)
    flags = flags_file(root, version)
    extra = file_flags(root, version)
    moved = info["units"][unit][k:]
    wanted = split_flags(root, info, unit, moved, extra.get(source, []), keep) if flags.exists() else []
    units = {}
    for u, fns in info["units"].items():
        units[u] = fns[:k] if u == unit else fns
        if u == unit:
            units[m.group(1)] = fns[k:]
    path.write_text(json.dumps({**info, "units": units}, indent=1), encoding="utf-8")
    saved = {path: text}
    compilers = compilers_file(root, version)
    if source in (own := file_compilers(root, version)):
        saved[compilers] = compilers.read_text(encoding="utf-8")
        _write_compilers(compilers, {**own, new: own[source]})
    if wanted:  # (none: the new file builds with the project's flags, and needs no line)
        saved[flags] = flags.read_text(encoding="utf-8")
        _write_compilers(flags, {**extra, new: wanted})
    return saved


def split_flags(root: Path, info: dict, unit: str, moved: list[dict], flags: list[str],
                keep: set[str] = frozenset()) -> list[str]:
    """The flags a file split off `unit` builds with: `flags` (its source's), with /Oy- as the functions `moved` say
    (keeps_frames). A new file without its source's /Oy- built its open functions that keep a frame without it, and
    none could match; one given /Oy- when its functions keep none (a tail of another original file's functions)
    can't match them either. Where nothing says, the source's flags: a matched function among `moved` (`keep`: it
    matches with them), the program not in the project, functions that don't say (all small, or with handlers), a
    64-bit program (x64 has no /Oy)."""
    # (files split off before split_flags got no flags at all: WindowsPC.on_start's step 9 gives them /Oy- when their
    # functions or their source keep a frame)
    # shortcut: one file has one set of flags, so a tail holding a matched function keeps the source's though its
    # open functions keep no frame (another original file's, after the matched one); split_file again before them
    # gives them their own, and search_flags tries one without /Oy-. Choosing per function needs per-function flags
    if keep & {fn["name"] for fn in moved}:
        return list(flags)
    try:
        pe = programs(root, info)[unit_module(unit)]
    except (OSError, KeyError, ValueError):  # (the user's copy not in the project yet)
        return list(flags)
    if pe.x64:
        return list(flags)
    frames = keeps_frames(pe, [Function(fn["addr"], fn["size"], fn["name"], [], unit) for fn in moved
                               if not fn.get("generated")])
    if frames is None:
        return list(flags)
    rest = [f for f in flags if f != FRAME_FLAG]
    return [*rest, FRAME_FLAG] if frames else rest


def compilers_file(root: Path, version: str) -> Path:
    return root / "config" / version / "file_compilers.json"


def file_compilers(root: Path, version: str) -> dict[str, str]:
    """{source file: Visual C++ version} for the files not built with the project's own (tools/configure.py reads it)."""
    try:
        return json.loads(compilers_file(root, version).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _write_compilers(path: Path, found: dict[str, str]) -> None:
    tmp = path.with_suffix(".tmp")  # a build reading it meanwhile sees the old map or the new one, never half
    tmp.write_text(json.dumps(dict(sorted(found.items())), indent=2) + "\n", encoding="utf-8")
    tmp.replace(path)
    if len(path.parents) > 2:
        mark_ninja_stale(path.parents[2], path)


def set_file_compiler(root: Path, version: str, source: str, compiler: str, default: str) -> None:
    """Build `source` with `compiler` ("MSVC/7.1"); the project's own (`default`) needs no line."""
    found = file_compilers(root, version)
    found.pop(source, None)
    if compiler.removeprefix("MSVC/") != default.removeprefix("MSVC/"):
        found[source] = compiler.removeprefix("MSVC/")
    _write_compilers(compilers_file(root, version), found)


_RANGES: dict[Path, tuple] = {}  # functions.json -> (the files its ranges read, their stamps, the ranges), as _PROGRAMS


def _stamps(paths: list[Path]) -> list[tuple[int, int]] | None:
    """Each file's (mtime, size), to read the files again only when one changed; None while one isn't there or changed
    just now (a second write within the file system's clock tick could leave the same stamp: forkengine._config_stamp)."""
    out, recent = [], time.time_ns() - 2_000_000_000
    for path in paths:
        try:
            info = path.stat()
        except OSError:
            return None
        if info.st_mtime_ns > recent:
            return None
        out.append((info.st_mtime_ns, info.st_size))
    return out


def file_ranges(root: Path, version: str) -> dict[str, list[tuple[int, int]]]:
    """{source file: [(start, end)]} of its code, from functions.json: a span per run of its functions (unit_spans).
    Where the game's debug information names a source file's functions wherever the linker placed them, other files'
    between, the file has a span per stretch of its code; one from its first function to its last took those files'
    code for its (a compiler set for an address range took them too, and the compiler map showed the file over
    them). Read again when functions.json or a program changes: the gaps between a file's functions are in its bytes."""
    path = root / "config" / version / "functions.json"
    if (known := _RANGES.get(path)) is not None and _stamps(known[0]) == known[1]:
        return known[2]
    info = json.loads(path.read_text(encoding="utf-8"))
    programs_of = _delink_tool().programs(info) if info.get("exe") else {}  # (a file that names none: every gap ends a span)
    pes = {}
    for name, (rel, _, base) in programs_of.items():
        try:  # (a program the project has no copy of: in its files every gap ends a span too)
            pes[name] = program(root, rel, base)
        except (OSError, ValueError, ForkError, struct.error):  # (struct.error: rebase reads a header cut short)
            pass
    files = {u: [Function(fn["addr"], fn["size"], fn["name"]) for fn in fns] for u, fns in info["units"].items() if fns}
    spans = unit_spans(files, pes)
    out = {_source(root, u): spans[u] for u in files}
    read = [path, *(root / rel for rel, _, _ in programs_of.values())]
    if (stamps := _stamps(read)) is not None:
        _RANGES.clear()
        _RANGES[path] = (read, stamps, out)
    return out


def set_own_compiler(root: Path, manifest: dict, compiler: str, sources: list[str]) -> list[str]:
    """`compiler` ("MSVC/7.1") as the project's own (tools/configure.py's MSVC_VERSION and the manifest's), every
    source file keeping the version it has: the map then names the files built with another."""
    version, new = manifest["version"], compiler.removeprefix("MSVC/")
    found = file_compilers(root, version)
    old = manifest.get("compiler", f"MSVC/{MSVC_DEFAULT}").removeprefix("MSVC/")
    has = {s: found.get(s, old) for s in sources}
    path = compilers_file(root, version)
    _write_compilers(path, {s: v for s, v in has.items() if v != new})
    cfg = root / "tools" / "configure.py"
    cfg.write_text(re.sub(r'^MSVC_VERSION = "[^"]*"', f'MSVC_VERSION = "{new}"', cfg.read_text(encoding="utf-8"),
                          count=1, flags=re.M), encoding="utf-8")
    mark_ninja_stale(root, path, cfg)
    (root / ".decomp.wtf.json").write_text(json.dumps({**manifest, "compiler": compiler}, indent=2), encoding="utf-8")
    return [path.relative_to(root).as_posix(), "tools/configure.py", ".decomp.wtf.json"]


# Each source file can be built with more flags than the project's (config/<version>/file_flags.json, which
# tools/configure.py reads): /Oy- above all. Visual C++'s /O2 omits the frame pointer (/Oy); a game built with /Oy-
# keeps `push ebp; mov ebp, esp` in every function that touches its stack, and no C matches it without the flag. In
# a Visual C++ 2010 game of 20,000 functions, 71% of those of 32 bytes or more keep one; in a 2005 one, 2%
FRAME_FLAG = "/Oy-"
FRAME_SHARE = 0.5  # a file whose functions keep a frame this often or more was built with /Oy-
FRAME_MIN_BYTES = 32  # a smaller function often touches no stack at all, and keeps no frame even with /Oy-
_FRAME_STARTS = (b"\x55\x8b\xec", b"\x8b\xff\x55\x8b\xec")  # push ebp; mov ebp, esp (after 2005's mov edi, edi)
_HANDLER_FRAME = b"\x64\xa1\x00\x00\x00\x00"  # mov eax, fs:[0]: an exception handler's, which keeps ebp anyway
_HANDLER_BYTES = 48  # how far into a function its handler's frame is set up


def flags_file(root: Path, version: str) -> Path:
    return root / "config" / version / "file_flags.json"


def file_flags(root: Path, version: str) -> dict[str, list[str]]:
    """{source file: flags} for the files built with more flags than the project's (tools/configure.py reads it)."""
    try:
        return json.loads(flags_file(root, version).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def set_file_flags(root: Path, version: str, source: str, flags: list[str]) -> None:
    """Build `source` with `flags` on top of the project's (none: no line)."""
    found = file_flags(root, version)
    found.pop(source, None)
    if flags:
        found[source] = list(flags)
    _write_compilers(flags_file(root, version), found)


def keeps_frames(pe: PE, functions: list[Function]) -> bool | None:
    """Whether most of these functions keep an ebp frame though no exception handler needs one (their code was
    built with /Oy-); None when none of them says (all small, or all with a handler)."""
    told = []
    for f in functions:
        head = pe.read(f.addr, min(f.size, _HANDLER_BYTES))
        if f.size >= FRAME_MIN_BYTES and _HANDLER_FRAME not in head:
            told.append(head.startswith(_FRAME_STARTS))
    return sum(told) >= FRAME_SHARE * len(told) if told else None


def frame_flags(pe: PE, groups: dict[str, list[Function]], skip: set[int] = frozenset(),
                source=lambda unit: f"src/auto/{unit}.cpp",
                evidence: dict[str, bool] | None = None) -> dict[str, list[str]]:
    """{source file: [/Oy-]} for the units whose functions keep an ebp frame (keeps_frames); a unit whose own
    functions don't say follows `evidence` (the file it was split off: _source_evidence) when it's there, else the
    whole program's.
    `skip`: functions no C makes (exception-handling stubs). None for a 64-bit program: x64's compiler has no /Oy
    (its functions keep no frame pointer unless they need one)."""
    if pe.x64:
        return {}
    every = keeps_frames(pe, [f for fns in groups.values() for f in fns if f.addr not in skip])
    out = {}
    for unit, fns in groups.items():
        file = source(unit)
        own = keeps_frames(pe, [f for f in fns if f.addr not in skip])
        if own is None and evidence and file in evidence:
            own = evidence[file]
        if own or own is None and every:
            out[file] = [FRAME_FLAG]
    return out


def _subjects(root: Path) -> list[str]:
    """The project's commit subjects, newest first ([] outside a git checkout)."""
    ok, log = ForkProject(root).git("log", "--format=%s")
    return log.splitlines() if ok else []


def _split_parents(subjects: list[str], sources: set[str]) -> dict[str, str]:
    """{source file: the file it was split off}, from the project's Split commits ("Split <file> at <function>:
    <new file>"): a file split off before #346 got no flags, so the file it came from says whether it built with
    /Oy-. Two current files of one name can't be told apart, so neither is paired."""
    by_name: dict[str, str | None] = {}
    for s in sorted(sources):
        name = Path(s).name
        by_name[name] = s if name not in by_name else None
    out = {}
    for line in subjects:
        if not line.startswith("Split "):
            continue
        old, sep, rest = line[len("Split "):].partition(" at ")
        where, sep2, new = rest.rpartition(": ")
        if not (sep and sep2 and old and where and new):
            continue
        old_src, new_src = by_name.get(old), by_name.get(new)
        if old_src and new_src and old_src != new_src:
            out.setdefault(new_src, old_src)
    return out


def _flags_chosen(subjects: list[str], sources: set[str]) -> set[str]:
    """The source files search_flags gave flags a match chose ("Build <file> with <flags>": /flags, or "(the
    project's flags only)", which leaves no entry). They keep them though the match was lost since (a tools update
    can take one back): a file without /Oy- that matched without it doesn't get it again. try_compiler's "Build
    <file> with <compiler>" names no flags."""
    out = set()
    for line in subjects:
        if not line.startswith("Build "):
            continue
        file, sep, flags = line[len("Build "):].partition(" with ")
        if sep and file in sources and flags.startswith(("/", "(")):
            out.add(file)
    return out


def _source_evidence(parents: dict[str, str], found: dict[str, list[str]], decided: set[str],
                     own: dict[str, bool | None]) -> dict[str, bool]:
    """{source file: whether the file it was split off was built with /Oy-}, for the files a Split commit says were
    split off another. The nearest file up the chain of splits that says decides: its entry in file_flags.json, a
    match that decided its flags (`decided`: matched code, or flags search_flags chose; with no entry, the project's
    flags, so no /Oy-), or its own functions (`own`: keeps_frames, what this run gives it). A chain where none says
    gives nothing: the file follows the whole program's answer."""
    out = {}
    for s in parents:
        seen, at = {s}, parents[s]
        while at is not None and at not in seen:
            if at in found:
                out[s] = FRAME_FLAG in found[at]
                break
            if at in decided:
                out[s] = False
                break
            if own.get(at) is not None:
                out[s] = own[at]
                break
            seen.add(at)
            at = parents.get(at)
    return out


def set_frame_flags(root: Path, version: str, keep: set[str] = frozenset(),
                    only: set[str] | None = None) -> int | None:
    """A project made before decompdecomp read frames, or whose files were split off before split_flags gave flags
    (WindowsPC.on_start's steps 6 and 9), gets /Oy- for the files that keep them (frame_flags), except `keep`'s
    (files with matched code: their C matches with the flags they have), the files that have an entry already and
    the files search_flags chose flags for (_flags_chosen). A file whose functions don't say follows the nearest file
    up its chain of splits that does, when the project's Split commits name them (_source_evidence). `only`: the
    files that may get flags (the source files a Reimport made: reanalyse_program); every other file stays as it is,
    and is read to say for them as a source. Returns how many files got it; None without the user's copies of the
    programs. Each of the game's DLLs is read by itself: it was built apart."""
    if missing(root, version):
        return None
    _, info, pes, functions = _project_functions(root, version)
    stubs = {fn["addr"] for fns in info["units"].values() for fn in fns if fn.get("generated")}
    found = file_flags(root, version)
    sources = {_source(root, u) for u in info["units"]}
    subjects = _subjects(root)
    groups: dict[str, dict[str, list[Function]]] = {}  # {program: {unit: its functions}}
    for f in functions:
        groups.setdefault(unit_module(f.unit), {}).setdefault(f.unit, []).append(f)
    own = {_source(root, unit): keeps_frames(pe, [f for f in fns if f.addr not in stubs])
           for name, pe in pes.items() if not pe.x64 for unit, fns in groups.get(name, {}).items()}
    decided = set(keep) | _flags_chosen(subjects, sources)  # (a match decided their flags)
    evidence = _source_evidence(_split_parents(subjects, sources), found, decided, own)
    left = decided | set(found)
    wanted = {}
    for name, pe in pes.items():
        wanted.update({s: v for s, v in frame_flags(pe, groups.get(name, {}), stubs, lambda unit: _source(root, unit),
                                                    evidence).items() if s not in left})
    if only is not None:
        wanted = {s: v for s, v in wanted.items() if s in only}
    if wanted:  # (none: no file of it, which a step that changed nothing would leave behind)
        _write_compilers(flags_file(root, version), {**found, **wanted})
    return len(wanted)


# ---------------------------------------------------------------------------------------------------- the project


def configure_settings(text: str, compiler: str, pe: PE, log=print, modules: list[Module] = (),
                       ehsc: bool | None = None, cl_flags: list[str] | None = None) -> str:
    """tools/configure.py's settings for the game (its `text`, the template's): the Visual C++ it builds with, and the
    flags that version and the program need: /EHsc for /GX from 2005 on (saying /GX warns on every file), and /MD
    for a program built with /MD (builds_md: then the C runtime's headers declare its functions as imports, `call
    [__imp__strncpy]`, as the game's code calls them). The flags are the whole project's, the game's own DLLs'
    files too: one of `modules` built the other way is told, as its calls into the C runtime may not match. A console
    with flags of its own (`cl_flags`: an Xbox game's /GL and /LTCG) has them replace CL_FLAGS, and `ehsc` says what
    /GX becomes when the compiler isn't one of the packs' (a kit's own-..., whose pack isn't asked)."""
    text = text.replace(f'MSVC_VERSION = "{MSVC_DEFAULT}"', f'MSVC_VERSION = "{compiler}"')
    if cl_flags is not None:
        text = re.sub(r"^CL_FLAGS = \[[^\]]*\].*$", f"CL_FLAGS = {json.dumps(cl_flags)}", text, count=1, flags=re.M)
    else:
        if ehsc is None:
            ehsc = compiler_pack(compiler) != "msvc"
        if ehsc:
            text = text.replace('"/GX"]  # /GX:', '"/EHsc"]  # /EHsc (/GX before 2005):')
        md = builds_md(pe, compiler)
        if md:
            text = text.replace('"/EHsc"]  # /EHsc', '"/EHsc", "/MD"]  # /MD: its C runtime is a DLL, as the program '
                                'imports it; /EHsc')
            log(f"it imports its C runtime from {', '.join(dll_runtime(pe))}: it builds with /MD, so the C runtime's "
                "headers declare their functions as imports")
        for m in modules:
            if builds_md(m.pe, m.built.pack_version) != md:
                how = f"from {', '.join(dll_runtime(m.pe))} (/MD)" if not md else "built in (/MT)"
                log(f"{m.rel} takes its C runtime {how}, unlike the program: its files build {'with' if md else 'without'}"
                    " /MD all the same (a project's flags are the whole game's), so its calls into the C runtime may not "
                    "match (ROADMAP.md, Newer Windows games)")
    return text


def builds_md(pe: PE, compiler: str) -> bool:
    """Whether a program's files build with /MD: it imports its C runtime from DLLs (dll_runtime), and it builds
    with Visual C++ 2015 or newer, a pack's or the user's own (DLL_RUNTIME_FROM: older ones' runtimes, msvcrt and
    msvcr71, aren't yet)."""
    # (a copy's: its cl.exe's, "own-19.29.30137"; a fourth number names a copy when another of that build number is
    # set up, "own-14.0.50727.762")
    if own := re.fullmatch(r"own-(\d+\.\d+\.\d+(?:\.\d+)?)(?:-x64)?", compiler or ""):
        version = rich_version(own.group(1))[0]
    else:
        version = m.group() if (m := re.match(r"\d+\.\d+", compiler or "")) else None
    return bool(dll_runtime(pe)) and version is not None and _version_key(version) >= DLL_RUNTIME_FROM


def dll_runtime(pe: PE) -> list[str]:
    """The DLLs of the C runtime the program imports from (C_RUNTIME_DLL): none, it has its own copy (/MT)."""
    return [dll for dll in pe.dlls if C_RUNTIME_DLL.fullmatch(dll)]


def compiler_pack(version: str) -> str:
    """The pack a Visual C++ comes in (the `into` of its part in toolchains.toml)."""
    pack = next((p for p in MSVC_PACKS if any(part.get("into") == version for part in toolchains.get(p).parts)), None)
    if pack is None:
        raise ForkError(f"decompdecomp has no Visual C++ {version}; it has {', '.join(_pack())}")
    return pack


# the lines of tools/configure.py a project keeps when its tools are brought up to date: what create (and the
# Settings panel, set_own_compiler) wrote for the game, and the flags its README says the user may change
KEPT_SETTINGS = (r'^MSVC_VERSION = "[^"]*"', r"^CL_FLAGS = \[[^\]]*\]", r"^LTCG = (?:True|False)")


def tools_version() -> str:
    """The template's build tools, as a short hash: a project whose manifest says another version gets them when the
    app starts (WindowsPC.on_start), so every change to them reaches every project."""
    digest = hashlib.sha1()
    for src in sorted((TEMPLATE / "tools").glob("*.py")):
        digest.update(src.name.encode() + b"\0" + src.read_bytes())
    return digest.hexdigest()[:12]


def write_tools(root: Path, version: str) -> list[str]:
    """The template's build tools in a project made by an older decompdecomp (agents never edit tools/:
    forks/project.py), keeping its configure.py's settings (KEPT_SETTINGS), and the map of each file's compiler the
    new configure.py reads. A project kept the tools it was made with, so names.py's constructors and destructors
    never reached one. Returns the files that changed."""
    cfg = root / "tools" / "configure.py"
    now = cfg.read_text(encoding="utf-8") if cfg.exists() else ""
    changed = []
    for src in sorted((TEMPLATE / "tools").glob("*.py")):
        text = src.read_text(encoding="utf-8")
        if src.name == "configure.py":
            for setting in KEPT_SETTINGS:
                if m := re.search(setting, now, re.M):
                    text = re.sub(setting, lambda _: m.group(0), text, count=1, flags=re.M)
        dest = root / "tools" / src.name
        if not dest.exists() or dest.read_text(encoding="utf-8") != text:
            dest.write_text(text, encoding="utf-8")
            changed.append(f"tools/{src.name}")
    for kept in (compilers_file(root, version), flags_file(root, version)):  # (configure.py's build reads them)
        if changed and not kept.exists():
            kept.write_text("{}\n", encoding="utf-8")
            changed.append(kept.relative_to(root).as_posix())
    return changed


def tool_args(kit_ids=()) -> list[str]:
    """configure.py arguments pointing at decompdecomp's pinned tools: every installed compiler pack, 6.0-7.1's
    last, as an older project's configure.py keeps only the last --msvc (its projects build with 6.0 to 7.1), and
    the compilers in the user's copies of the kits `kit_ids` (the console's Console.kits: --own). A user with no pack
    installed still builds with those copies alone. Nothing about wine: a 2017 file finds it when it builds
    (WindowsPC.build_env), so no configure.py, older or new, is given an argument it doesn't know."""
    own = kits.compilers(kit_ids)
    packs = [p for p in reversed(MSVC_PACKS) if toolchains.installed(p) is not None]
    if not packs and not own:
        raise ForkError("PC games are built with Microsoft Visual C++, which is proprietary: install it in Setup "
                        "(Visual C++) if you accept that, then try again")
    args = [arg for p in packs for arg in ("--msvc", str(toolchains.path(p)))]
    if toolchains.get("wibo").supported and sys.platform != "win32":
        toolchains.ensure("wibo", log=lambda *_: None)
        args += ["--wibo", str(toolchains.binary("wibo"))]
    return [*args, *own_compiler_args(own)]


def own_compiler_args(compilers) -> list[str]:
    """configure.py's arguments for compilers of the user's own (kits.OwnCompiler: a kit's, not a pack's)."""
    return [arg for c in compilers for arg in ("--own", ",".join([f"{c.version}={c.runner or 'none'}", str(c.exe),
                                                                  *map(str, c.includes)]))]


def own_versions(args: list[str]) -> set[str]:
    """The versions configure.py arguments name compilers of the user's own for (own_compiler_args)."""
    return {args[i + 1].split("=", 1)[0] for i, a in enumerate(args[:-1]) if a == "--own"}


def dll_own(module: Module, compiler: str, args: list[str]) -> bool:
    """Whether the files of one of the game's DLLs build with a compiler of the user's own: the DLL was built with
    another Visual C++ than the program's, and the user has a copy of that one (create gives its files that one)."""
    return module.built.pack_version != compiler and module.built.pack_version in own_versions(args)


def wine_compilers(compiler: str, own: bool, modules: list[Module],
                   args: list[str]) -> list[tuple[str, kits.OwnCompiler]]:
    """The compilers of the user's own that a project builds with through wine, each with what builds with it: the
    program's, and the game's DLLs' that build with a copy of their own (dll_own). A copy runs through wine when its
    kit says (OwnCompiler.runner: Visual C++ 2015 and newer, and a 64-bit-hosted cl.exe), as a pack's does."""
    # (a DLL's copy is the one describe found for it, Build.own: the user's copies aren't read again for it)
    builds = [("this game", kits.own_compiler(compiler))] if own else []
    builds += [("the game's DLL " + m.rel, m.built.own) for m in modules if dll_own(m, compiler, args)]
    return [(whose, c) for whose, c in builds if c is not None and c.runner == "wine"]


def check_wine(through: list[tuple[str, kits.OwnCompiler]], log) -> None:
    """A project that builds with a compiler of the user's own that wine runs gets what a pack's does when it's
    installed (toolchains._install). A copy had neither, as Setup only records its folder: without wine the import ran
    Ghidra over the whole game for minutes and stopped at the first build's cl.exe (compile.py's wine_setup); with
    wine and no pack that needs it, nothing had made the app's prefix, so the first build's cl.exes all started wine
    on an empty one at once, racing wine's own first run (a slow computer: compile.py's timeout). So wine's lack is
    said before Ghidra installs or runs, and the prefix is made once, here. `through`: what builds with each
    (wine_compilers), for the error. Windows runs the compilers itself: nothing is checked there."""
    if not through or not wine.needed():
        return
    whose, compiler = through[0]
    if problem := wine.problem("it"):
        raise ForkError(f"{whose} builds with {compiler.name}, which needs what this computer lacks: {problem}")
    try:
        wine.prepare(log=lambda line: log(line.strip()))  # (its line is indented for a pack's install log)
    except RuntimeError as error:
        raise ForkError(f"{whose} builds with {compiler.name}, which runs through wine, and {error}") from None


TYPES_H = """/* Basic types for this decompilation (32-bit x86, Visual C++, written in C++). Agents add structs, classes and
 * prototypes here or in new headers next to it.
 *
 * The game's functions are func_<address> and its data D_<address>: write them as free functions or as a class's
 * methods (`void Town::func_0041B470(int id)`), with the original's calling convention (methods: this in ecx; free
 * functions: __cdecl, __stdcall or __fastcall, as the code shows). The build gives what they compile to the
 * original's symbol names, so any C++ name mangling pairs with the game's code. Data: `extern int D_00402034;`. */
#ifndef COMMON_H
#define COMMON_H

typedef signed char s8;
typedef unsigned char u8;
typedef signed short s16;
typedef unsigned short u16;
typedef signed int s32;
typedef unsigned int u32;
typedef __int64 s64;
typedef unsigned __int64 u64;
typedef float f32;
typedef double f64;
typedef int BOOL;
#define TRUE 1
#define FALSE 0
#ifndef NULL
#define NULL 0
#endif

#endif
"""

# how a 64-bit game's functions were found, for its README.md (create): its .pdata and the code between its entries
FOUND_BY_X64 = "listed in the program's own table of them (.pdata) or found between its entries"

# a 64-bit game's common.h says x64's: one calling convention (the first four arguments in rcx, rdx, r8 and r9),
# names without decoration, addresses of 9 digits or more
TYPES_H_X64 = TYPES_H.replace("(32-bit x86, Visual C++, written in C++)",
                              "(64-bit x64, Visual C++, written in C++)").replace(
    """ * The game's functions are func_<address> and its data D_<address>: write them as free functions or as a class's
 * methods (`void Town::func_0041B470(int id)`), with the original's calling convention (methods: this in ecx; free
 * functions: __cdecl, __stdcall or __fastcall, as the code shows). The build gives what they compile to the
 * original's symbol names, so any C++ name mangling pairs with the game's code. Data: `extern int D_00402034;`. */""",
    """ * The game's functions are func_<address> and its data D_<address>: write them as free functions or as a class's
 * methods (`void Town::func_140001000(int id)`). x64 has one calling convention: the first four arguments in rcx,
 * rdx, r8 and r9 (floats in xmm0 to xmm3; a method's `this` is the first), the rest on the stack. The build gives
 * what they compile to the original's symbol names, so any C++ name mangling pairs with the game's code. Data:
 * `extern int D_140003000;`. */""")

# what common.h defines already: the game's typedefs of these names are left out of its types (cheader.Header)
HEADER_NAMES = {name for pair in re.findall(r"typedef [^;]*\b(\w+);|#define (\w+)", TYPES_H) for name in pair if name}
DEBUG_TYPES = "debug_types.h"  # include/: the game's own types and globals, from its debug information
DEBUG_FILE = "debug.json"  # config/<version>/: what each function's brief says from it (WindowsPC.debug_of)
DEBUG_TYPES_NOTE = """/* The game's own types and global variables, from the debug information it shipped with (decompdecomp wrote
 * them at import): each field is at the offset the game has it (the comments say where). Use these names; don't
 * declare them again. */
#ifndef DEBUG_TYPES_H
#define DEBUG_TYPES_H

"""


def debug_names(info, functions: list[Function]) -> dict[str, str]:
    """functions.json's "names" from the game's debug information: each function Ghidra found (func_<address>) and
    each datum (D_<address>) by the name the game gave it (rename_symbol's form, which names.py reads)."""
    found = {f.addr for f in functions}
    names = {}
    for n in info.named:
        if n.function and n.address in found:
            names[f"func_{n.address:08X}"] = n.name
        elif not n.function and n.address not in found:
            names[f"D_{n.address:08X}"] = n.name
    return dict(sorted(names.items()))


def write_debug(root: Path, version: str, info) -> None:
    """The game's types and globals for include/ (common.h includes them), and its functions' prototypes,
    parameters and locals for their briefs (config/<version>/debug.json)."""
    if info.functions:
        (root / "config" / version / DEBUG_FILE).write_text(json.dumps(
            {f"func_{addr:08X}": known for addr, known in sorted(info.functions.items())}, indent=1), encoding="utf-8")
    if info.header:
        (root / "include" / DEBUG_TYPES).write_text(DEBUG_TYPES_NOTE + info.header + "\n#endif\n", encoding="utf-8")
        common = root / "include" / "common.h"
        text = common.read_text(encoding="utf-8")
        common.write_text(text[:text.rindex("#endif")] + f'#include "{DEBUG_TYPES}"\n\n#endif\n', encoding="utf-8")


def debug_of(root: Path, version: str, symbol: str) -> dict | None:
    """What the game's debug information says about a function, by its symbol (_func_0041B470@8)."""
    m = re.search(r"func_[0-9A-Fa-f]{8,16}", symbol)
    try:
        known = json.loads((root / "config" / version / DEBUG_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return known.get(m.group(0)[:5] + m.group(0)[5:].upper()) if m else None


def _header_compiles(root: Path, version: str, unit: str, log, platform: str = "pc") -> bool:
    """Whether a source file that includes common.h, with the game's types, builds: a header that doesn't would fail
    every attempt in every file. `platform`: the project's console (at create, before its manifest says)."""
    obj = (Path("build") / version / _source(root, unit)).with_suffix(".obj").as_posix()
    return ForkProject(root).run(["ninja", obj], log=log, timeout=TOOL_SECONDS, platform=platform)[0]


_PROGRAMS: dict[tuple, list[PE]] = {}  # (each file's path and _stamp) -> the parsed programs, for data_bytes


def _stamp(path: Path) -> tuple[str, tuple[int, int, int] | None]:
    """A file's path and what says it changed (its modification time, status-change time and size), for the key of
    the parsed programs: None where there's no file (the copy isn't in the project yet, a DLL's is missing), so the key
    is made all the same and reading the file says so. The status-change time catches a copy that kept the old one's
    modification time (cp -p, rsync -t, a Finder copy); on Windows it's the creation time, and the size helps there."""
    try:
        st = path.stat()
        return str(path), (st.st_mtime_ns, st.st_ctime_ns, st.st_size)
    except OSError:
        return str(path), None


def _functions_json(config: Path) -> dict:
    return json.loads(config.read_text(encoding="utf-8")) if config.is_file() else {}


def _programs_of(root: Path, manifest: dict) -> list[PE]:
    """The user's copies (the .exe, then the game's DLLs: functions.json's "modules"), parsed once per change of any
    of them (a diff reads several constants): the key is every file's path and stamp, a DLL's too. functions.json
    says which DLLs there are: it's read when it changed, and until then they're the ones the key names."""
    exe, config = root / manifest["game"]["path"], root / "config" / manifest["version"] / "functions.json"
    head = (_stamp(exe), _stamp(config))
    known = next(iter(_PROGRAMS.copy()), ())  # (its one entry's files: a copy, another agent's thread may replace it)
    info = None
    if known[:len(head)] == head:
        dlls = [Path(path) for path, _ in known[len(head):]]
    else:
        info = _functions_json(config)
        named = _delink_tool().programs(info) if info.get("modules") else {}
        dlls = [root / path for name, (path, _, _) in named.items() if name]
    key = (*head, *(_stamp(path) for path in dlls))
    found = _PROGRAMS.get(key)
    if found is None:
        if info is None:  # (a DLL changed under a functions.json that didn't)
            info = _functions_json(config)
        modules = programs(root, info) if info.get("modules") else {}
        found = [read_pe(exe.read_bytes()), *(pe for name, pe in modules.items() if name)]
        _PROGRAMS.clear()
        _PROGRAMS[key] = found
    return found


def _program_at(root: Path, manifest: dict, addr: int) -> PE | None:
    """The program (the .exe or one of the game's DLLs) whose sections hold `addr`, or None."""
    return next((pe for pe in _programs_of(root, manifest) if pe.section_at(addr) is not None), None)


def data_bytes(root: Path, manifest: dict, addr: int, length: int) -> bytes | None:
    """The bytes at an address of the user's copy, or None (not in it, uninitialized, no copy)."""
    try:
        pe = _program_at(root, manifest, addr)
    except Exception:  # no copy, or one that doesn't parse: the diff goes without values
        return None
    if pe is None:
        return None
    data = pe.read(addr, length)
    return data if data and len(data) == length else None


def _named_data(root: Path, manifest: dict, name: str) -> str | None:
    """The D_<address> a real name stands for (functions.json's "names", kept by rename_symbol), or None: a helper
    that renamed a global could no longer read_data it by its name."""
    try:
        info = json.loads((root / "config" / manifest["version"] / "functions.json").read_text(encoding="utf-8"))
    except (OSError, KeyError, ValueError):
        return None
    return next((key for key, real in (info.get("names") or {}).items() if real == name and key.startswith("D_")), None)


def read_data(root: Path, manifest: dict, name: str, length: int = READ_DEFAULT_BYTES) -> str:
    """What read_data shows on a PC project: the bytes at a D_<address> (or any address) in the user's copy, the
    addresses its words point to (in any of the game's programs), and a string or floats when it reads as one."""
    m = re.fullmatch(r"_?D_([0-9A-Fa-f]{8,16})|(?:0x)?([0-9A-Fa-f]{6,16})", name)
    real = None
    if m is None and (key := _named_data(root, manifest, name)) is not None:  # a real name given since
        real, m = name, re.fullmatch(r"D_([0-9A-F]{8,16})()", key)
    if m is None:
        raise ForkError(f"`{name}` isn't data by address or a real name of data: PC data is named D_<address> "
                        "(D_00402034; a 64-bit game's D_140003000) until rename_symbol names it")
    addr = int(m.group(1) or m.group(2), 16)
    pe = _program_at(root, manifest, addr)
    if pe is None:
        spans = ", ".join(f"0x{p.image_base:08X}-0x{p.image_base + p.image_size:08X}"
                          for p in _programs_of(root, manifest))
        raise ForkError(f"0x{addr:08X} isn't in the game's program or its DLLs (they span {spans})")
    sec = pe.section_at(addr)
    n = max(READ_MIN_BYTES, min(int(length or READ_DEFAULT_BYTES), READ_MAX_BYTES))
    data = pe.read(addr, n)
    out = [f"{real + ' = ' if real else ''}D_{addr:08X} ({sec.name}+0x{addr - sec.va:X}, {n} bytes)"]
    if not data:
        return out[0] + f": uninitialized data ({sec.name}), zeros at start-up."
    for i in range(0, len(data), HEX_ROW_BYTES):
        chunk = data[i:i + HEX_ROW_BYTES]
        out.append(f"  +0x{i:03X}: {chunk.hex(' '):<47}  {''.join(chr(c) if c in PRINTABLE else '.' for c in chunk)}")
    words = [w for (w,) in struct.iter_unpack("<I", data[:len(data) // 4 * 4])]
    width, form = (8, "<Q") if pe.x64 else (4, "<I")  # (a 64-bit program's pointers are 8 bytes)
    every = _programs_of(root, manifest)  # (a pointer from the .exe into a game's DLL, or back, is one too)
    ptrs = [(width * i, w) for i, (w,) in enumerate(struct.iter_unpack(form, data[:len(data) // width * width]))
            if any(p.contains(w) for p in every)]
    if ptrs:
        out.append("pointers in it: " + ", ".join(f"+0x{at:X} -> 0x{w:08X}" for at, w in ptrs[:POINTERS_SHOWN]))
    floats = [struct.unpack("<f", struct.pack("<I", w))[0] for w in words[:FLOATS_SHOWN]]
    smallest, biggest = PLAUSIBLE_FLOAT
    if words and any(smallest < abs(x) < biggest for x in floats):
        out.append("as f32: " + ", ".join(f"{x:g}" for x in floats))
    text = data.split(b"\0", 1)[0]
    if len(text) >= MIN_STRING_CHARS and all(c in PRINTABLE or c in b"\t\n" for c in text) and not (ptrs and ptrs[0][0] == 0):
        out.append(f"as a string: {json.dumps(text.decode('latin-1'))}")
    return "\n".join(out)


CODE_SHOWN = 5  # functions a rebuild that differs names


def _template_tool(name: str):
    """One of the template's build tools (tools/<name>.py), as a module: the rebuild check runs the template's
    rebuild.py, so a project made before it was written is checked the same way."""
    import importlib.util

    spec = importlib.util.spec_from_file_location(f"pc_tools_{name}", TEMPLATE / "tools" / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def check_code(root: Path, version: str, log=print) -> dict:
    """The rebuild check of a PC project: the whole program rebuilt from the project (tools/rebuild.py: every
    function's code at its address, from what src/ compiles to where that is the game's code, else from the delinked
    objects, each relocation filled in with the address its symbol names), compared with the user's copy, byte for
    byte: {"identical", "detail", "what"}. A change to the project's functions (a join) is checked against it too: a
    function cut too long or too short, or a relocation to the wrong place, comes out different."""
    report = _template_tool("rebuild").rebuild(Path("config") / version / "functions.json", Path("build") / version,
                                               root)
    if report["differ"] or not report["identical"]:
        differ = report["differ"] or ["the program (outside its functions)"]
        detail = (f"{len(differ)} functions rebuilt from the delinked objects differ from your copy: "
                  f"{', '.join(differ[:CODE_SHOWN])}{'…' if len(differ) > CODE_SHOWN else ''}")
        log(f"note: {detail}")
        return {"identical": False, "detail": detail}
    c, n = len(report["c"]), report["functions"]
    each = ""
    if len(report["programs"]) > 1:  # each program's own count: a DLL's rebuild is checked against that DLL
        each = "; by program: " + ", ".join(f"{Path(r['output']).name} {r['functions']:,}"
                                             for r in report["programs"].values())
    log(f"the game's program rebuilt from the project ({report['output']}, {c:,} of its {n:,} functions from C) is "
        f"your copy, byte for byte{each}")
    return {"identical": True, "detail": f"identical: the whole program ({report['size']:,} bytes); its {n:,} "
                                         f"functions ({report['bytes']:,} bytes of code), {c:,} of them from C{each}",
            "what": "The game's program, rebuilt from the project,"}


def _program_units(pe: PE, found: list[dict], log, sources: dict[int, str] | None = None) -> dict[str, list[Function]]:
    """One program's functions (from Ghidra's rows, `found`), its exception-handling stubs kept whole and the
    pieces Ghidra cut off joined to their function, in source files (the game's own, where its debug information
    names them: `sources`)."""
    functions = analyse(pe, found)
    # the stubs first, as a project made before gets them (WindowsPC.on_start): no join takes one
    stubs = exception_stubs(pe, [(f.addr, f.size) for f in functions])
    functions, _ = merge_pieces(pe, functions, keep={f.name for f in functions if f.addr in stubs}, log=log)
    return units(functions, pe, sources)


def no_code(pe: PE, found: list[dict]) -> str:
    """Why an import stops when analyse kept none of Ghidra's functions (`found`): the sections they're in that the
    program's headers don't mark as code, which is what a protector leaves, and an unpacker that doesn't write the
    headers again (#408). Functions kept out for another reason (past the code the loader maps) are only counted."""
    count = f"{len(found):,} function{'s' if len(found) != 1 else ''}"
    data = [s for s in pe.sections if not s.code and any(pe.section_at(r["entry"]) is s for r in found)]
    if not data:
        return (f"Ghidra found {count} in this program, but none in code decompdecomp can read, so there is nothing "
                "to start.")
    where = " and ".join(f"{s.name or 'an unnamed section'} (at 0x{s.va:08X})" for s in data)
    return (f"Ghidra found {count} in this program, but its headers mark no code where they are: {where}. A packed or "
            "protected program is like this, and decompdecomp never unpacks or gets around protection. One that is "
            "unpacked already can be like this too, when the unpacker left its headers as they were: mark the section "
            "that holds its code as code (its flags: 0x60000020, code that can be run and read), then import it again.")


def own_symbols(functions: list[Function], taken: set[str]) -> None:
    """A program's functions whose symbols another program of the project has (the .exe's and a DLL's import thunks
    for one import: _RtlUnwind@16, ?start@App@@QAEXXZ) go by their address instead, as other functions do, and so do
    the calls to them: a symbol names one address in the project (rebuild.py, names.py). A C++ name's goes by the bare
    address (func_10001000), as there's no decoration of it to keep. `taken` gets this program's symbols."""
    renamed = {}
    for f in functions:
        if f.name in taken:
            new = f"func_{f.addr:08X}" if f.name.startswith("?") else \
                re.sub(r"^([_@]?)[^@]+", rf"\g<1>func_{f.addr:08X}", f.name, count=1)
            renamed[f.name], f.name = new, new
        taken.add(f.name)
    for f in functions if renamed else ():
        f.relocs = [(off, kind, renamed.get(name, name), addend) for off, kind, name, addend in f.relocs]


def name_dll(module: str, pe: PE, functions: list[Function], info, real: dict[str, str], taken: set[str]) -> int:
    """Names a DLL's functions and data in `real` (functions.json's "names"): its debug information's names first
    (`info`; None: it has none), then its exports'. A C name another program has too (`taken`: an engine's and a
    game's DLL both export their interface) gets the DLL's name (`module`) in front; a method's other overloads stay
    by address. Returns how many functions it named."""
    starts = {f.addr for f in functions}
    names = list(debug_names(info, functions).items()) if info is not None else []
    names += [(f"func_{addr:08X}" if addr in starts else f"D_{addr:08X}", name)
              for addr, name in sorted(exports(pe).items())]
    named = 0
    for key, name in names:
        real_name = next((n for n in (name, *([f"{module}_{name}"] if "::" not in name else [])) if n not in taken),
                         None)
        if real_name is not None and key not in real:
            real[key] = real_name
            taken.add(real_name)
            named += key.startswith("func_")
    return named


def ensure_ghidra(log) -> None:
    """Ghidra, and a JDK for it when this computer has none, installed where they aren't, for an import and a reimport
    alike. A Ghidra without its decompiler isn't installed (toolchains._unbuilt): a Mac's from before decompdecomp
    built the decompiler is installed again here, and a reimport with it would have named every function as Ghidra
    gave it, every one with no calling convention."""
    from ...forks import ghidra

    if ghidra.available():
        return
    if ghidra.java_home() is not None and toolchains.installed("jdk") is None:
        log("installing a Java development kit for Ghidra (200 MB, once): this computer has none of its own")
        toolchains.ensure("jdk", log=log)
    if toolchains.installed("ghidra") is None:
        log("installing Ghidra (540 MB, once): it finds the functions in PC programs")
        toolchains.ensure("ghidra", log=log)


def module_rows(ghidra, module: Path, moved: int) -> list[dict]:
    """Ghidra's functions of a DLL (one of the game's, or the one a project was started from), at the address the
    project gives it (`moved` from the one its header prefers, where Ghidra reads it). Its own names (its exports,
    its debug information) go to "names" instead, as several DLLs export the same names (an engine's and a game's
    DLL both export their interface)."""
    return [{**r, "entry": r["entry"] + moved, **({"end": r["end"] + moved} if "end" in r else {}),
             "source": "DEFAULT"} for r in ghidra.functions(module)]


def _run(cmd: list[str], root: Path, what: str, log, platform: str = "pc") -> None:
    """A step of the import's, before the project's manifest names its console (`platform`: what its builds need,
    Console.build_env: an Xbox game's link-time code generation runs Visual C++'s linker through wine)."""
    ok, tail = ForkProject(root).run(cmd, log=log, timeout=TOOL_SECONDS, platform=platform)
    if not ok:
        raise ForkError(f"{what} failed:\n{tail[-ERROR_TAIL:]}")


def create(root: Path, game: Path, *, compiler: str | None = None, log=print, info: dict | None = None,
           platform: str = "pc", what: str | None = None,
           cl_flags: list[str] | None = None, game_step: str = "", args: list[str] | None = None, plan=None,
           ltcg: bool | None = None) -> dict:
    """Make the project in `root` (which must not exist yet) and build it once. Returns facts about the game. Another
    console whose games are x86 programs in another format gives the program as a PE (`game`) and says what it is
    (`info`, as game_info's; `platform`, `what`), its compiler flags (`cl_flags`), how the README's reader gets the
    program into orig/ (`game_step`) and its configure.py arguments (`args`, with its kits' compilers:
    own_compiler_args): consoles/xbox/. `plan(pe, functions)`, called once the functions are found:
    {"cl_flags": ..., "prepare": fn(root, groups), "manifest": {...}}, the console's choices that depend on what the
    program turned out to be (an Xbox game built with link-time code generation, forks/ltcg.py): other flags,
    files and settings before the first build, and keys for the manifest."""
    from ...forks import ghidra

    info = info or game_info(game, ltcg)
    version = info["id"]
    compiler = (compiler or f"MSVC/{info['compiler']}").removeprefix("MSVC/")
    from . import X64_SUFFIX, WindowsPC

    target = info.get("target", "x86")  # (another console's info may not say: its programs are 32-bit x86 ones)
    shown = compiler_name(f"MSVC/{compiler}")  # (what the log and the errors call it, as Settings does)
    if (theirs := "x64" if compiler.endswith(X64_SUFFIX) else "x86") != target:
        # (review of #138: the import's list offered MSVC/14.16-x64 for a 32-bit game, whose project then built x64
        # objects that can never match its code)
        raise ForkError(f"{shown} makes {theirs} code, and this game is an {target} program: none of "
                        f"its functions could match. Choose a compiler for {target} (or let decompdecomp pick from "
                        "the program)")
    log(f"the program: {info['summary']}")
    for why in info["cannot_match"]:
        log(f"what can't match: {why}")
    own = compiler in own_versions(args or ())  # (a compiler of the user's own: in a kit, not a pack)
    if not info["cannot_match"]:
        # (a console that doesn't track "exact" (consoles/xbox: always its own compiler) gets the plain word; a
        # copy of the user's own that's another build of the game's version says so whole in compiler_why)
        log(f"it can match: decompdecomp builds with {shown}" if info.get("exact", True) else
            f"much of it can match: {info['compiler_why']}" + ("" if own else f" {shown}"))
    pack = "msvc" if own else compiler_pack(compiler)
    # (installed() is None too when a pack's headers aren't installed, or toolchains.toml changed it: install again)
    if not own and (toolchains.installed(pack) is None or not (toolchains.path(pack) / compiler).is_dir()):
        raise ForkError(f"this game builds with {shown}, which comes in {toolchains.get(pack).name}: "
                        "install it in Setup (Compilers & tools) if you accept its licence, then try again")
    if not own and (problem := toolchains.runtime_error(pack)):  # (2017's runs through wine off Windows)
        raise ForkError(f"this game builds with {shown}, which needs what this computer lacks: {problem}")
    args = args or tool_args()
    pe = read_pe(game.read_bytes())
    # (its source files' folder, `module`, isn't its id, which names config/<id>/ and orig/<id>.dll: My-Engine.dll's
    # files are in src/auto/my_engine/, as they are beside an .exe, and its id is myengine)
    module, ext = (module_name(game), ".dll") if is_dll(pe.data) else ("", ".exe")
    program_file = f"{version}{ext}"
    if module:
        log(f"{game.name} is a DLL: this project is for it alone, not for the programs beside it")
    modules, left_out = ([], []) if module else find_modules(game, pe)
    if modules or left_out:  # (before check_wine: its error may name one of them)
        log(f"the game's own DLLs beside {game.name}: {', '.join(m.rel for m in modules) or 'none'}")
    for line in left_out_lines(left_out):
        log(line)
    # (the program's and its DLLs' compilers of the user's own that wine runs: wine's lack is said and the app's
    # prefix made before Ghidra is installed or run, as a pack's are before it's downloaded and when it's installed)
    check_wine(wine_compilers(compiler, own, modules, args), log)
    ensure_ghidra(log)
    log(f"analysing {game.name} with Ghidra (finds every function; a big game takes a few minutes)")
    found = module_rows(ghidra, game, 0) if module else ghidra.functions(game)
    if not found:
        why = (info["cannot_match"] or ["a program that is packed or protected in a way decompdecomp doesn't recognise "
                                        "shows none: decompdecomp never unpacks or gets around protection"])[0]
        raise ForkError(f"Ghidra found no functions in this program: {why}.")
    debug = debuginfo.find(game, pe.data, HEADER_NAMES, log=log)
    if debug is not None:
        log(f"{debug.source}: {debug.info.summary()}")
    groups = _program_units(pe, found, log, debug.info.units if debug is not None else None)
    if module:
        groups = {f"{module}/{u}": fns for u, fns in groups.items()}
    if not groups:  # (with no source file, build.ninja's delink rule makes nothing: "expected path", said ninja)
        raise ForkError(no_code(pe, found))
    log(f"{sum(map(len, groups.values()))} functions; {info['compiler_why']}: {shown}")
    if plan is None and info.get("ltcg"):
        plan = _whole_program_plan()
    functions = [f for fns in groups.values() for f in fns]
    plan = plan(pe, functions) if plan is not None else {}
    cl_flags = plan.get("cl_flags", cl_flags)
    pes, file_compilers = {module: pe}, {}
    debugs = [debug.info] if debug is not None else []
    real = debug_names(debug.info, functions) if debug is not None and not module else {}
    taken = {re.sub(r"^[_@]|@\d+$", "", f.name) for f in functions} | set(real.values())
    if module:
        named = name_dll(module, pe, functions, debug.info if debug is not None else None, real, taken)
        log(f"{named} functions named by its " + ("debug information and " if debug is not None else "") + "exports")
    symbols = {f.name for f in functions}
    rows_found = list(found)  # (every program's Ghidra rows, at the project's addresses: name_library_functions)
    for m in modules:
        pes[m.name] = m.pe
        moved = m.pe.image_base - m.preferred
        where = (f"at 0x{m.pe.image_base:08X}, its own address" if not moved else
                 f"at 0x{m.pe.image_base:08X}: the program or a DLL before it has its own address, 0x{m.preferred:08X}, "
                 "so it's moved by its base relocations, as Windows moves it")
        log(f"analysing {m.rel} with Ghidra: {m.built.summary()}, {where}")
        rows = module_rows(ghidra, m.path, moved)
        rows_found += rows
        found_debug = debuginfo.find(m.path, m.pe.data, HEADER_NAMES, log=log)  # (read at its address in the project)
        if found_debug is not None:
            log(f"{m.rel}: {found_debug.source}: {found_debug.info.summary()}")
            debugs.append(found_debug.info)
        made = {f"{m.name}/{u}": fns for u, fns in _program_units(
            m.pe, rows, log, found_debug.info.units if found_debug is not None else None).items()}
        own_symbols([f for fns in made.values() for f in fns], symbols)
        groups.update(made)
        its = [f for fns in made.values() for f in fns]
        named = name_dll(m.name, m.pe, its, found_debug.info if found_debug is not None else None, real, taken)
        version_of = m.built.pack_version
        if version_of != compiler:  # a DLL built by another Visual C++ than the program builds with its own
            if dll_own(m, compiler, args) or (toolchains.path(compiler_pack(version_of)) / version_of).is_dir():
                file_compilers.update({f"src/auto/{u}.cpp": version_of for u in made})
            else:
                log(f"{m.rel} was built with {m.built.compiler}: its files build with {shown} until "
                    f"{toolchains.get(compiler_pack(version_of)).name} is installed (Setup), then with try_compiler")
        # (as the project was started: only one in harness mode, by the user's answer or the program's own /GL files,
        # can match a /GL DLL's functions)
        for why in m.built.cannot_match(bool(info.get("ltcg"))):
            log(f"what can't match in {m.rel}: {why}")
        log(f"{m.rel}: {len(its)} functions, {named} named by its "
            + ("debug information and " if found_debug is not None else "") + "exports")

    shutil.copytree(TEMPLATE, root)
    (root / "orig").mkdir()
    for source, dest in ((game, root / "orig" / program_file), *((m.path, root / "orig" / m.rel) for m in modules)):
        dest.parent.mkdir(parents=True, exist_ok=True)
        try:
            dest.hardlink_to(source)
        except OSError:
            shutil.copyfile(source, dest)
    (root / "include").mkdir()
    types = TYPES_H_X64 if pe.x64 else TYPES_H
    (root / "include" / "common.h").write_text(types, encoding="utf-8")
    cfg = root / "tools" / "configure.py"
    cfg.write_text(configure_settings(cfg.read_text(encoding="utf-8"), compiler, pe, log=log, modules=modules,
                                      ehsc=pack != "msvc" or info.get("modern_eh"), cl_flags=cl_flags),
                   encoding="utf-8")
    conf = root / "config" / version
    conf.mkdir(parents=True)
    thunks = thunk_calls(pes, [f for fns in groups.values() for f in fns])  # (an incrementally linked program's)
    (conf / "functions.json").write_text(json.dumps({
        "exe": f"orig/{program_file}", "sha1": info["sha1"], "image_base": pe.image_base,
        **({"module": module} if module else {}),  # (a DLL's project: its source files' folder)
        **({"machine": "x64"} if pe.x64 else {}),  # (tools/delink.py, names.py and rebuild.py read x64's objects)
        **({"modules": [{"name": m.name, "exe": f"orig/{m.rel}", "sha1": hashlib.sha1(m.path.read_bytes()).hexdigest(),
                         "image_base": m.pe.image_base, "preferred_base": m.preferred} for m in modules]}
           if modules else {}),
        "units": {u: [_entry(pes[unit_module(u)], f) for f in fns] for u, fns in groups.items()},
        **({"names": dict(sorted(real.items()))} if real else {}),
        **({"thunks": thunks} if thunks else {}),
    }, indent=1), encoding="utf-8")
    if debugs:
        # shortcut: one program's types for include/debug_types.h (the first with any), every program's prototypes;
        # two PDBs' headers would define the same types twice. Merge them when a game ships PDBs for its DLLs too.
        for more in debugs[1:]:
            debugs[0].functions.update(more.functions)
            debugs[0].header = debugs[0].header or more.header
        write_debug(root, version, debugs[0])
    # (the DLLs built by another Visual C++; the rest: its own)
    _write_compilers(compilers_file(root, version), file_compilers)
    _write_compilers(flags_file(root, version), {})  # (set_frame_flags below: once the thunks are functions)
    if stubs := mark_exception_stubs(root, version):
        log(f"{stubs} of them are exception-handling code Visual C++ makes from the function they belong to: set aside")
    if thunks := name_import_thunks(root, version):
        log(f"{thunks} of them are import thunks the linker adds for calls to DLLs' functions: named after the "
            "function each calls, and set aside")
    if (library := name_library_functions(root, version, rows_found))[1]:
        log(library_said(*library))
    if frames := set_frame_flags(root, version):
        log(f"{frames} of {len(groups)} source files keep an ebp frame in most of their functions: they build "
            f"with {FRAME_FLAG} (Visual C++ keeps the frame pointer)")
    sources = {addr: source for known in debugs for addr, source in known.units.items()}
    for u, fns in groups.items():
        src = root / "src" / "auto" / f"{u}.cpp"  # C++, as PC games of the time were written (C compiles too)
        src.parent.mkdir(parents=True, exist_ok=True)
        named = next((sources[f.addr] for f in fns if f.addr in sources), "") \
            if not u.rsplit("/", 1)[-1].startswith("text_") else ""
        where = (f"the game's {named}, as its debug information says" if named else
                 f"0x{fns[0].addr:08X} to 0x{fns[-1].addr + fns[-1].size:08X}, "
                 f"{'listed in its .pdata or found between its entries' if pe.x64 else 'found by Ghidra'}")
        src.write_text(f"/* {len(fns)} function{'s' if len(fns) != 1 else ''} from {where}. */\n"
                       "#include \"common.h\"\n", encoding="utf-8")
    if plan.get("prepare") is not None:
        plan["prepare"](root, groups)
    log(f"{len(groups)} source files for agents to write into"
        + (f" (each DLL's in src/auto/<its name>/: {', '.join(m.name for m in modules)})" if modules else
           f" (in src/auto/{module}/)" if module else ""))

    _run([sys.executable, "tools/configure.py", version, *args], root, "the first build", log, platform)
    if (root / "include" / DEBUG_TYPES).exists() and \
            not _header_compiles(root, version, next(iter(groups)), log, platform):
        log(f"the game's types don't compile with {shown} as written: they're in include/{DEBUG_TYPES} "
            "for agents to fix, and common.h doesn't include it yet")
        (root / "include" / "common.h").write_text(types, encoding="utf-8")
    _run(["ninja", "prepare"], root, "the first build", log, platform)
    if not (root / "objdiff.json").exists():
        raise ForkError("the first build finished without writing objdiff.json")
    rebuild = check_code(root, version, log=log)

    (root / ".decomp.wtf.json").write_text(json.dumps({
        "created": "from scratch", "platform": platform, "version": version, "compiler": f"MSVC/{compiler}",
        "analysis": WindowsPC.ANALYSIS,  # (all of it: nothing to repair, stubs set aside, pieces joined, thunks named...)
        "tools": tools_version(),
        "game": {"what": what or f"your copy of the game's program ({ext})", "path": f"orig/{program_file}",
                 "sha1": info["sha1"]},
        "setup": [["python", "tools/configure.py", version, *args], ["ninja", "prepare"]],
        "rebuild": rebuild, **plan.get("manifest", {}),
    }, indent=2), encoding="utf-8")
    (root / ".gitignore").write_text("# made from your copy of the game, or by the build\norig/\nbuild/\nbuild.ninja\n"
                                     ".ninja_*\nobjdiff.json\n__pycache__/\n.decomp-wtf/\n", encoding="utf-8")
    (root / "README.md").write_text(f"""# {info['title']} decompilation

Started from scratch with [decompdecomp](https://github.com/decompteam/decompdecomp): the game's functions, {FOUND_BY_X64 if pe.x64 else 'found by Ghidra'}, are cut out of your
copy of its program and compared with what `src/` compiles to, function by function, with objdiff.

1. {game_step or f"Put your own copy of the game's program here as `orig/{program_file}`"} (never commit it).
2. `python tools/configure.py {version} --msvc <Visual C++ folder> [--wibo <wibo>]` (or the arguments recorded in
   `.decomp.wtf.json`'s `setup`, when the project builds with your own Visual C++), then `ninja`. A file built with
   Visual C++ 2017 on Linux or macOS runs it through wine: set `DECOMPNET_WINE` (or have wine on the PATH) and
   `DECOMPNET_WINE_PREFIX` (a wine prefix of its own) first.
3. Decompiled code goes in `src/`; `objdiff.json` shows each function's progress in [objdiff](https://github.com/encounter/objdiff).
4. `ninja rebuild` puts the whole program back together in `build/{version}/{program_file}`, each function from its C
   where that compiles to the game's code (else from your copy's), and says whether it's your copy, byte for byte.

Compiler: {shown}. Change `MSVC_VERSION` and `CL_FLAGS` in tools/configure.py if the game was built with
another version or other flags; `config/{version}/file_compilers.json` names the files built with another version.
`config/{version}/functions.json` holds what the analysis found: every function's address, size, symbol
and relocations, by source file.
""" + (f"""
The game's own DLLs are programs of this project too, each with its source files in `src/auto/<its name>/`:
{chr(10).join(f"- `orig/{m.rel}` ({m.name}, at 0x{m.pe.image_base:08X})" for m in modules)}

Put your copies of them there too. A DLL at another address than its own (the program or a DLL before it has that
one) is moved by its base relocations at build time, as Windows moves it.
""" if modules else f"""
This project is of one DLL alone, not of the game's other programs: its source files are in `src/auto/{module}/`.
""" if module else ""), encoding="utf-8")
    if shutil.which("git"):
        for cmd in (["git", "init", "-q", "-b", "main"], ["git", "add", "-A"],
                    ["git", "-c", "user.name=decompdecomp", "-c", "user.email=noreply@decompdecomp.invalid", "commit", "-q", "-m",
                     f"Start the {info['title']} decompilation (decompdecomp, Ghidra)"]):
            subprocess.run(cmd, cwd=root, capture_output=True, creationflags=NO_WINDOW)
    return {"platform": platform, "id": version, "title": info["title"], "compiler": f"MSVC/{compiler}",
            "sources": len(groups), "sha1": info["sha1"]}
