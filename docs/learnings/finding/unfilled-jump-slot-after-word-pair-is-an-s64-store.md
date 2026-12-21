---
title: an unfilled jump slot after two word stores is one s64 store, and break 1, 1 is a breakpoint
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0006) -G0 -mips3 -O2 -mgas
evidence: controlled
date: 2026-12-21
---

What the function looked like: a 49-instruction N64 routine that takes a 64-bit time (`jal`; `move $a2, $v0`;
`move $a3, $v1`), looks an id up in a table of 16-byte records and stores the time in the record. It sat at 310 after 63
attempts. The arm that found the id ends `sw $a2, 8($v1); sw $a3, 0xc($v1); j; nop`, and the table-full arm is a bare
`break 1, 1` (word 0x0001004D) with no division before it.

- **Two `sw` of an even/odd register pair at K and K + 4 (K a multiple of 8), then a `j` whose slot is a `nop`:** one `s64`
  store. GCC's insn for it is two instructions long, so it can't go in the delay slot; with two `s32` members the second
  `sw` fills the slot, and the halves land in other registers. The record's member has to be `s64` (and the local a plain
  `s64`, no union of halves).
- **A `break C, L` with no divide before it** is not a division by zero: GCC deletes `i = 1 / 0;` when `i` is dead, and a
  divide check is `break 7`. Write `__builtin_mips_debug_break_C_L();` (`__builtin_mips_debug_break_1_1();` here), the
  app's fixed intrinsic. `__builtin_trap()` does not link.

Measured in the app's judge, each edit from the saved best:

| edit | build 0004 | build 0006 |
|---|---|---|
| saved best (two `s32` members, `i = 1 / 0;`) | 310 | 535 |
| the breakpoint alone | 300 | 525 |
| the `s64` member alone | 545 | 310 |
| both | 235 | 0 |

Build 0004 leaves register rows only: it gives the loop's limit and counter each other's `$a0` and `$a1`. Try both builds.

Failed experiments: `*(s64 *) &table[i].t0 = time;` with the members left as words (560 under both builds), a store to
address 0 or a `volatile` zero divisor for the trap (1791 to 2045).

What is controlled and what is one function: each edit was undone alone. The delay-slot reason is read from the output
and the insn's length, not traced in the compiler. decomp-repair: `constant_zero_division_break` (a rule) writes the
breakpoint; the `s64` member is on the repair list.
