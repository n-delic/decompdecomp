---
title: An instruction-order row left under one compiler was a missing forwarded argument and two fences under another (centred text, 60 -> 0)
kind: function
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function looked like: a 49-instruction N64 text drawer that asks a callee for the string's width, starts the
pen at half of what is left of the screen and draws one glyph per character. Its per-function profile was KMC GCC
2.7.2 (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`), under which the saved best stood at 60 for 47 attempts. One row was left,
an `sra $a1` the target has before the character load and ours had after it, and no spelling of the casts moved it.

The source change is two edits and a profile. Each alone is no better than 55 (isolated judge, version 2 scores):

| C | KMC 2.7.2 | SN 2.7.2 build 0006 |
|---|---|---|
| the saved best | 60 | 115 |
| its two `do { } while (0)` fences opened | 545 | 60 |
| the width call given the caller's second parameter | 60 | 55 |
| both | 545 | 0 |

The argument: m2c wrote `width(font)`, but the callee's own code reads `$a1`, and the target leaves the caller's `$a1`
untouched before the call. Under build 0006 the 60 that stays without it is all in the prologue: the target saves `$ra`
before `$s1` and clears the index in `$s1` after the call. The app applied the profile for this function only.

Library families that make both edits: `passthrough_argument` and `fence_open`. No new family was needed.
`prove_chain.py --toolchain sn-n64-272-0006 --flags '-G0 -mips3 -O2 -mgas -meb -mhard-float'` goes 115 -> 55
(`passthrough_argument`) -> 0 (`fence_open`) from the saved best.

Why the app had not found it. The chain under the profiles matched functions use (`profile_climb.explore_usual`) was
never reached: a search the Rust engine takes over returns from its Python first moves before that pass. It also
started from the saved C only, where its 200 compiles went on one step (198 children, 55). It now runs as one of the
first moves and starts from the plain form when that is closer: `explore_usual` replayed from the saved best with the
isolated judge reached 0 in 275 compiles, over two profiles.

Failed experiments that would otherwise be repeated:

- The looked-alike sibling's shape written from scratch, `pen = (0x140 - width(font, text)) / 2;` with the index cleared
  before it: 80 under build 0006 (the index is cleared before the call). Cleared after the whole statement: 425. The
  width in a local of its own, the index cleared next, the halving last: 0 (that is the C the app keeps).
- The same shape under builds 0001 and 0004: 625 and 585.
- A `for` loop with the index cleared in its header: 425.

What is controlled evidence and what is one function: the table is one function, each cell one compile. Which pass puts
the `sra` where it is under KMC was not looked into.
