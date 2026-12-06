---
title: Repair lanes must keep a stored call name the saved source still uses
kind: finding
compiler: old_agbcc -mthumb-interwork -O2
evidence: controlled
date: 2026-12-04
---

What the function (or case) looked like and the exact compiler and flags:

The repair lanes passed a GBA function's stored assembly to decomp-repair: `bl sub_X` where X is a `_call_via_rN`
thunk, and luvdis's bare `bl _ADDR`. Drafts read both respelled (`Console.draft_call_names`). Giving the lanes the
respelled text whole looked like the fix, so `arm_call_veneer_indirect` would not have to guess which call is a thunk.

The source change, and the measured result before and after (scores, the judge used):

No source change or judge run; proposals were compared, read only, on one GBA game (30 functions with such calls,
decomprepair 0.6.710, the 30 declared repairs that read the assembly, an empty header, up to four saved sources each).
With every call respelled, `arm_call_veneer_indirect` lost all its children on the saved sources of 5 open and 3
matched functions, and `arm_untouched_param_argument` lost both of its on 2 matched ones: both families find a call
only under the name the source calls. (0.6.709, whose family skipped `bl _call_via_` lines, lost more.)

So `app/repair_asm.py` respells a call only for a source that doesn't call its stored name. On that game this leaves
the assembly unchanged for every saved source that calls one (263 attempts, 26 bests, 6 matched sources, 28 machine
drafts); only the sources of two matched functions call none of them and see the new names.

A made-up draft that calls `sub_ADDR` where the stored text says `bl _ADDR` gets no child from
`arm_untouched_param_argument` on the stored text, and one on the respelled one.

Failed experiments that would otherwise be repeated:

Respelling every call (above). The four functions with a bare label, their sources rewritten to call `sub_ADDR`, got
the same children either way, from every declared assembly-reading repair and from `draft_repairs.variants` as a whole.

What is controlled evidence and what is one function:

The gain is controlled evidence only. The app cannot tell `arm_call_veneer_indirect` which `sub_X` of an older source
is a thunk through the assembly text: it still reads that from the target (since 0.6.710, the register too), and
being told would need an input of its own in decomp-repair.
