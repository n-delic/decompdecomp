---
title: A saved register zeroed and never read is a constant slot index written through a local (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 187-instruction N64 sensor-impact update, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. It takes an `s16` sensor
number, a vector and a limit, and keeps per sensor a record of 0x18 bytes (largest length, the vector, a time and a
hit byte) in the first of two slots of a 0x30-byte row: every field is addressed `lui $at, %hi(field); addu $at, $at,
row; lwc1 %lo(field)($at)`. The target saves `$s2` and its only other use is `addu $s2, $zero, $zero` in the delay
slot of the first branch: nothing ever reads it, and it costs a saved register, its save and restore and a frame word.

The source change, and the measured result before and after (scores, the judge used):

Each step judged with the app's standalone judge (`fast_judge.py`), the last confirmed by the app (matched):

| step | score |
| :-- | --: |
| saved best: each field an address-named extern through `FLT(sym, OFF)` and `#define OFF ((s32)arg0 * 0x30)` | 4386 |
| one record array, `extern Row gRacerSubEntries[]; ... [arg0].s[0].time` (the `%hi/%lo(field)` loads) | 2342 |
| `if (a != 0 \|\| b != 0 \|\| c != 0) { t = G; return; } if (..) { .. } return;` written `if (a == 0 && b == 0 && c == 0) { if (..) { .. } } else { t = G; } return;` | 872 |
| the five stores in the order max, x, y, z, time (the target's time store comes before z's because the loads are hoisted) | 337 |
| `s32 i = 0;` and `.s[i]` for every `.s[0]` | 0 |

Why the last step works (a hypothesis consistent with the dumps' shape, not traced pass by pass): cse folds the
known zero into every address, so no instruction reads the index, but the local's set is still there when flow runs
(its uses are only folded afterwards in other blocks) and, live across the `sqrtf` call, it is allocated a saved
register. The literal subscript has no such set.

The inversion step: the plain if/else without negating the test (`if (any) { t = G; } else { .. }`) and the `else if`
form both scored 2342, the same as the guard: what matters is that the all-zero arm comes first, so each test
`bc1fl`s to the else arm (its first instruction in the slot) and that arm is cross-jumped into the identical store at
the end of the function.

Failed experiments that would otherwise be repeated:

- An unused `s32 i = 0;` without using it in the subscripts: 337, unchanged (flow deletes it).
- `s16 i = 0;` for the index: 12 (the narrow index is extended at each use).
- `i = 0;` as a statement after the declaration: 0 as well; the initialised declaration was submitted.

What is controlled evidence and what is one function:

One function. The repairs are decomp-repair rules `zeroed_saved_member_subscript_local` (#4505, 337 -> 0) and
`guard_return_disjunction_inverted_else` (#4513, 2342 -> 872); the store order was already in the library
(`member_store_declaration_order`, `store_run_move`). The record step is `record_slot_rows` once the saved best's own
object-like `#define OFF` is written out, which nothing in the library does yet (repair request 1797960616-7bee).
