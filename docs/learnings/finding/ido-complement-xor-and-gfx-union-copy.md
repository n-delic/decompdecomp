---
title: IDO: ~x vs x ^ -1, and a Gfx table copy through the union's 64-bit member
kind: finding
compiler: IDO 7.1 / 5.3 -g3 -O1 -mips1
evidence: controlled
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 display-list state builder (381 instructions; IDO 7.1 -g3 -O1 -mips1 -G 0 -non_shared, IDO 5.3 gives the same
bytes) that emits packets for changed render modes: some copied from tables of `Gfx`, a geometry-mode clear/set pair
masked by the complement of the other word, lights and fog.

1. **Complement.** IDO writes `~x` as `nor $d, $x, $zero`. The target had `addiu $at, $zero, -1` then
   `xor $d, $x, $at`: the source spelled the complement `x ^ -1`. So `nor` in the target means `~x`, an `xor` with a
   freshly built -1 means `x ^ -1`; the two are never interchangeable under IDO.
2. **Table packet copy.** The target copies a table packet as `lw w0; lw w1; sw w0; sw w1` (both loads before either
   store). `*gdl = T[i];`, the whole `Gfx` union assigned, is a block move through the element's address, with other
   temporaries. Assigning the union's 64-bit member, `gdl->force_structure_alignment = T[i].force_structure_alignment;`,
   is the target's lw/lw sw/sw (IDO -O1 -mips1 moves a `long long` as two words, loads first).
3. In the same function: a light's ambient part is 8 bytes and the directional part 16 (`Lights` stride), the state
   global's store goes before the `gdl++` it follows in the target, and the `gSPLight`/`gSPNumLights`/fog macros
   written out in their block-local `_g` form (see ido-o1-display-list-macro-block-temp).

The source change, and the measured result before and after (scores, the judge used):

fast_judge with the function's profile: complement as `~A & B` (two sites) 700, as `(A ^ -1) & B` 0. Six `*gdl = T[..]`
copies 8625, all six through `.force_structure_alignment` 0 (each one alone moves every later temporary, so they only pay
together). decomp-repair rule `ido_complement_as_xor_minus_one` (gated on the `addiu $at, $zero, -1; xor ..., $at` pair)
proposes (1); (2) is on the machine's repair list (needs a type guard: only a union with a 64-bit member may be
rewritten).

Failed experiments that would otherwise be repeated:

- None recorded beyond the before/after above: casts on the copy and the operand's type for `~` were not tried,
  so they are open questions rather than ruled out.

What is controlled evidence and what is one function:

Controlled: (1) and (2) were each changed alone in an otherwise matching source and judged; both directions measured.
One function: the light struct sizes and the store-before-increment order.
