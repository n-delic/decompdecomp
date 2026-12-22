---
title: KMC GCC 2.7.2 nested min clamp stored in both arms with a fresh copy, and a redundant positive guard around a for
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 127-instruction N64 racing game's save-slot menu list (leaf, `void f(void)`, KMC GCC 2.7.2 `-G0 -mips3 -mgp32
-mfp32 -O2`): a volatile pad read, a five-entry scan of a save slot's flag bytes that appends indices to a halfword
list, a `for` that searches the list for the current pad's entry (`break` on the hit, storing the index), then the
list length clamped to a page size, stored, and the first/last visible rows derived from it. Its sibling just after it
in the ROM was already matched and gave the volatile read, the unused `volatile s32 pad[1]` that sizes the 0x28 frame
and the staged counter (`upd = cnt; upd += 1; cnt = upd;` after the array store).

Two target shapes no spelling of the saved best gave:
- the clamp loads the count and the limit, compares, then the then-arm ends in `j L; nop`, followed by the search
  loop's `break` block (`sh` of the index; `j` back), and only then `L: sh $v1, page`. The rows after the store re-read
  the stored global from memory.
- one `blez` before the search loop, where the saved best's `if (cnt > 0) { for (j = 0; j < cnt; j++) .. }` gives two.

The source change, and the measured result before and after (scores, the judge used):

Judge: the app's (`fast_judge.py`, confirmed with `setup.py try`).
- sibling's spelling for the read, pad, scan and counter (2211 -> 2015);
- the clamp written with the store in both arms and a fresh copy of the count (2015 -> 47; see below);
- the tail as `term0 = first + 1; rows = term0 - page;` with `s16 term0` (inline `first + 1 - page` is 260 more;
  `allocation_lever` already offers an equivalent child);
- the frame pad sized to 0x28 (47 -> 45 -> 0 with the copy).

The clamp, from m2c's `v = G; if (L < G) { v = L; if (G < v) v = G; } dst = v;` to

```c
n = G;
r = n;
if (L < n) {
    r = L;
    if (n < r) r = n;
    dst = r;
} else {
    dst = r;
}
```

Why (read in loop.c and cse.c, GCC 2.7.2): `find_and_verify_loops` moves a block that ends in a jump out of the loop
to after the nearest BARRIER at the loop exit's depth, searching backward from the exit label and then forward. With
the `else` the then-arm ends in a jump and a barrier, so the `break` block lands there, the two stores cross-jump in
jump2 back into one `sh` at the join, reorg pulls the else copy (`move $v1, $a0`) into the outer `beqz` slot, and cse
forgets the stored value at the join label, so the next statements re-read it. The fresh copy `n` matters because of
`make_regs_eqv`: a register that outlives the current canonical one becomes the canonical copy, so with `r = G`
directly the load goes into `r` and the then-arm gets a copy (45); with the scan counter `i` reused for the copy the
else store takes `i`'s register and the stores no longer cross-jump (680).

Measured with every other edit in place: stores in the arms alone 1347 -> 45; the copy alone no better; both 0. The
redundant guard: 350 -> 0. A 224-spelling sweep of the clamp (load variable, initialiser, each compare's operand, the
else value, `s16`/`s32`) found only the fresh `s32` copy exact; an `s16` copy is 45.

decomp-repair rules `nested_min_clamp_store_arms` (the combined child) and `positive_guard_counted_for_drop`
(RetroReversing/decomp-repair#4317).

Failed experiments that would otherwise be repeated:

- Ternaries for the clamp (`dst = (L < G) ? ((G < L) ? G : L) : G;` and variants): 1430-1625.
- `if (c) { .. } else { r = i; } dst = r;` (value set in both arms, one store after): 1747-1935.
- Removing `volatile s32 pad[1]`: the frame is 8 bytes short (2). `pad[1]` and `pad[2]` both give 0x28 here.
- `D_list[cnt++] = i;` for the staged counter: 532.

What is controlled evidence and what is one function:

One function. The loop.c barrier search and the cse canonical-register rule are read from the compiler source; the
scores are the app's judge.
