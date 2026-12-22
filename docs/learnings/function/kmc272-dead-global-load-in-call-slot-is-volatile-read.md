---
title: A global loaded into a dead register in a call's delay slot is a volatile read (KMC GCC 2.7.2)
kind: function
compiler: KMC GCC 2.7.2 -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 16-instruction N64 segment-timer reset, KMC GCC 2.7.2 `-G0 -mips3 -mgp32 -mfp32 -O2`. If a record's halfword is not
negative, it sets it to -1 and stores a float timer global into the record, then calls a helper with its own two
arguments. The target ends `lui $at, %hi(gTime); jal helper; lwc1 $fv0, %lo(gTime)($at)`: the global is loaded again
into `$f0` in the call's delay slot, and nothing reads it (the call clobbers `$f0`). The `if`'s branch slot is also a
`nop`, with `lui; lwc1; li -1` in the fall-through, where a plain global lets reorg move the `li` into the slot.

The source change, and the measured result before and after (scores, the judge used):

The saved best (m2c draft plus a `do { } while (0)` fence around the test) scored 330 (`fast_judge.py`, the app's
judge). Two edits, together:
- `extern f32 gTime;` becomes `extern volatile f32 gTime;` (the branch slot stays a `nop`: reorg's
  `fill_slots_from_thread` may not skip a volatile load; library rule `branch_slot_load_extern_volatile`);
- a bare `gTime;` statement before the call (the dead reload in the call's slot: GCC drops a dead read of a plain
  global, never of a volatile one).

| source | score |
| :-- | --: |
| saved best | 330 |
| volatile extern only | 300 |
| bare read only | 330 |
| both | 0 |

Written plainly (no fence, typed record, the callers' third `flag` parameter) the same two edits scored 4: the frame
was 8 bytes short (0x18 against 0x20). The app's `unused_frame_padding` repair then added `char pad[8]` and recorded 0.
The fenced saved best gets the 0x20 frame by itself (its `do { } while (0)`), so it scored 0 with no pad.

decomp-repair rule `call_slot_dead_global_read` (#4135) offers both edits as one child when the target's listing has
the global's load in (or just before) a `jal`'s slot into a non-argument register and the body reads the global
earlier.

Failed experiments that would otherwise be repeated:

- `*(volatile f32 *)&gTime;` instead of a volatile extern: 419. The cast builds the address in a register
  (`lui $v0; addiu $v0; lwc1 $f0, 0($v0)`), as `branch_slot_load_extern_volatile` also records (255 there).

What is controlled evidence and what is one function:

One function. The compiler facts (a volatile load is never deleted; reorg doesn't fill a slot past a volatile load) are
GCC 2.7.2 behaviour that the library's `branch_slot_load_extern_volatile` already relies on. The register class the
rule keys on (a caller-saved non-argument register loaded in a call's slot is dead) follows from the o32 calling
convention.
