---
title: a global read ahead of a loop, and a raw stepped store in it, is a record member stored by index
kind: finding
compiler: sn-n64-272-0006 -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 52-instruction N64 display-list helper: it steps a word counter in a global, writes one `s16` member of twelve
16-byte vertices of the current frame's buffer from a halfword table plus `counter << 6`, then appends two commands. The
profile in force was `sn-n64-272-0004` with the same flags; the function was built with 0006.

The target reads the counter's low half (`lhu $v1, 2($a0)`) and shifts it once, before the loop. m2c drafts the read inside
the loop beside a store through a stepped byte offset (`off += 0x10`, `sh $v0, 8($v1)`). Compiled like that, the `lhu` and
`sll` stay in the loop. Earlier attempts hoisted the read by hand into a local, `*(u16 *)((char *)&G + 2)`, which fixes the
loop and leaves the registers wrong.

The rule: GCC 2.7.2's `true_dependence` says a store to a struct member or array element at a varying address
(`MEM_IN_STRUCT_P`) can't touch a scalar at a fixed address; a store through a plain cast pointer can. So with
`TABLE[row][i].member = src[i] + (G << 6)` loop.c hoists the read of `G` itself, and it makes the target's stepped
offset and source pointer from `i`. The truncating store narrows the read to the low halfword (`lhu 2(...)`), so that is `G`
by name too. This is the other side of `docs/learnings/function/scalar-global-in-struct-access.md`, where the read stays.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the 0 confirmed by an exact `compiler_experiments` trial and `suggest`. All under 0006 but the last row.

| source | score |
|---|---|
| m2c's draft, with the two commands as `*G++` records and the global read by name | 3245 |
| the same, the store through a struct pointer at the stepped offset (`((Rec *) (off + TABLE))->v`) | 100 |
| the same, by index with the source still read into a temporary (`TABLE[row][i].v`) | 40 |
| the same, `src[i]` in the statement too | 0 |
| the plain function with `s32 i` (`slti` for the target's `sltiu`) | 200 |
| the plain function with `u32 i` | 0 |
| the plain function with `u32 i`, under `sn-n64-272-0004` | 550 |

The record table and the global read by name only pay off together: in the plain function, either one alone is 1030 or worse.

Failed experiments that would otherwise be repeated:

`for` or `do`/`while` for the loop and the display-list record's declaration made no difference (the same bytes).
`row_subscript` offered `((s16 (*)[0x60]) TABLE)[row][4]` for this store: it scores better (4620 -> 3130) and is a wrong
program, since it drops the loop's step.

What is controlled evidence and what is one function:

The table above undoes one edit at a time on this one function. decomp-repair's rules `stepped_offset_record_store` and
`sltiu_loop_counter_unsigned` (#3872) write both edits; from the draft, the first followed by `gbi_raw_commands`,
`scalar_global_low_view` and `preheader_local_inline` goes 4620 -> 1460 -> 370 -> 20 -> 0.
