---
title: A slot cleared when any field is set, over a 2-D record table: one || test, an s16 counter and one byte base (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 79-instruction N64 sound routine (KMC GCC 2.7.2, `-G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile, unchanged)
loops four times over one player's row of 8-byte sound slots, clears a slot when any of its fields is set, then
calls a channel-level setter for the first or (in two-player mode) the second player. Its m2c draft, kept as the
saved best at 1812 after 23 attempts, had an `int` counter with a shifted shadow word (`v = 0 << 0x10; ... (v >> 0xD)
...; v = c << 0x10;`), four neighbouring field symbols read through raw byte offsets, the field test as a goto ladder
(`if (a == 0) { x = .. >> 0xD; if (b == 0) { if (d != 0 || c != 0) { goto block_6; } } else goto block_7; } else {
block_6: ..; block_7: clearSoundSlot(..); }`) and the second call reached through a label with a variable argument.

The source change, and the measured result before and after (scores, the judge used):

Written from the target directly, exact at the first judge (`fast_judge.py`, then the app: 1812 -> 0):

```c
typedef struct { s16 a; s16 b; u16 c; u8 d; } SoundSlot;
extern SoundSlot D_80130250[][4];
extern u8 D_800954D0[];

    s16 i;
    for (i = 0; i < 4; i++) {
        if (D_80130250[arg0][i].a != 0 || D_80130250[arg0][i].b != 0 || D_80130250[arg0][i].d != 0 || D_80130250[arg0][i].c != 0) {
            clearSoundSlot(&D_80130250[arg0][i]);
        }
        if (arg0 == D_800954D0[0]) {
            updateChannelLevels(i, 0, 0, 0);
        } else if (playerCount == 2 && arg0 == D_800954D0[0x30]) {
            updateChannelLevels(i, 0, 0, 1);
        }
    }
```

Each part undone alone from the exact source: the counter as `int` 4368; the four fields as raw offsets off their own
symbols 917; the second player's byte as its own extern (`D_80095500`, which is `D_800954D0 + 0x30`) 944, since the
target keeps one `lui; addiu $s3` base for both bytes; two `if`s instead of `else if` 420.

From the draft forward: the ladder folded into one `||` test and the `else if`, counter still `int` with explicit
`((c << 0x10) >> 0xD)` reads, 3905 (the library then stalls at 425); the counter retyped `s16` in the draft as it is,
1991, with its shadow read through, 1667 (the library stalls at 1042 in 1500 judged variants); both together, raw
offsets kept, 747, from which `prove_chain.py --families all` reaches 0 by itself (`frame_copy_local_fold` 577,
`reassociate` 0). The library's own chain from the draft stops at 1407. The ladder fold with the counter retype is
repair request 1797930740-687f.

Failed experiments that would otherwise be repeated:

Reading the shadow through on the draft alone (`(var_v0 >> 0xD)` as `((s16) var_s0 * 8)` or `<< 3`) is worse, 2257.
None of the 577 JSON rules on decomp-repair main (713e6358) changes the draft's score; `m2c_shifted_counter_shadow`
takes only a `>> 0x10` shadow, and `dup_arm_or_merge`, `nested_else_disjunction`, `compound_or_goto_ladder` and
`or_arm_merge` do not fold a ladder whose arms carry shift copies to two labels.

What is controlled evidence and what is one function:

One function. The scores are the app's judge (`fast_judge.py`, and the app's record of the match). The ablations are
controlled single edits from the exact source and from the draft.
