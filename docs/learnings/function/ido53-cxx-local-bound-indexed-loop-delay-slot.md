---
title: IDO 5.3 C++ (cfront) local loop bound suppresses 4x unrolling, shifts $a3/$t0-$t2 registers, and fixes loop delay-slot schedule
kind: function
compiler: ido-5.3-cxx -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-21
---

## Symptom

A 25-instruction N64 leaf framebuffer-clear function (`func_80309CC8`, `aero-fighters-assaul`, project default `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) stalled at score **625** across 75 attempts.

Target assembly had four notable signals:
1. **Splat mis-symbolized literal pair across loop label:** `lui $t2, 0x8010` before `.L80309D0C` paired with `addiu $t2, $t2, 2` at the top of `.L80309D0C` into `%hi(D_80100002)` / `%lo(D_80100002)`. Both `m2c` and the saved best therefore emitted an infinite loop comparing `(u32)D_80100002 < 0x80125800U` instead of incrementing the second framebuffer pointer.
2. **IDO 5.3 `u8` parameter masking:** `andi $t7, $a1, 0xFF; andi $t8, $a2, 0xFF; ... sll $t9, $a0, 11` (no `andi` on `$a0`, no `move $t6, $a0`), `sw $a0, 0($sp); sw $a1, 4($sp); sw $a2, 8($sp)` grouped in the middle, and `sll $t6, $t1, 16; ... sra $t1, $t6, 16` in a distinct temp register.
3. **Unrolled loop absent, `sltu` preserved, and `$v0`/`$v1` unused:** `fb1` (`0x800DA800`), `color`, `fb2` (`0x80100000`), and `end` (`0x80125800`) lived in `$t0`, `$t1`, `$t2`, `$a3` — skipping `$v0`/`$v1` entirely — with `sltu $at, $t2, $a3; bnez $at` instead of 4x unrolling or `bne`.
4. **Loop-tail delay slot:** target emitted `sh $t1, ($t0); sltu $at, $t2, $a3; sh $t1, -2($t2); bnez $at, .L80309D0C; addiu $t0, $t0, 2`.

## Cause and Fix

Three changes worked together:

1. **Restore the real 3-parameter signature and two-framebuffer indexed loop with a local bound `n`:**
   ```cpp
   extern "C" void func_80309CC8(u8 r, u8 g, u8 b) {
       s16 color;
       s16 *fb1;
       s16 *fb2;
       s32 i;
       s32 n;

       color = (r << 11) | (g << 6) | (b << 1);
       fb1 = (s16 *)0x800DA800;
       fb2 = (s16 *)0x80100000;
       n = 320 * 240;
       for (i = 0; i < n; i++) {
           fb1[i] = color;
           fb2[i] = color;
       }
   }
   ```
   Holding `320 * 240` in local `s32 n` inside `for (i = 0; i < n; i++)` suppresses IDO `-O2` 4x loop unrolling, preserves `sltu $at, $t2, $a3` (rather than `bne`), still constant-folds `fb2 + 2 * n` to `0x80125800` (`lui $a3, 0x8012; ori $a3, $a3, 0x5800`), and shifts `uopt`'s register assignment from `$v0/$v1/$a3/$t0` to `$a3/$t0/$t1/$t2` (leaving `$v0`/`$v1` unused).
2. **Compile with `ido-5.3-cxx -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul` (`extern "C"`):**
   Plain C `ido-5.3 -O2` on the identical body matches all 25 instructions and all registers, but `as1` schedules `sltu $at, $t2, $a3; sh $t1, ($t0); addiu $t0, $t0, 2; bnez $at; sh $t1, -2($t2)` (score **270**). Compiling the same function with `ido-5.3-cxx` (`cfront`) produces the exact target loop-tail schedule (`sh $t1, ($t0); sltu $at, $t2, $a3; sh $t1, -2($t2); bnez $at; addiu $t0, $t0, 2`, score **0**).

## Source change and measured scores (`fast_judge.py`)

| Variant | Compiler | Score |
| :--- | :--- | ---: |
| Saved best (`extern char D_80100002[]`, 4 params, infinite loop) | `ido-7.1 -O2` | 625 |
| Saved best | `ido-5.3 -O2` | 635 |
| Pointer-walk `do { *fb1++ = color; *fb2++ = color; } while ((u32)fb2 < 0x80125800U)` | `ido-7.1 -O2` / `ido-5.3 -O2` | 2195 / 2185 (4x unrolled) |
| Pointer-walk with local `s16 *end = (s16 *)0x80125800` | `ido-5.3 -O2` / `ido-5.3-cxx -O2` | 620 (25/25 insns, `$v0/$v1/$a3/$t0`) |
| Indexed `for (i = 0; i < 320 * 240; i++)` (constant bound) | `ido-5.3 -O2` / `ido-5.3-cxx -O2` | 1630 (4x unrolled) |
| Indexed `for (i = 0; i < n; i++)` with `s32 n = 320 * 240` | `ido-7.1 -O2` | 435 (in-place `andi $a1/$a2`, same-reg `sll/sra $t1`) |
| Indexed `for (i = 0; i < n; i++)` with `s32 n = 320 * 240` | `ido-5.3 -O2` / `ido-5.2 -O2` | 270 (exact regs, `sh -2($t2)` in delay slot) |
| Indexed `for (i = 0; i < n; i++)` with `s32 n = 320 * 240` (`extern "C"`) | `ido-5.3-cxx -O2` | **0** (byte-identical) |

## Failed experiments that would otherwise be repeated

- `volatile s16 *` on `fb1`/`fb2` under `ido-7.1 -O2`: still 4x-unrolled (score 2195).
- `-Wo,-loopunroll,0` or `while (1) { ... if (fb2 >= ...) break; }` on pointer-walk or constant-bound loops: suppresses 4x unrolling, but `uopt` still replaces `sltu` with `bne` and allocates `$v0/$v1` (score 880–1645).
- `do { fb1[i] = color; fb2[i] = color; i++; } while (i < n);` or `while (i < n)` under `ido-5.3 -O2`: keeps `n` live in `$v0` and emits `add $t9, $v0, $v0; add $a3, $t9, $at` instead of constant-folding `0x80125800` (score 985).
- Swapping store order (`fb2[i] = color; fb1[i] = color;`), chaining (`fb2[i] = fb1[i] = color;`), `u32 i`/`u32 n`, `-mips1`, or `ido-5.2 -O2` in plain C: all stay at score 270 or worse.

## Scope of evidence

- Controlled comparison across `ido-7.1`, `ido-5.3`, `ido-5.2`, and `ido-5.3-cxx` on the identical 16-line function (`func_80309CC8`, 25 instructions), verified byte-identical (score 0) with `fast_judge.py`.
