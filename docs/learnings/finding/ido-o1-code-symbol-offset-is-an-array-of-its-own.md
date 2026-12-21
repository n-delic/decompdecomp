---
title: "IDO -O1: a symbol plus a constant in lui/addiu with another offset in the load is an array of its own"
kind: finding
compiler: ido-7.1 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-21
---

**Symptom.** An 18-instruction overlay function of an N64 game (`ido-7.1 -g3 -O1 -mips1` with the project's other flags) clears a
bit of a byte through a pointer: `lui $t6, %hi(func_X+0x70); addiu $t6, $t6, %lo(func_X+0x70); lw $t7, 0xc($t6)`. The game's
overlays share addresses, so the datum is named after a function another overlay has there. m2c writes
`M2C_FIELD((&func_X + 0x70), u8 **, 0xC)`.

**Fix.** The datum is an array that starts at that address: `extern u8 *D_<func_X + 0x70>[];` read as `D_...[3]`.

| the pointer read | score (isolated judge) |
| --- | --- |
| m2c's draft (`&func_X` is a word symbol, so 0x70 is scaled by 4) | 554 |
| the best of the repair library's chain from the draft | 450 |
| `extern s8 func_X[]; *(u8 **)(func_X + 0x70 + 0xC)`: one folded offset, `lw 0x7c($t6)` | 450 |
| `extern Rec D_...; D_....c` (a scalar record): `lui; lw %lo(sym+0xc)`, no `addiu` | 415 |
| `extern u8 *D_...[]; D_...[3]` | 0 |

The app's judge records the last one as matched. With an array base IDO -O1 puts the whole constant into the load's offset, and with a
scalar or record base into `%lo`, so a constant split between the two shows where the symbol starts. One function; the
rule is read from these five compiles, not from the compiler's source.

**Data names with a segment suffix.** In the same game the assembly names data `D_<address>_code_<segment>`, and the judge
refuses that name ("not a known symbol", 150 a row). The bare `D_<address>` links: two 10-instruction functions went
300 -> 0 with no other edit. 126 open functions had such a name in their draft when this was written.

**Copies that needed only the profile and a fold.** Under the same flags, m2c's `t = E; s = t; f(t + K)` as `s = E; f(s + K)` was
101 -> 0 (the library's `copied_result_fold`), and its nested `if (*s >= A) { if (*s >= B) { ... } f(s); }` as a guard,
`if (*s < A) return;`, was exact where the nested form scored 515: the label after the `return` makes the value be loaded
again (`ido_guard_return_split`, `pointer_byte_step` and `frame_copy_local_fold` reach it from the draft, 765 -> 0).
