"""What a MIPS target's own instructions say about the compiler profile it was built with (app/profile_probe.py).

Words only: no diff, no compile. The rules that read them are the profile probe's and the console's.
"""
from __future__ import annotations

import struct

JR_RA = 0x03E00008
NOP = 0
MOVE_FP_SP = (0x03A0F021, 0x03A0F025, 0x03A0F02D)  # `$fp = $sp` written as addu, or, daddu


def words_of(code: bytes, big_endian: bool = True) -> list[int]:
    count = len(code) // 4
    if not count:
        return []
    return list(struct.unpack(('>' if big_endian else '<') + f'{count}I', code[:count * 4]))


def float_pool_through_at(words) -> bool:
    """A float read through the assembler's own temporary: `lui $at, %hi(X)` and then `lwc1 $fN, %lo(X)($at)`. SN GCC
    splits a global in the compiler above its `-G` threshold and leaves a smaller one to the assembler, which uses `$at`:
    the target's float pool words (small data) are the second kind."""
    for before, word in zip(words, words[1:]):
        if before >> 26 == 0x0F and (before >> 16) & 31 == 1 and word >> 26 == 0x31 and (word >> 21) & 31 == 1:
            return True
    return False


GPR_LOADS = (0x20, 0x21, 0x23, 0x24, 0x25, 0x27, 0x37)  # lb lh lw lbu lhu lwu ld


def word_load_through_at(words) -> bool:
    """An integer load from a symbol plus a register written by the assembler with `$at`, though the loaded register was
    free for it: `lui $at, %hi(X); addu $at, $at, $rB; lbu $rT, %lo(X)($at)` with `$rT` neither `$at` nor `$rB`. GNU as
    (KMC GCC 2.7.2's and gcc-2.8.1-pm's) builds that address in the destination (`lui $rT; addu $rT, $rT, $rB`) and
    uses `$at` only when the destination is the base; SN's assembler (asn64: the SN packs and gcc-2.8.1-pm-sn-as)
    always uses `$at`. A 45-instruction function of a KMC game scored 15 on its KMC profile with only those three rows,
    and its saved C was exact under sn-n64-272-0001-as0004; that game has this form in some 370 functions and the GNU
    form in 3."""
    for index in range(len(words) - 2):
        lui, add, load = words[index:index + 3]
        if lui >> 26 != 0x0F or (lui >> 16) & 31 != 1 or add >> 26 != 0 or add & 63 not in (0x21, 0x2D):
            continue
        rs, rt = (add >> 21) & 31, (add >> 16) & 31
        if (add >> 11) & 31 != 1 or 1 not in (rs, rt):
            continue
        base = rt if rs == 1 else rs
        target = (load >> 16) & 31
        if load >> 26 in GPR_LOADS and (load >> 21) & 31 == 1 and target not in (0, 1, base):
            return True
    return False


def moves_with_daddu(words) -> bool:
    """The register copies (`move`) written as 64-bit `daddu rd, rs, $zero`, never as `addu`/`or`: the assembler that
    built it expands `move` to daddu. KMC GCC 2.7.2's GNU as 2.6 expands it to addu under `-mgp32`, so no flag of that
    pack writes it: on two KMC games 9,047 open functions had this form and none had ever matched (68,153 matched
    functions of KMC games all write addu). gcc-2.8.1-pm (GCC 2.8.1 and its GNU as) with the function's own flags wrote
    it: 585 of 2,615 open functions of one of them were exact with their saved C and no source edit."""
    daddu = other = False
    for word in words:
        if word >> 26 != 0 or (word >> 16) & 31 != 0 or not (word >> 11) & 31:
            continue  # only SPECIAL `rd = rs op $zero` with a real destination
        funct = word & 63
        if funct == 0x2D:
            daddu = True
        elif funct in (0x21, 0x25):
            other = True
    return daddu and not other


def uses_ldc1(words) -> bool:
    return any(word >> 26 == 0x35 for word in words)


def ends_jr_ra_nop(words) -> bool:
    """The code ends `jr $ra; nop` with something before it a scheduler could have put in the slot: SN GCC 2.8.1 fills
    that slot whenever it can, SN 2.7.2's builds do not."""
    if len(words) < 4 or list(words[-2:]) != [JR_RA, NOP]:
        return False
    before = words[-3]
    op, funct = before >> 26, before & 63
    transfer = op in (1, 2, 3, 4, 5, 6, 7, 0x14, 0x15, 0x16, 0x17) or (op == 0 and funct in (8, 9, 0xC, 0xD))
    return before != NOP and not transfer


def frame_release_before_nop(words) -> bool:
    """The code ends `addiu $sp, $sp, N; jr $ra; nop`: the frame is released and the return's slot left empty, though
    nothing stopped the release from going there. KMC GCC 2.7.2 at -O2 puts it in the slot: of 89,638 functions matched
    with it in N64 games, 554 end this way."""
    return len(words) >= 4 and list(words[-2:]) == [JR_RA, NOP] and words[-3] >> 16 == 0x27BD \
        and 0 < words[-3] & 0xFFFF < 0x8000


def keeps_frame_pointer(words) -> bool:
    """The prologue copies `$sp` into `$fp`: GCC's unoptimised (`-O0`) code does it in every function, optimised code
    omits the frame pointer unless it needs one (`alloca`)."""
    return any(word in MOVE_FP_SP for word in words[:16])


def saves_before_parameter_moves(words) -> bool:
    """The prologue stores every saved register first and only then copies the parameters into them (`sw $s1; sw $s0;
    move $s3, $a3`), as code GCC never ran its second scheduler over does (-O1, -O0 or -fno-schedule-insns2). The
    scheduler pairs each store with its copy (`sw $s3; move $s3, $a3; sw $s2; ...`). Needs three stores and two copies
    in the first basic block: fewer say nothing. Of one KMC game's matched functions with that many, all 87 built -O2
    interleaved them and all 13 built -O1 did not."""
    saves, moves = [], []
    for index, word in enumerate(words):
        op, rs, rt, rd, func = word >> 26, (word >> 21) & 31, (word >> 16) & 31, (word >> 11) & 31, word & 63
        if op == 0x2B and rs == 29 and (16 <= rt <= 23 or rt in (30, 31)):  # sw $s*/$fp/$ra, n($sp)
            saves.append(index)
        elif op == 0 and func in (0x21, 0x25) and rt == 0 and 4 <= rs <= 7 and (16 <= rd <= 23 or rd == 30):
            moves.append(index)
        elif op in (1, 2, 3, 4, 5, 6, 7, 0x14, 0x15, 0x16, 0x17) or (op == 0 and func in (8, 9)):
            break
    return len(saves) >= 3 and len(moves) >= 2 and min(moves) > max(saves)


def reads_through_held_address(words) -> bool:
    """A symbol's address built into a register (`lui r; addiu r, r`) and two or more other offsets read or written
    through it before the next jump: GCC folds `sym + 4` into the instruction itself for a pointer that holds a
    constant address, and keeps `4(r)` under `-fforce-addr`."""
    for index, word in enumerate(words):
        if word >> 26 != 0x0F:  # lui
            continue
        register = (word >> 16) & 31
        built = next((at for at in range(index + 1, min(index + 3, len(words)))
                      if words[at] >> 26 == 9 and (words[at] >> 21) & 31 == register == (words[at] >> 16) & 31), None)
        if register in (1, 29) or built is None:
            continue
        offsets = set()
        for after in words[built + 1:]:
            op, base, rt = after >> 26, (after >> 21) & 31, (after >> 16) & 31
            if op in (1, 2, 3, 4, 5, 6, 7, 0x14, 0x15, 0x16, 0x17) or (op == 0 and after & 63 in (8, 9)):
                break
            load, store = op in (0x20, 0x21, 0x23, 0x24, 0x25), op in (0x28, 0x29, 0x2B)
            if base == register and (load or store or op in (0x31, 0x35, 0x39, 0x3D)) and after & 0xFFFF:
                offsets.add(after & 0xFFFF)
            written = (after >> 11) & 31 if op == 0 and after else rt if load or 8 <= op <= 15 else None
            if written == register:
                break
        if len(offsets) >= 2:
            return True
    return False


DIVISIONS = (0x1A, 0x1B, 0x1E, 0x1F)  # SPECIAL functs: div, divu, ddiv, ddivu
TRAPS = (0x0D, 0x34)  # SPECIAL functs: break, teq (the checks an assembler or a later GCC puts after a division)


def divides_without_traps(words) -> bool:
    """A division with no divide-by-zero check after it (`div $0,rs,rt; mflo rd` where an assembler's macro writes
    `bnez rt; nop; break 7` and, when signed, the `break 6` overflow check). GNU as and SN's asn64 both expand C's
    divisions with the checks, so code without them was built with them turned off: an N64 game built with SN GCC 2.8.1
    has 124 bare divisions in its own code while its library's keep both."""
    for index, word in enumerate(words):
        if word >> 26 or word & 63 not in DIVISIONS or (word >> 6) & 0x3FF:  # (rd and shamt are 0 in a division)
            continue
        if not any(after >> 26 == 0 and after & 63 in TRAPS for after in words[index + 1:index + 4]):
            return True
    return False


INTEGER_LOADS = (0x20, 0x21, 0x23, 0x24, 0x25)  # lb lh lw lbu lhu
LWC1 = 0x31


def _general_reads(word) -> set[int]:
    """The general registers an instruction reads (the ones a load before it could have written)."""
    op, rs, rt = word >> 26, (word >> 21) & 31, (word >> 16) & 31
    if op == 0:
        return {rs, rt} if word & 63 > 3 else {rt}  # (sll, srl and sra take their amount from the word)
    if op in (0x02, 0x03, 0x0F):  # j, jal, lui
        return set()
    if op in (0x10, 0x11, 0x12):  # a coprocessor instruction reads one only to move it there
        return {rt} if rs in (4, 5, 6) else set()
    return {rs, rt} if op in (0x04, 0x05, 0x14, 0x15) or 0x28 <= op <= 0x2E else {rs}


def _float_reads(word) -> set[int]:
    """The float registers an instruction reads, both halves of a double."""
    op, form, ft, fs = word >> 26, (word >> 21) & 31, (word >> 16) & 31, (word >> 11) & 31
    if op == 0x39:  # swc1
        return {ft}
    if op != 0x11 or form < 16:
        return {fs} if op == 0x11 and form == 0 else set()  # mfc1
    read = {fs, ft} if word & 63 < 4 or word & 63 >= 0x30 else {fs}  # the arithmetic and the comparisons take two
    return read | {r | 1 for r in read} if form == 17 else read


def _transfers(word) -> bool:
    op = word >> 26
    return op in (1, 2, 3, 4, 5, 6, 7, 0x14, 0x15, 0x16, 0x17) or (op == 0 and word & 63 in (8, 9)) \
        or (op == 0x11 and (word >> 21) & 31 == 8)


def has_doubleword(words) -> bool:
    """Whether any instruction works on 64-bit integer registers, which only MIPS III has."""
    for word in words:
        op, form, funct = word >> 26, (word >> 21) & 31, word & 63
        if op in (0x18, 0x19, 0x1A, 0x1B, 0x27, 0x2C, 0x2D, 0x37, 0x3F) or (op == 0x11 and form in (1, 5)) \
                or (op == 0 and funct in (0x14, 0x16, 0x17, 0x1C, 0x1D, 0x1E, 0x1F, 0x2C, 0x2D, 0x2E, 0x2F,
                                          0x38, 0x3A, 0x3B, 0x3C, 0x3E, 0x3F)):
            return True
    return False


def mips_isa(words) -> str | None:
    """'-mips1' or '-mips2', the instruction set IDO built the code for, or None when nothing in it says.

    A MIPS I processor doesn't wait for a load, so its assembler puts a `nop` between a load and an instruction that uses the
    value when it finds nothing else to put there (after a result's load before the epilogue too). For MIPS II it never does.
    MIPS II code uses the value at once, and has branch-likely, `ldc1`/`sdc1` and `trunc.w`. Of the 17,148 matched
    IDO functions of 19 N64 projects, all 682 with the first tell were built `-mips1` and all 6,300 with the second `-mips2`. A `nop` after `mtc1`/`mfc1` says nothing: both have it. Code with both kinds says nothing."""
    one = two = False
    for index, word in enumerate(words):
        op, form = word >> 26, (word >> 21) & 31
        if op in (0x14, 0x15, 0x16, 0x17, 0x35, 0x3D) or (op == 0x11 and form == 8 and word >> 17 & 1) \
                or (op == 0x11 and form in (16, 17) and word & 63 == 0x0D):
            two = True
        target = (word >> 16) & 31
        if not (op == LWC1 or (op in INTEGER_LOADS and target)) or index + 1 == len(words) \
                or (index and _transfers(words[index - 1])):  # (in a delay slot what runs next is not what stands next)
            continue
        after = words[index + 1]
        if after == NOP:
            one = True
        elif target in (_float_reads if op == LWC1 else _general_reads)(after):
            two = True
    return None if one == two else '-mips1' if one else '-mips2'
