---
title: a racer setup's per-arm call, element pointer local and mirrored float max (KMC GCC 2.7.2 -O2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

What the function looked like: a 317-instruction setup of a racer record in an N64 racing game: table lookups by the car
type byte into a dozen fields, three calls whose float results are stored, two 4x3 float arrays filled from a box record
(eight zeros, then pairs), the larger half-extent squared into a length through `sqrtf`, a loop over four wheel records
(a copy call and a motion call each, the second's float argument `-v[i + 2][0]` for the front pair and `v[i - 2][0]` for
the rear) and a second loop clearing a 4x3 word array. The saved best was m2c's draft at 12758; nobody had rewritten it.

The source change and measurements (app judge, each step from the one before):
- the draft rewritten with records for the racer (offsets from the draft's `M2C_FIELD`s), its 0x5C-byte wheels and the
  model, `u8 T[][21]` and `f32 T[][4]` tables: 12758 -> 6688;
- `&p->wheels[i]` held in a pointer local for the two calls (the target keeps it in `$s1`, and that saved register is why
  the frame is 0x60 with a spill): 4840;
- the eight float zeros as one chained store (`mtc1 $zero` once, `swc1` eight times; decomp-repair `constant_store_chain`):
  4460;
- the second loop with a counter of its own (the target counts it in `$a0`; `loop_counter_block_scope`): 4385;
- `p->f618 = ...` written before `p->f610 = p->f614 * G;`, so the target's reload of 0x614 comes back (cse keeps the
  call's result for the read when nothing is stored in between): 3590;
- `p->f61C = model->a - model->b;` above the zero chain and the box pointer: its loads through another pointer cannot be
  scheduled above stores through `p`, and the target has them first (3590 -> 1600, no family offers it: repair request);
- the 0x460 store before 0x464 (`store_pair_move`): 810;
- the float argument chosen in an `if`/`else` into a local and passed once, written as the call in each arm
  (`if (i < 2) { f(p, w, -m->v[i + 2][0]); } else { f(p, w, m->v[i - 2][0]); }`): jump2 cross-jumps the two calls into one
  `jal`, and each arm moves its value straight into `$a2` (`neg.s; mfc1 $a2` in one, `lw $a2` in the other), where the
  local was allocated to `$f0` with one `mfc1` after the join: 795 -> 60 (`call_into_arms`);
- `len = (box[0] > box[1]) ? box[0] : box[1];` for `len = box[1]; if (len < box[0]) { len = box[0]; }`: the conditional
  expression loads its first-written operand first; the unmirrored `(box[1] < box[0]) ? ..` was 15 better than the `if`,
  the mirrored one 35 better (decomp-repair rule `seeded_clamp_ternary`, #4804);
- the pointer assigned inside the first call's argument, `copyVec3Pair(m->parts[i], w = &p->wheels[i]);`: 40 -> 0
  (`embedded_assign_first_use`; assigning it on the line after that call, the address written out in the call, was 0 too).
From the state before the per-arm call (810) the library alone reaches 35, and with the new rule 0.

Failed experiments: a scripted edit that also put the new local into the record as a member (every offset 4 too high,
14765; check that a scripted edit touched one place); a block-scoped `{ f32 t = D[i]; ..}`
for the `(t - t) * 1000.0f` term (4520), an index local and a float local for it (4360), `if (box[0] > len)` (no change),
a ternary argument `f(p, w, i < 2 ? -a : b)` (no change from the local).

Controlled evidence: one function, every step judged by the app's judge; the reasons given for the scheduler and
cross-jumping steps are read from the instructions, not traced in the compiler's dumps (hypotheses).
