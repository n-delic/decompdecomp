---
title: results menu drawer loop invariant priorities
kind: function
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001), -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 775-instruction results-menu drawer in an N64 racing game (SN64 GCC 2.7.2, `-G0 -mips3 -O1`): a pad-input switch,
a row of HUD text, then a `do { } while (i < hud->count)` over groups with an inner goto loop over their races that
draws one or two sprites per race, then a menu-state switch. The saved best was 995, almost all register rows plus a
four-byte shift of the jump table's case addresses (a code-length difference, not the table).

The source change, and the measured result before and after (scores, the judge used):

Every score is the app's judge (`fast_judge.py`, confirmed with `setup.py try`); the match is recorded at 0.

- prove_chain (all families): 995 -> 715 (`source_variable_reuse`, `goto_shared_tail`, `comma_temporary_inline`).
- The m2c condition chain with comma assignments (`(v = a + s, h == 1) && (v = a + s, blink() == 0)`) flattened
  into one `if (.. && (h == 0 || (h == 1 && !blink()))) { tier = 3; }` with `y = arg + j * 32` after it: the comma
  copies kept `y` live across the call. With the `- 8` of `arg - 8 + 0x98` held in a local (fold-const otherwise
  merges `- 8` and `+ 0x98` into `+ 0x90`; the target keeps `arg - 8` as a hoisted invariant): 715 -> 760 -> 700.
- Locals m2c had merged or split wrongly, judged by the target's registers: the pad-pressed bits apart from the group
  counter (one `#define` had tied them: 700), the final loop's counter merged into the group counter (610), the slot
  tier merged into the held-buttons local (605), the `y` temporary merged with a function-wide `v0` temporary so it is
  a global pseudo (local-alloc otherwise ties it to `$a1`: 385), the second sprite's `x + (arg - 8)` as a separate
  statement into that temporary and the shifts reusing the `+ 0x98` local (380).
- The `0x1000` passed to both arms' `setHudPanelTint` as a local set first in the block guarding the loop: 380 -> 180.
  loop.c hoists a literal call argument after the body's earlier invariants; the target sets `$s7 = 0x1000` first.
  decomp-repair `loop_call_constant_local`.
- The loop guard: `n = hud[0x6D6]` into a `u8` local, then `hud_copy = raceHudBase`, then `if ((s16) n > 0)`: the
  load into `$v0`, the copy `move $v1, $v0` and `blez` (an unsigned compare against 0 folds to `beqz`): 180 -> 65.
- `do { } while (0)` around the two assignments that read the narrowed parameter and its `- 8`: flow.c weights
  references by loop depth, so the fence lifts those pseudos' priority (`floor_log2(refs) * refs / live`) above the
  hoisted `0x1000` they had swapped registers with: 65 -> 40. decomp-repair `loop_ref_weight_fence`.
- The tier split again from the held buttons, with the inner counter's increment fenced the same way (the counter's
  priority was 0.592 against the tier's 0.632): 40 -> 10. Each alone: 65 and 40.
- The `volatile struct { u16 padding[3]; u16 x; .. } saved; saved.x = arg1;` stand-in replaced by an old-style (K&R)
  definition with `u16 arg1`: the promoted parameter is homed on the stack and read back into `$t0` (10 -> 22, the
  frame 8 bytes short), and the guard as `if (i < n)` with `i` just zeroed: cse folds it to the same `blez`, and the
  dead condition register combine leaves behind gets the eight-byte frame slot the target has: 22 -> 0.
  decomp-repair `narrow_param_stack_knr` (offers both together) and `zeroed_counter_guard`.

Failed experiments that would otherwise be repeated:

- A real `while`/`for` for the inner goto loop: loop.c then hoists `i * 20 + 0x38` and the frame spills (1450+).
- The `(s16)` narrowing written inline in the loop: only the `sll` is hoisted; the `sra` stays (1120).
- `arg - 8` inline in the `+ 0x98` statement (fold merges the constants) or in a statement of its own feeding a
  single-use temporary (combine merges them): 616-731.
- The narrowing and `- 8` as statements after the tint arms (not hoisted: after a conditional, a user variable is not
  movable) and as `while` loop locals (frame +8): 1287 and 202.
- Changing the `(s16) saved.x` spelling (casts, a local copy, `volatile u16`): unchanged or worse; the `$t0` needs the
  K&R home.

What is controlled evidence and what is one function:

One function. The allocation explanations are hypotheses from `passes.py`'s allocation table and the lreg/greg/combine
dumps; SN's 2.7.2 source is not published. Each of the four library families reproduces its step from the saved
before-source (380 -> 180, 65 -> 40, 40 -> 10, 10 -> 0).
