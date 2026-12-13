---
title: n64 actor update reused record pointer
kind: function
compiler: SN64 GCC 2.7.2 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

A 1206-instruction N64 actor/camera update in an overlay slot (SN64 GCC 2.7.2, `-G0 -mips3 -O2 -mgas -meb
-mhard-float`, the project's default profile, unchanged). It drives the player record and two other records of a
global `Actor` array by constant index, about twenty state words of the overlay (counters, a pointer, five 5-word
records), and a camera block at a fixed address. One prologue (frame 0x28, `s0`/`s1`/`ra`) and one `jr ra`: the
boundary is right. The saved draft (35623) read the overlay's state as `M2C_FIELD(&func_X_raw_slot_N, T *, off)`,
because the app names the slot's data after a function of another slot at the same VRAM.

The source change, and the measured result before and after (scores, the judge used):

All scores from the app's judge (fast_judge, confirmed by `submit` at each step): 35623 saved, clean typed rewrite
40445, then:
- every overlay state word and record as its own `D_<addr>` extern (`s32`, a 5-word `Rec`, an `Actor *`) instead of
  offsets from the slot's code symbol: 23520. GCC 2.7.2's cse relates constant addresses of one symbol to one base
  register; separate symbols give the target's separate `lui`s. (Hand-splitting the draft's offsets alone:
  35623 -> 25503.)
- one state word as its own extern, a pointer local for a camera word passed by address, and the camera stores in
  the target's order: 21905.
- one pointer local `a` reused for the three record runs (`a = &A[0];` before the first flags test, `a = &A[1];`
  inside the countdown block, `a = &A[5];` before its own block, `&a[1]` for element 6 there): 21905 -> 2640. With a
  separate pointer per run the matched source scores 1755: the reused variable's unknown value at each join is what
  keeps the loads register-relative and after the struct stores.
- the camera block as a struct (`V v[3]; R rot; ...`), so `true_dependence`'s MEM_IN_STRUCT_P rule lets its loads
  pass the scalar global stores as the target does: 1820.
- `d1 = D_8000260C * 5 + 0x3000;` as its own temp (fold reassociated `y - (t*5 + C)` otherwise): 1500; a result
  local for one call: 905; the global pointer read directly in its block: 400.
- three countdowns written `if (x == 0) { ... } else { x = x - 1; }` (reorg makes the target's `bnel`, the other
  polarity gives `bnez`): 0, "byte-identical to the target (1206 instructions)".

Failed experiments that would otherwise be repeated:

- Merging the three pointers into one where lifetimes overlap (uses of `A[0]` after the `A[1]` assignment) is not
  faithful and was discarded.
- The library's `offset_symbol_split`, `global_offset_symbol` and `code_symbol_byte_offset` gave no child on the
  draft (they read only `D_` bases, not a code symbol used as data).
- `symbol_address_local` on the direct-global draft rewrote `&& D_800025FC` as `&__base_D_800025FC` (it reads the
  second `&` of `&&` as an address-of): an unfaithful child, still open.

What is controlled evidence and what is one function:

One function. The state-word split is now the decomp-repair family `code_symbol_offset_split` (35623 -> 25503 on
the saved draft, the same as by hand). The pointer runs are now the decomp-repair family `record_run_pointer` (each child inserts
`p = &ARR[K];` before a statement and rewrites the element in what that assignment dominates, reusing an existing
pointer): applied greedily three times to the 21905 draft it reached 2765 with no hand edit, the remaining
difference being the temps and polarities above.
