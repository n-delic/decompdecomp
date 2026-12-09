---
title: An actor state switch rebuilt from its jump table, stores in each arm and a call result staged above a store
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 598-instruction N64 actor state function in an overlay linked without its KSEG0 bit (code linked at 0x0027xxxx,
run at 0x8027xxxx; table and pool at 0x00214630..0x002146BF, ROM = link address + 0x1BEFBE0). A countdown with an early
return, a `switch` on a state byte through a 26-entry jump table, then a cooldown block with nine `if (kind == N)`
stores and a final flag update. Flags as above (the function's own; no profile change).

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`) and `fast_judge.py`. m2c's draft stopped at the `jr` ("the jump table's data is not in the
project"): saved best 46529.
1. The switch written from the table read straight from the ROM: case values in code order 0, 1, 2, 4, 5, 3, 15, 24,
   21, 20, 23, 22, 25 (6..14 and 16..19 default), case 15 ending in `return` (its `j` goes to the epilogue), cases 23
   and 22 written whole although jump2 cross-jumps their tails (and case 21's/20's `% 10 + 15` tail). Pool words as
   `*(f32 *)0x2146A0` reads, the double as `*(f64 *)0x2146B8`, `fabs` of a float difference as `__builtin_fabsf`
   (`abs.s`). 5105.
2. The random helper declared `s32` (the target's `slti` on `& 0x1F`; its matched C returns `u32`): 3560.
3. Library chain from there (`prove_chain.py --families all`): `guarded_constant_ternary`, `branch_orientation`,
   `comparison_sides` (the float compare written so the camera pointer loads first): 1970.
4. `v = c ? -10 : 10; p->m9E = v;` as a store in each arm (twice; the target reloads the actor pointer in each arm and
   cross-jumps to one `sh` with the constant in the `j` slot): 1565. decomp-repair `select_store_arms` (#2846).
5. `p->mBC = 0; p->mA2 = rand() % 25 + 25;` as `s32 r = rand(); p->mBC = 0; p->mA2 = r % 25 + 25;` with `r` declared in
   the block (the target loads the actor pointer once, after the call, between `mult` and `mfhi`): 1060.
   decomp-repair `call_result_above_store` (#2846).
6. Camera pointer assigned before the `&D_80075568` pointer (`independent_statement_swap`): exact. The local judge
   still shows 900 for six `lui $s1, 0x8008` delay-slot rows (rendering of unrelocated halves); the app's
   linked-byte verdict is a match.

Failed experiments that would otherwise be repeated:
- Step 5 with a function-wide local (shared with the cooldown block's `kind`): 1760, the value took `$s0`.
- `D_8007AFF8->mB4 < c->m28` with `c = D_8006A4FC` held in a local: the actor pointer loads first (worse).

What is controlled evidence and what is one function:
One function. The two new families' children were judged on the chain's 1970 state; a chain of
`select_store_arms`, `call_result_above_store` and `independent_statement_swap` from it gives the matched text (apart
from the local's name). The local judge's "ROM has no bytes at D_00214638" note does not stop the app's verdict.
