---
title: m2c's 16-byte cursor loop plus tail words is GCC's block move of a record, and a do-while whose first step reorg hoisted starts one lower (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 28-instruction N64 function (the project's own profile, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`, no
change): a frame of `-0x198`, then `move $a3, $sp; la $a2, G; addiu $t0, $a2, 0x190`, a loop of four `lw` and four
`sw` stepping both registers by 0x10 until `$a2 == $t0`, two more word copies, and an empty counting loop:
`addiu $v1, $zero, 0xA; addiu $v1, $v1, 1; L: slti $v0, $v1, 0x11; bnez $v0, L; addiu $v1, $v1, 1`.

m2c reads the first part as two cursors over a guessed `u8 sp[256]` (`do { M2C_FIELD(d, s32 *, 0) = M2C_FIELD(s, s32 *,
0); ...; s += 0x10; d += 0x10; } while (s != (&G + 0x190));` and two tail lines), and the loop as `v = 0xB; do { t = v <
0x11; v += 1; } while (t != 0);`. Both are the compiler's: the first is GCC's `movstrsi` block move of a 0x198-byte
record (0x190 in 16-byte rows plus 8 bytes), the second a `do` loop whose first increment reorg copied into the
branch's delay slot and moved above the label, so m2c's start is one higher than the source's.

```c
typedef struct { s32 w[0x198 / 4]; } Big;
extern s32 G;

void f(void) {
    Big sp;
    s32 i;

    sp = *(Big *)&G;
    i = 10;
    do {
        i++;
    } while (i < 0x11);
}
```

The source change, and the measured result before and after (scores, the judge used):

The app's judge (`fast_judge.py`, the same worker the app uses), scoring version 2:

| source | score |
|---|---|
| m2c draft | 2367 |
| saved best (a search's form: `__repair_rows:` label, `goto` loop, phantom `long long`, `var_v1 = 0xB`) | 467 |
| saved best with the start 0xA only | 317 |
| record assignment with the start 0xB | 150 |
| record assignment and start 0xA (above) | 0, recorded by the app |
| from the draft: decomp-repair `m2c_block_move_struct_copy` | 250 |
| then `m2c_slot_hoisted_increment_do_while` | 0 |

The frame is the record's size: the local has to be the record (m2c's `u8 sp[256]` gives `-0x100`). Both rules are
JSON (decomp-repair #4166); the copy rule computes the size in C (`(0x190 + 4 + 4) / 4` from the loop's end and the
last tail offset) and the loop rule writes `0xB - 1`.

Failed experiments that would otherwise be repeated:

The pinned library (0.6.716, prove_chain over all 271 children) and the current one (0.6.1128, 122 children) had
nothing that moved 467; no struct-copy family reads the 16-byte cursor loop.

What is controlled evidence and what is one function:

One function. The block-move reading is GCC's documented `movstrsi` expansion for a record copy too large to unroll;
the slot-hoisted start is reorg filling a non-annulled `bnez` slot from the loop head.
