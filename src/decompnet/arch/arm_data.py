"""The data a candidate defines itself, judged against a linked ARM ELF's own data (#133, #248).

arm.link() says where the original keeps each datum the candidate's code refers to. Here each one must be that datum:
its bytes, the pointers the original's loader writes into it, and where it ends. The end matters because what a
shorter table leaves out is never compared: `{ 1 }` agrees with the start of `{ 1, 2 }`.

What says where the original's datum ends:
- its symbol's size, when the library has a symbol for it. The candidate's must be exactly that long.
- the datum itself: a string ends at its terminator (in the sections compilers keep for strings), and a
  switch's lookup table is as long as the bounds check before it, which is code and compared.
  (A literal with a zero inside looks like two strings: of an unnamed one, only what the candidate has is compared.)
- else nothing (a static's symbol goes when the library is stripped). Then the candidate's stands only if nothing it
  could have left out is there: only zeros up to the next symbol or the section's end. Otherwise it's refused, and
  the C can name the data by its address (`extern`), which defines nothing and so claims nothing.
"""

from __future__ import annotations

from elftools.elf.relocation import RelocationSection

from .arm import R_ARM_ABS32

WORD = 0xFFFFFFFF
SHF_STRINGS = 0x20  # of zero-terminated strings. (SHF_MERGE alone says less: a static table of 8 bytes gets it too)
SHOWN_BYTES = 24  # how much of two different data a problem quotes
# Lookup tables compilers make from a switch (LLVM's, GCC's): the bounds check that guards them is in the code
SWITCH_TABLES = (".Lswitch.table", "CSWTCH.")


def verify(elf, function: tuple[int, int, int], target, symbols, own: dict, whole: set, commons: dict,
           problem) -> None:
    """Compare every datum in `own` ((section, offset) -> the original's address) and what its pointers lead to.
    `function`: the judged function's own (section, start, end). `whole`: sections the code addresses from their start
    (GCC's section anchors), where the relocation doesn't say which datum is read: all of the section counts.
    `commons`: name -> size of what the code refers to that the candidate defines as `int x;`, without a section."""
    data = _OwnData(elf, function, target, symbols, own, whole, commons, problem)
    data.verify()
    data.verify_commons()


class _OwnData:
    def __init__(self, elf, function, target, symbols, own, whole, commons, problem) -> None:
        self.elf, self.function, self.target, self.symbols, self.problem = elf, function, target, symbols, problem
        self.image, self.own, self.whole, self.commons = target.image, own, whole, commons
        self.sized: dict[int, list[tuple[int, int, str]]] = {}  # section -> its sized symbols: (start, end, name)
        self.marks: dict[int, set[int]] = {}  # section -> where any symbol of it is
        for s in elf.get_section_by_name(".symtab").iter_symbols():
            kind, section = s["st_info"]["type"], s["st_shndx"]
            if not isinstance(section, int) or kind in ("STT_SECTION", "STT_FILE") or s.name.startswith("$"):
                continue
            start = s["st_value"] & ~1 if kind == "STT_FUNC" else s["st_value"]
            self.marks.setdefault(section, set()).add(start)
            if s["st_size"]:
                self.sized.setdefault(section, []).append((start, start + s["st_size"], s.name))
        self.relocs: dict[int, list] = {}
        for rsec in elf.iter_sections():
            if isinstance(rsec, RelocationSection):
                table = elf.get_section(rsec["sh_link"])
                self.relocs.setdefault(rsec["sh_info"], []).extend(
                    (r["r_offset"], r["r_info_type"], table.get_symbol(r["r_info_sym"])) for r in rsec.iter_relocations())
        self.placed: dict[tuple[int, int], int] = {}  # (section, a datum's start) -> the original's address
        self.stretches: dict[tuple[int, int], int] = {}  # data without a sized symbol in a whole section: their end

    # where data are

    def datum(self, section: int, offset: int) -> tuple[int, int] | None:
        """The candidate's datum at `offset`, by its symbols' sizes (overlapping ones are one datum: merged globals
        and the names inside them), or None when no sized symbol covers it."""
        found = next(((lo, hi) for lo, hi, _ in self.sized.get(section, []) if lo <= offset < hi), None)
        while found is not None:
            touching = [(lo, hi) for lo, hi, _ in self.sized[section] if lo < found[1] and found[0] < hi]
            wider = min(lo for lo, _ in touching), max(hi for _, hi in touching)
            if wider == found:
                return found
            found = wider
        return None

    def end(self, section: int, start: int) -> int:
        """Where the datum that starts at `start` ends; without a sized symbol, at the next symbol or place in use."""
        if (found := self.datum(section, start)) is not None:
            return found[1]
        if (section, start) in self.stretches:
            return self.stretches[section, start]
        bounds = self.marks.get(section, set()) | {o for s, o in self.placed if s == section}
        return min((b for b in bounds if b > start), default=self.elf.get_section(section)["sh_size"])

    def place(self, section: int, offset: int, address: int) -> None:
        """Record that the candidate's `offset` is the original's `address`: its whole datum goes with it."""
        found = self.datum(section, offset)
        start = found[0] if found else offset
        address = (address - (offset - start)) & WORD
        if self.placed.setdefault((section, start), address) != address:
            self.problem(f"{self.elf.get_section(section).name}+0x{start:X} is used for two different addresses in "
                         "the original")

    def place_section(self, section: int, address: int) -> None:
        """Place everything in a section: each datum, and the stretches no sized symbol covers."""
        size, at = self.elf.get_section(section)["sh_size"], 0
        while at < size:
            found = self.datum(section, at)
            if found is None:
                until = min((lo for lo, _, _ in self.sized.get(section, []) if lo > at), default=size)
                self.stretches[section, at] = until
            else:
                until = found[1]
            self.place(section, at, address + at)
            at = until

    # what pointers inside data point at

    def pointee(self, s, stored: int) -> tuple[int | None, tuple[int, int, int] | None]:
        """(address in the original, or None when only the datum's place says it; the candidate's own datum it's in, as
        (section, offset, the pointer's distance past it)) for a pointer to symbol `s` plus `stored`."""
        is_section, defined = s["st_info"]["type"] == "STT_SECTION", isinstance(s["st_shndx"], int) and s["st_shndx"]
        base = None if is_section else self.image.pointer(s.name, self.symbols)
        address = None if base is None else (base + stored) & WORD
        if not defined:
            if s["st_shndx"] == "SHN_COMMON":
                self.commons[s.name] = s["st_size"]
            return address, None
        section, offset, past = s["st_shndx"], s["st_value"], stored
        if is_section:
            offset, past = stored, 0
        code, start, end = self.function
        if section == code and start <= offset & ~1 < end:
            return (self.target.vram + (offset & ~1) - start + past) & WORD, None
        if address is not None and s["st_info"]["type"] == "STT_FUNC":
            return address, None  # another function of the game's: its bytes are judged as itself
        return address, (section, offset, past)

    def loaded(self, address: int) -> int | None:
        """The pointer the original holds at `address` once loaded: the loader's, else the file's word."""
        slot = self.image.dynamic.get(address)
        if slot is not None:
            return slot[1]
        word = self.image.read(address, 4)
        return None if word is None else int.from_bytes(word, "little")

    def follow(self) -> None:
        """Place the data that pointers inside placed data lead to, and the data those lead to."""
        todo, seen = list(self.placed), set()
        while todo:
            section, start = key = todo.pop()
            if key in seen or self.elf.get_section(section)["sh_type"] == "SHT_NOBITS":
                continue
            seen.add(key)
            data, end, address = self.elf.get_section(section).data(), self.end(section, start), self.placed[key]
            for at, kind, s in self.relocs.get(section, []):
                if kind != R_ARM_ABS32 or not start <= at <= end - 4:
                    continue
                _, inside = self.pointee(s, int.from_bytes(data[at:at + 4], "little"))
                points_at = self.loaded(address + at - start)
                if inside is not None and points_at is not None:
                    self.place(inside[0], inside[1], (points_at - inside[2]) & WORD)
            todo += [k for k in self.placed if k not in seen]

    def resolve(self, s, stored: int) -> int | None:
        """The original's address the candidate's pointer to `s` plus `stored` is."""
        address, inside = self.pointee(s, stored)
        if address is None and inside is not None:
            section, offset, past = inside
            found = self.datum(section, offset)
            start = found[0] if found else offset
            if (base := self.placed.get((section, start))) is not None:
                address = (base + offset - start + past) & WORD
        return address

    # comparing

    def verify(self) -> None:
        for section in self.whole:
            self.place_section(section, self.own[section, 0])
        for (section, offset), address in list(self.own.items()):
            self.place(section, offset, address)
        self.follow()
        for (section, start), address in sorted(self.placed.items()):
            self.own.setdefault((section, start), address)
            code, first, _ = self.function
            if (section, start) == (code, first) and address & ~1 == self.target.vram:
                continue  # the judged function itself, which link() compares
            length = self.end(section, start) - start
            if length <= 0:
                self.problem(f"your data at {self.elf.get_section(section).name}+0x{start:X} is outside its section")
            elif (compared := self.compare(section, start, address, length)) is not None:
                self.ends_together(section, start, address, compared)

    def verify_commons(self) -> None:
        """`int x;` defines zeros, which the linker places by name: they must be what the original has there."""
        for name, size in self.commons.items():
            address = self.image.value(name, self.symbols)
            if address is None:
                continue  # an unknown name, which link() reports where it's used
            end, original = address + size, self.image.read(address, size)
            if (original is not None and any(original) or self.image.slots_in(address, end)
                    or any(span != (address, end) for span in self.image.data_in(address, end))):
                self.problem(f"you define {name} as {size} bytes of zeros, which isn't what the original has at "
                             f"0x{address:08X}: declare it `extern`")

    def slot_label(self, slot: int) -> str:
        name, value = self.image.dynamic[slot]
        return name or (self.symbols.label(value) if value is not None else "a pointer")

    def agrees(self, slot: int, s, stored: int) -> bool:
        """Whether the candidate's pointer (symbol `s`, the word `stored` before relocation) is the one the original's
        loader writes into `slot`: the same import with the same addend, or the same address (a Thumb function's low
        bit aside, which the function's own symbol decides)."""
        name, value = self.image.dynamic[slot]
        if value is None:
            original = self.image.read(slot, 4)
            return (s["st_shndx"] == "SHN_UNDEF" and s.name == name
                    and original is not None and int.from_bytes(original, "little") == stored)
        dest = self.resolve(s, stored)
        return dest is not None and (dest == value or (dest & ~1 == value & ~1 and value & ~1 in self.image.functions))

    def compare(self, section: int, start: int, address: int, length: int) -> int | None:
        """Compare one datum with the original's; how many bytes were equal, or None after reporting a difference."""
        sec, image, problem = self.elf.get_section(section), self.image, self.problem
        original = image.read(address, length)
        if sec["sh_type"] == "SHT_NOBITS":
            if original is None:
                if not any(lo <= address and address + length <= hi for lo, hi in image.bss):
                    problem(f"your zero-initialized data at 0x{address:08X} cannot be verified in the original")
                    return None
            elif any(original):
                problem(f"your zero-initialized data differs from the original's data at 0x{address:08X}")
                return None
            elif found := image.slots_in(address, address + length):
                # zeros in the file, but the loader writes pointers there: `{ 0 }` is not `{ external }`
                problem(f"your zero-initialized data at 0x{address:08X} has no pointer where the original's "
                        f"loader writes one ({self.slot_label(found[0])} at 0x{found[0]:08X})")
                return None
            return length
        mine = bytearray(sec.data()[start:start + length])
        if sec["sh_flags"] & SHF_STRINGS and self.datum(section, start) is None:
            # without a size, a string's stretch holds the zeros that align the next one: only its terminator is its own
            width = max(sec["sh_entsize"], 1)
            text = len(mine.rstrip(b"\0"))
            length = min(length, (text + width - 1) // width * width + width)
            mine = mine[:length]
            original = image.read(address, length)
        relocated = set()
        for at, kind, s in self.relocs.get(section, []):
            at -= start
            if not -4 < at < length:
                continue
            if kind != R_ARM_ABS32 or not 0 <= at <= length - 4:
                problem(f"relocation type {kind} inside your data cannot be verified yet")
                return None
            relocated.add(address + at)
            stored = int.from_bytes(mine[at:at + 4], "little")
            word = image.read(address + at, 4)
            if address + at in image.dynamic:
                # The original's loader writes this word: compare what it resolves to, then take the file's word
                # (0, an addend or a local address, whatever the linker left for the loader).
                if word is None or not self.agrees(address + at, s, stored):
                    problem(f"your pointer at {sec.name}+0x{start + at:X} is not the original's "
                            f"({self.slot_label(address + at)} at 0x{address + at:08X})")
                    return None
                mine[at:at + 4] = word
                continue
            dest = self.resolve(s, stored)
            if dest is None:
                problem(f"can't place a pointer inside your data at {sec.name}+0x{start + at:X}")
                return None
            if word is not None and int.from_bytes(word, "little") & ~1 == dest & ~1:
                dest = int.from_bytes(word, "little")  # a Thumb function's address has its low bit set
            mine[at:at + 4] = dest.to_bytes(4, "little")
        # Every word the original's loader writes needs the candidate's own pointer there: the file holds 0 under an
        # import's slot, so without this a table of zeros would compare equal to a table of imports.
        missing = [a for a in image.slots_in(address, address + length) if a not in relocated]
        if missing:
            problem(f"your {sec.name} data at +0x{missing[0] - address + start:X} has no pointer where the original's "
                    f"loader writes one ({self.slot_label(missing[0])} at 0x{missing[0]:08X})")
            return None
        if original is None or len(original) != length:
            problem(f"the original data at 0x{address:08X} cannot be read, so this candidate cannot be verified")
            return None
        if original != bytes(mine):
            more = "…" if length > SHOWN_BYTES else ""
            problem(f"your {sec.name} data at +0x{start:X} differs from the original's at 0x{address:08X} "
                    f"({self.symbols.label(address)}): yours {bytes(mine[:SHOWN_BYTES]).hex(' ')}{more}, "
                    f"original {original[:SHOWN_BYTES].hex(' ')}{more}")
            return None
        return length

    def ends_together(self, section: int, start: int, address: int, length: int) -> None:
        """Report a datum whose bytes agree but which isn't all of the original's, or can't be shown to be."""
        end = address + length
        names = [(lo - start, hi - start, name) for lo, hi, name in self.sized.get(section, [])
                 if start <= lo and hi <= start + length]
        mine = {(lo, hi) for lo, hi, _ in names}
        originals = self.image.data_in(address, end)
        for lo, hi in originals:
            if lo < address or hi > end or (mine and (lo - address, hi - address) not in mine):
                self.problem(f"your data at 0x{address:08X} is {length} bytes where the original's "
                             f"{self.symbols.label(lo)} is {hi - lo} bytes at 0x{lo:08X}: define it with the same size")
                return
        if any(hi == end for _, hi in originals):
            return
        strings = self.elf.get_section(section)["sh_flags"] & SHF_STRINGS
        if strings or (names and all(name.startswith(SWITCH_TABLES) for _, _, name in names)):
            return
        if not self.image.blank_after(end):
            self.problem(
                f"the original doesn't say where its data at 0x{address:08X} ends (it has no symbol there, and more "
                f"data follows), so your {length} bytes can't be shown to be all of it. Refer to it instead of defining "
                f"it: `extern __attribute__((visibility(\"hidden\")))` and the name D_{address:08X}, or a string "
                "literal for a string")
