---
title: IDO -O2 keeps a byte store above later loads when its global's address went through an integer, and orders a block's last constant by source line
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-23
---

A 340-instruction dispatcher that sets a flag byte in one global block and calls a function with bytes of another
global. Order rows only: the target has `sw $zero; addiu $t4, $zero, 1; sb $t4, 0x68($t0); lbu; lbu; lbu`, ours moved the
`lbu`s over the `addiu`/`sb`.

**Alias lines.** For two registers that hold the addresses of different symbols ugen writes `.noalias $3,$8`, and as1
then moves loads over stores freely. Removing only that line from the `cc -S` output, and assembling it with the
pinned `as0` and `as1` and the compile's own as1 flags, gave the target's order. (`cc -c` on the `.s` adds `-noglobal`
and schedules differently: run the two passes by hand and check that the untouched `.s` reproduces the object first.)
An address that went through an integer gets no such line:

- loads `*(s32 *)((u32) G + 0x28)`, stores `*(u8 *)((s32) G + 0x68)`: 450 -> 30;
- only the loads, or only the stores: 450;
- the same integer type for both: 3386 or worse (the address is shared differently and the registers move);
- casting the *loaded* tables instead: 3435 (they lose `.noalias` against `$sp` too, and the loads interleave with the
  argument stores).

**Line ties.** The last row was `v = 1;` at the end of an `if` block: the target has `lui; lui; addiu $t1, $zero, 1; addiu;
addiu`, ours the constant last. The addresses reloaded after the block's call take the line of its last statement, and
as1 breaks the tie by line. With `.loc` edited so that the addresses have a later line than the constant, the target's
order comes out; in C, an empty statement on the next line (`v = 1;` newline `;`): 30 -> 0. Joining or splitting the
existing statements over lines (16 layouts) changed nothing.

Failed: `volatile` on either global, sized, `const`, struct and scalar externs, defined or static globals, both tables as
offsets or members of one global (5650: uopt folds them into one base), a pointer local for the table (copied away), the
C++ front end (17314).

From the hand-written if/else draft the library now gets there alone: 8114 -> 0, with decomp-repair #5081
(`ido_byte_global_integer_address_store_order`, `ido_block_end_constant_empty_statement`) and #5089
(`ido_two_constant_dispatch_goto`, `ido_two_constant_ladder_switch`, `ido_sixth_argument_stage_comma_read`). Scores are the
isolated judge's.

The alias and line causes are controlled (assembler input edited one line at a time); that the original source spelled its
addresses as integers is not known.
