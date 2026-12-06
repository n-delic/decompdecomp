---
title: A command's tail stores in each arm, clamped copies, an inner count of its own
kind: finding
compiler: SN GCC 2.8.1 -O2 -mips3 -G0 (-mfp64 profile, judged -mfp32)
evidence: controlled
date: 2026-12-03
---

What the function (or case) looked like and the exact compiler and flags:

A 2,900-instruction N64 renderer (SN GCC 2.8.1 `-O2 -mips3 -G0 -mcpu=VR4300`, profile `-mfp64`; the hand steps were
judged under `-mfp32`, which the target's even-only float registers follow). Four hand steps of its match, each now a
library family. The app's judge, scores summed over the whole function.

The source change, and the measured result before and after (scores, the judge used):

- `join_command_into_arms`: m2c wrote the second display-list command of an `if (flag) {..} else {..}` once after the
  join (`M2C_FIELD(q, s32 *, 0) = 0xE3001801; M2C_FIELD(q, s32 *, 4) = v;`, with `v = 0x40;` / `v = 0xC0;` inside the
  arms). Writing the whole command in each arm, `w0` then `w1`, 16893 -> 14783 (`-mfp32`; 18317 -> 16207 on the
  function's own profile). The scheduler sinks the common `w0` store below the join and keeps the arm's choice in a
  register across it; written per arm both commands are stored where the target has them.
- `clamp_copy_locals`: four clamps feeding one fill-rectangle command, `if (v < 0) v = 0;` in place, 15648. The first
  in place and the other three as `v_c = v; if (v_c < 0) v_c = 0;` with the reads after them on the copy: 14783 (the
  matched source). All four as copies: 14363, below the matched source's 14783.
- `loop_bound_inner_own`: an inner loop's count was written into the local that is also the outer loop's bound
  (`n = rec->count;` inside `loop: if (i < n)`). A local of its own for the write and the reads after it, declared
  right after the bound's (the frame lays locals out in declaration order; declared first of the function the result
  was 15002 / 16270 instead of 14783 / 16207): 16241 -> 16207 on the own profile, a wash (14781 -> 14783) under
  `-mfp32`. It is also the source the game had: the outer loop otherwise ends after the first record's count.
- `or_arm_merge` (existing): fifteen `else if (TYPE == K) { rotation[0] -= 90.0f; }` arms as one `||` test: 15621 ->
  14783. A greedy chain does not take it from the earlier source (26084 -> 26617 alone): its gain shows only once the
  other steps are in, so it needs `--combine` or a start from the other steps.

Failed experiments that would otherwise be repeated:

The new local of `loop_bound_inner_own` declared at the head of the function: 15002 (own profile 16270) against 14783
(16207) with it declared after the bound. The `||` chain alone on the earlier source: 26617 against 26084.

What is controlled evidence and what is one function:

Controlled: each step undone alone in the final matched source and recovered by its family (`prove_chain --fp-flip
--families <name>` from the reverted source). One function: whether the first clamp or the last stays in place, and
how much `all copies` gains, depend on the allocator's order here.
