---
title: IDO -O1: an if/else around a case's inner switch stops branch chaining at the endif jump; the break form chains to the outer end
kind: finding
compiler: ido-5.3 -g3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
families: nested_ne_else_arm_three_case_switch, relational_operand_mirror
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

Three large N64 menu handlers in a racing game (2717, 3173 and 3794 instructions), plus a 3148-instruction one in the
same game built with ido-7.1 and the same flags. Each is a big outer `switch` on a menu state. Inside its cases, an
`if (mode == 1)` / `if (mode == -1)` picks between two inner `switch`es on the selected row. Every inner switch has a
ROM jump table. The overlay's `.rodata` is not in the project, so m2c needs the tables first: read the words from the
ROM (rodata ROM offset = vram - section base), add the `.L` labels splat left out of the `.s` (100 in one function),
and append `glabel jtbl_X` + `.word` lists. The app's draft had cut those switches ("the jump table's data is not in
the project").

Rule: IDO -O1 chains an unconditional `b` to its final target. A conditional branch, or a jump-table word, follows
only label aliases, and it stops at an if/else's `b endif`. So:

- `if (c) { switch A } else { switch B } break;`: the inner switches' `beq`s and the table entries of leading empty
  groups point at the inner switch's end `b`.
- `if (c) { switch A; break; } switch B; break;`: the same branches chain straight to the outer switch's end.
- Placing empty groups: a leading `case 4: case 5: break;` gets a table entry to the inner end (one hop). A trailing
  `case 3:;` goes to the final target.

Read the target's branch targets to tell which form each place used. A per-place choice is normal: in one function
the three `mode == 1` places were if/else and the `mode == -1` places were the break form.

The source change, and the measured result before and after (scores, the judge used):

fast_judge.py, exact profile, per-function trials and `suggest` in the app; all four were recorded as matched (0).

- 3794-instruction handler: m2c with ROM tables, typed, leading empty groups: 4540. if/else at the three `mode == 1`
  places together: **0**. Subsets: place 0 alone 3360, 0+1 2080, 0+2 2730, 1 alone 4600, 2 alone 4590. The edits
  pay off only together.
- 3173-instruction handler: m2c with ROM tables 24745. The switch field declared `u16` and read through `(s16)`
  where it indexes (lhu in the switch, lh in the subscripts), plus case groups m2c dropped: 8240. Break form: 6540.
  Float compares written value-first (`x > K`, not m2c's `K < x`; IDO -O1's FP register order follows the operand
  order; `relational_operand_mirror` makes each one): 2940. if/else at the one `mode == 1` place: 1. Leading
  `case 4: case 5: break;` and trailing `case 3:;` in that switch: **0**.
- 2717-instruction setup: m2c's `if (v != 0) { if (v != 1) { if (v != 2) {} else {c} } else {b} } else {a}`
  ladders (IDO's `beqz; beq; beq` for a three-case switch with no default) written as switches: 23037 -> **0**.
  decomp-repair rule `nested_ne_else_arm_three_case_switch` (RetroReversing/decomp-repair#4469) does it in one child.
- 3148-instruction handler (ido-7.1 -O1): m2c had read the second jump table as part of the first. With the two
  tables split, two 13-float record copies and `(f32)(A / 16.0)` kept, the first compile was exact.

Failed experiments that would otherwise be repeated:

- if/else at every place (the `mode == -1` ones too): worse than the mixed form. Go by each place's branch targets.
- A small inner switch (three cases on a u16 row) is a `beqz`/`beq` ladder, not a table. A `switch ((u16)x)` on an
  `s16` field gives `lh` + `andi`, not the target's `lhu`; declare the field `u16`.

What is controlled evidence and what is one function:

Controlled: the subset scores above (same file, one place changed at a time) and the rule's child (23037 -> 0).
The chaining rule fits all three IDO 5.3 functions and the 7.1 one; the IDO source was not read. Moving between the
two forms is queued for a builder (repair queue 1797957568-b8de): JSON rules can't match a balanced switch body.
