---
title: IDO -O3 interprocedural register allocation (IPRA) restricts $t0-$t5 on static leaf callees in full TU
kind: finding
compiler: IDO 5.3 / 7.1 -O3 -mips2 -G 0 -non_shared
evidence: verified
date: 2026-12-11
---

The rule, and which pass or input decides it:

Under IDO 5.3 and IDO 7.1 `-O3` (`uopt` interprocedural register allocation, IPRA), a `static` leaf helper compiled inside its full translation unit alongside its callers can have its temporary register pool constrained to `$t6-$t9` (reusing `$t6/$t7` in a loop after `$t8/$t9` instead of advancing into `$t0/$t1`). When the exact same function is compiled standalone (or as a non-`static` external symbol, even with a caller in the same file), IDO `-O2` and `-O3` do not apply IPRA to it and advance `ugen`'s scratch pool to `$t0/$t1`.

What the function (or case) looked like and the exact compiler and flags:

A 19-instruction N64 MIDI variable-length quantity reader (`readVarLen(ALSeq *seq)` from `libultra` 2.0I `src/audio/seq.c`, immediately preceding `alSeqNextEvent`, `alSeqNewMarker`, `alSeqSecToTicks`, `alSeqTicksToSec`, `__alSeqNextDelta`, and `alSeqNew`). In the target ROM, all 19 instructions match `seq.c`'s `readVarLen`, with the loop body allocating:

```asm
lw    $v1, 0x8($a0)
sll   $t9, $a1, 7
lbu   $v0, 0x0($v1)
addiu $t8, $v1, 0x1
sw    $t8, 0x8($a0)
andi  $t6, $v0, 0x7f
andi  $t7, $v0, 0x80
bnez  $t7, .loop
addu  $a1, $t9, $t6
```

The source change, and the measured result before and after (scores, the judge used):

- **Full-TU compile (controlled verification)**: compiling `ultralib-source/src/audio/seq.c` with either `ido-5.3/cc` or `ido-7.1/cc` using `-c -O3 -mips2 -G 0 -non_shared -D_FINALROM -DNDEBUG` emits `readVarLen` immediately before `alSeqNextEvent` (reverse call-graph order) with `andi $t6, $v0, 0x7f` and `andi $t7, $v0, 0x80` — 100% byte-for-byte identical to the ROM.
- **Full-TU `-O2` compile**: compiling the same `seq.c` with `ido-5.3/cc -O2` or `ido-7.1/cc -O2` emits `andi $t0, $v0, 0x7f` and `andi $t1, $v0, 0x80`.
- **Standalone compile (isolated `fast_judge.py`)**: compiling the identical `readVarLen` body standalone (non-`static`) under `ido-5.3` or `ido-7.1` at `-O2` or `-O3` (`-mips2 -G 0 -non_shared`) scores **20** (4 register rows: `$t0/$t1` vs `$t6/$t7`). Adding a `static` or non-`static` caller in the same file while keeping the target function non-`static` still scores **20** under `ido-7.1 -O3`.

Failed experiments that would otherwise be repeated:

- Compiler/flag probes on standalone `readVarLen`: `ido-5.3`/`ido-7.1` `-O2`/`-O3` (`-mips2`: 20; `-mips1`: 240; `-mips3 -32`: 475; `-g3`: 180; `-O1`: 3245; `-Wo,-loopunroll,0`: 20); `ido-7.1-ncc` `-O2`/`-O3`: 455.
- Clean C rewrites on standalone `readVarLen`: all `(ret, value, c)` type combinations (`s32`/`u32`/`s16`/`u16`/`u8`), `register` keyword, `for (;;)`/`goto`/`while` loops, `if`/`else`, `read8` inlined under `-O3`, preceding dummy function in TU, `prove_chain.py --families all` (102 children): all >= 20.
- Redundant `& 0xFF`/`& 0x7F` mask chains (6 masks on `c` or `c & 0x7F`, as in `ido-redundant-byte-masks-number-temporaries.md`) advance the `andi` pair to `$t6/$t7`, but also kick `c` (`lbu`) out of `$v0` into `$t5` (score **15**, 3 register rows).

Actionable takeaway:

When a small leaf function next to SDK-detected `libultra` functions (especially `src/audio/seq.c` or other `-O3`-built SDK objects) matches every instruction except reusing `$t6/$t7` where standalone IDO `-O2`/`-O3` uses `$t0/$t1`, check whether it is a `static` SDK helper compiled in a full `-O3` translation unit rather than grinding standalone C spellings.

It can be matched, not only recognised: put the helper, `static`, in one source with every library function that calls it,
at `-O3` (`function/ido-static-varlen-reader-unit-with-its-callers.md`). The profile probe does this by itself when the
callers are matched or their library file is known (`app/library_units.py`).

What is controlled evidence and what is one function:

Controlled: compiling `ultralib-source/src/audio/seq.c` with `ido-5.3`/`ido-7.1` at `-O2` vs `-O3`, and comparing against standalone `readVarLen` at `-O2` and `-O3` on both compilers. One function: `readVarLen` from `libultra 2.0I` `src/audio/seq.c`.
