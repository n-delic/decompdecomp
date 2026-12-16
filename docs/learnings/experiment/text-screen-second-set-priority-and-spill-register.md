---
title: Why a second set of the early address is not enough, and where the s6/s7 swap comes from (145 stays)
kind: experiment
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-13
---

What the function (or case) looked like and the exact compiler and flags:

The N64 text-screen builder of experiment/single-set-address-above-call-experiments.md and
finding/birthing-set-sinks-below-call.md (434 instructions, saved best 145, the flags above). Read those first: this
entry adds what a later session measured and read, so the next one does not repeat it.

The source change, and the measured result before and after (scores, the judge used):

All scores are from the fast judge, starting from the two-variable version (early `text`, late `msg`: 560, the
allocation right and the early `lui/addiu` below the call) unless they say otherwise. None beat 145.

- The priorities that the target needs, from the greg dumps of the 560 and 145 versions
  (priority = floor_log2(refs) * refs / live):
  - early `text`: 6 refs, 237 insns live. With REG_EQUIV (single set) the live length is doubled: 0.025.
    Without it (any second set): about 0.05, or 0.055 if the second set adds a ref.
  - the record-table base (a loop-hoisted `&table`, REG_EQUIV from cse's REG_EQUAL): 7 refs, 211 live, doubled: 0.033.
  - `$s0`'s other user 0.067, the late `msg` 0.040, the `' '` constant 0.019.
  - The target has early `text` in `$s5` and the table base in `$s4`, so the base was allocated first. A second set
    of `text`, which is what keeps its `lui/addiu` above the call (no sched1 birthing boost), puts it at about 0.05,
    above the base's 0.033, and it takes `$s4`. So the target's base cannot have been REG_EQUIV either: undoubled it
    is 0.066, which is above 0.05 and still below the 0.067 that has to take `$s0` first. Two code-free second sets
    would be needed, one for each pointer, and none is known (see the previous entries for the ones that cost code).
- Loop notes, measured:
  - `do { } while (0);` just before `text = BUF`: 520. `text` is above the call and both `$s4`/`$s5` rows are right,
    but sched2 still sees the notes on the `lui/addiu`, so all prologue saves stay above it (the target has them
    after the argument loads).
  - `do { } while (0);` just after `text = BUF`, or `for (;;) { D_8009B80C = 0; break; }`: 490. The store becomes the
    barrier and goes above the argument loads.
- The `' '` constant / reload register swap (`$s6`/`$s7`), read in the greg dump of the 145 version:
  - The `/600` high part of the second time block is a local quantity that prefers HI_REG. local-alloc gives it HI,
    reload spills HI for another multiply, and it goes to the stack (slot 0x1c) in both builds; the other two high
    parts of that block get `$v1` and `$a0` from local-alloc, as in the target.
  - The hoisted `' '` constant is the last global allocno (0.019). Pass 0 of find_reg only offers registers used so
    far and every one of them conflicts, so pass 1 gives it the lowest free register, `$s6`. reload then takes the
    first unused call-saved register, `$s7`, as its GR spill register (order_regs_for_reload).
  - In the target the spill register is `$s6` and the constant is in `$s7`. So `$s6` was not free for the constant
    when global allocated it, yet it holds nothing in the final code: a conflicting allocno held it and reload evicted
    it (to the stack or to a register no later than `$v1`), or the constant had a copy preference for `$s7`. Which
    allocno that was is not known.

Failed experiments that would otherwise be repeated:

- `text` as a parameter (`func(char *text)` or a second parameter): 560. flow deletes the dead entry copy, so `text`
  is still set once.
- A forced label after the call (`{ void *lp = &&fill; (void)lp; } fill:`) to start a new block: 560. cse deletes the
  dead address set and the label with it.
- `text = BUF;` inside the fill loop (loop.c hoists it): 745, and the top set is deleted as dead; inside the copy
  loop: 660; only inside the fill loop, no top set: 560; a second `text = BUF` right after the call: 560 (cse deletes
  it).
- The late address written through a copy of `text` (`text = BUF; draw(text); msg = text;`): 235.
  `msg = text = BUF;`, `text = BUF; msg = text;`: 560.
- One variable for both the table base and the late address (`msg = (char *)&table` before the line loop): 3,147.
  The base becomes a user variable and loop.c reduces it differently.

- Measured again on 2026-12-16 (fast judge, none below 145): the other SN 2.7.2 builds on the split version / the
  145 version: `sn-n64-272-0004` 14522 / 13787, `-0006` 20939 / 20479, `-970404` 16531 / 15600, `-0001-as0004`
  560 / 145, so `0001` is the right build; `-fno-schedule-insns` 10728 / 11061, so sched1 is on.
- `prove_chain.py --families all` from the 145 version (400 judged) found nothing; from the split version (1200
  judged) its one step was `pointer_local_reuse` back to 145, then nothing.
- The fill loop written through `BUF` itself instead of `text`: 560 (cse's related values put `text + 0x81f` back
  into the preheader). The inner space loop as a `do { } while`: 145, identical code.
- Fences on the split version: around the call or around the store, 490; around `text = BUF` and the store, 860;
  around the three zero initialisations, 1075; around only `delay = 0`, 580 (sched1 right, sched2 keeps the
  prologue saves above the `lui`). The target's saves stop right at the `D_8009B80C` store, but that is sched2's
  ordinary dependence, not a barrier: the 145 version, which has no fence, already reproduces the whole block.

Second round, 2026-12-16 (same profile, `fast_judge` from the 145 best unless noted):
- A copy that should vanish after allocation, used as the early pointer's second set (`save = text;` around the
  fill loop, the copy loop or the whole first part; from the split version): 360 to 560. The copies stay as
  `move $v0,$s4` ... `move $s4,$v0` and they add references, so the early pointer still ranks above the records
  base (0.057 against 0.033).
- The records base as a pointer local `rec = &D_801DCD24` (set at the top, after the stores, or before the main
  loop, with or without the split): 1957 to 2124. The frame shrinks from 0x48 to 0x38 and a saved register
  disappears, so this is not the target's shape.
- The space value as a named local (`s32` or `char c = ' '`, set at the top, before the main loop or in the body,
  also shared with the fill loop): 6736 to 6761. A user variable is not loop.c's hoisted constant. The inner loop
  as a pointer walk scored 995.
- Why the space constant takes `$s6`: the dumps show that every `mfhi` pseudo prefers HI_REG. Global allocation
  gives them HI, and reload spills HI and evicts them. The one kept across a call (the `0x1c` slot) goes to the
  stack because the only unused saved register, `$s7`, has become reload's spill register. The space constant is
  allocated last (0.019), and find_reg's second pass takes the lowest free register, `$s6`. For the target, `$s6`
  must already be in the space pseudo's conflicts at its turn, or the pseudo must carry a copy preference for
  `$s7`. Nothing in the target occupies `$s6` other than the spill uses, and the only stack slot is `0x1c`, so no
  evicted pseudo explains it. The split version (560) keeps the same `$s6`/`$s7` swap, so this pair does not
  depend on the `$s4`/`$s5` pair.

What is controlled evidence and what is one function:

The priority numbers come from this function's greg dumps and the rules were read in global.c, local-alloc.c and
reload1.c (2.7.2). The conclusion that the target's table base was not REG_EQUIV is inferred from those numbers, not
observed. The scores are one function.
