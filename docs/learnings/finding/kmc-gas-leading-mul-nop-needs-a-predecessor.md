---
title: KMC gas puts a nop before a function's first mul.s when nothing precedes it in the unit
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: controlled
date: 2026-12-22
families: sqrtf_nan_fallback, matched_predecessor_context
---

What the function (or case) looked like and the exact compiler and flags:

A 15-instruction N64 float leaf (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`) returning the length of a 2D vector:
`mul.s; nop; mul.s; add.s; sqrt.s; c.eq.s; addiu $sp; nop; bc1t; sw $ra; jal sqrtf; nop; lw $ra; jr $ra; addiu $sp`.
The saved best was m2c's draft (`void`, `t = sqrtf(e); if (t != t) { sqrtf(e); }`) at 1721.

The source change, and the measured result before and after (scores, the judge used):

- `f32 f(f32 x, f32 z) { return sqrtf(x * x + z * z); }` (decomp-repair `sqrtf_nan_fallback_return` gives the same
  child from the draft): 1721 -> 100. The only row: one extra `nop` before the first `mul.s`.
- The same C with the function's real predecessor (the next function up in the ROM, contiguous, a 3D length of the
  same shape) written in front of it in the unit: 0 (`fast_judge.py`, then the app's `compile_and_diff`: "Linked bytes
  verified identical"; the app notes the extra function body needs matching-only extraction at export).

Why: cc1 writes no nops (its `.s` has `mul.s; mul.s; add.s` back to back). KMC's `as` inserts them: the VR4300
multiply workaround puts a `nop` between two `mul.s`, one after `c.eq.s` before `bc1t`, and one before a `mul.s` whose
previous instruction it does not know. At the start of the object it knows none, so a function compiled alone that
begins with a multiply gets a leading `nop` that the original file, where another function came first, did not have.
No spelling of the function itself removes it.

Failed experiments that would otherwise be repeated:

- None needed on the C: the body was exact once the leading `nop` was accounted for. Don't tune the expression order
  or the return form for this row.

What is controlled evidence and what is one function:

Controlled: the snippet compiled alone has the leading `nop`; with any function before it (`void dummy(void) {}`) it is
gone and the rest is unchanged. One function was matched this way in the app. The app's `predecessor_units` lane
offers predecessor units only for IDO's dead-epilogue padding and only from matched predecessors, so it did not find
this; repair request 1797929600-bd31 asks for the second trigger. Other float leaves that begin with `mul.s`/`mul.d`
under KMC (the predecessor here too) have the same row.

The predecessor itself, the 3D length (20 instructions, `f32 f(f32 x, f32 y, f32 z) { return sqrtf(x * x + y * y + z * z); }`),
was matched next the same way: 1721 -> 100 alone, 0 with its own real predecessor (a matched leaf that starts with
`lwc1`) in front; the app accepted it through `predecessor_context.verified`.

The unit's first function is at the head of the object, so it gets the leading `nop` too when it starts with a
multiply. Measured: in the 2D length's saved unit (3D length + 2D length) the 2D body is exact but the 3D body judges
100 at its own slot, so `predecessor_context.verified` refuses that unit even with both functions matched; the
three-body unit (the `lwc1` leaf, the 3D length, the 2D length) is exact for all three bodies. Write predecessors back
until the first one does not itself begin with a multiply. Export extracts the entry from a multi-body object either
way (`rom/export.py`, `_needs_entry_only`). Repair request 1797929921-e191 asks the lane to walk back that far.
