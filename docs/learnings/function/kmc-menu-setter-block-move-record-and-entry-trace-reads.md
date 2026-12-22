---
title: a menu setter's movstrsi loop is a record assignment, and its discarded halfword reads are a trace the C keeps (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -O2 -G0 -mips3 -mgp32 -mfp32
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 190-instruction N64 menu state setter (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the function's own profile; no
change), saved best 2019 from the permuter (m2c's draft 5274). It copies a 0xA0-byte global record into its frame
(`addiu $t1, $a3, 0xA0`, four `lw` then four `sw`, both cursors `+0x10`, `bne`), dispatches on a parameter with GCC's
compare tree for `case 1` and `case 2..4` (`beq 1; blez; slti 5; beqz; j`), and reads a halfword global three times through
its built address (`lui; addiu r, r, %lo(G); lhu r, 0x0(r)`): at entry and right before one call with the value never
used, and once more as a value that is stored. Its matched neighbours all open with `(void)*(volatile u16 *)&G;`.

The source change, and the measured result before and after (scores, the judge used):

Written from the target in one pass, judged 0 by fast_judge and the app's compile_and_diff: `buf = G;` with
`typedef struct { s32 w[40]; }` for the local and the global, `switch (arg2) { case 1: ..; break; case 2: case 3: case 4:
..; break; }`, `(void)*(volatile u16 *)&G;` as the body's first statement and again before the call,
`X = *(volatile u16 *)&G;` for the stored read, `extern volatile s32` for a mode global the code stores and then reads back,
prototypes in place of m2c's unprototyped declarations (its stray call arguments gone). Ablations from the match, each
edit undone alone: the m2c word-copy loop 1275; the `if` ladder 590; no entry read 360; no read before the call 300; the
stored read plain 290; the mode global not volatile 640 (but with both discarded reads present it is not needed: 0);
`u8` versus `s32` first parameter and the `goto` tail 0.

Library path (decomp-repair #4303, with #4300's `addressed_global_read_volatile_cast`): m2c's draft 5274 -> 3190
(`m2c_block_move_staged_word_struct_copy`: the fourth word staged in a temporary, the destination cursor set before the
`if`, a scalar `M2C_UNK sp10;` retyped as the record) -> 950 (pinned families: split_range_case_switch,
neighbour_store_spelling, nested_guard, statement_tree_switch, call_arity_from_registers twice) -> 660 (the stored read
through a volatile cast) -> 300 -> 0 (`inserted_volatile_read_lhu_named`: the entry read, then the read before the call).

Failed experiments that would otherwise be repeated:

prove_chain from the saved best (whose loop a search had rewritten as a `__repair_rows:` block of `*(s32 *)((s8 *)p + K)`
casts) reaches only 1375 at the 400-variant cap: no block-move repair reads that spelling, so start from m2c's draft.
`inserted_volatile_read_lhu` takes no site here because the body names the global (the stored read).

What is controlled evidence and what is one function:

One function; each score above is a controlled single-edit ablation against the exact source, judged by the app's own
judge worker.
