---
title: An overlay state switch rebuilt from its jump table; a signed member bit test and a missing global argument finish it
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp64
evidence: verified
date: 2026-12-09
---

What the function (or case) looked like and the exact compiler and flags:
A 551-instruction N64 game-state function in an overlay linked without its KSEG0 bit (code run at 0x8028xxxx, its
23-entry jump table and pool at 0x00214C30..0x00214C77, ROM = (address | 0x80000000) - 0x7E410420). It clears a
12-byte stack buffer, runs a setup block once (`D_8004EC80.m3`), a block of timers on a current-entity record, then
a `switch` on a mode byte whose arms call helpers and step two small sub-state machines (`m13C`, `m13D`), and a common
tail. Flags as above (the function's own; no profile change). Called through a table: written `void`.

The source change, and the measured result before and after (scores, the judge used):
App judge (`setup.py try`) and `fast_judge.py`. m2c's draft stopped at the `jr` ("the jump table's data is not in the
project"): saved best 25655 after 12 autopilot attempts.
1. Rewritten from the assembly (annotated with branch targets) with the table read from the ROM: cases 0, 1, 2, 12, 13,
   14, 20, 21, 22, the rest `default` (which falls into the tail). Case 0 and case 1 `return` (their `j` goes to the
   epilogue). Pool reads as raw `*(f32 *)0x214C68`, `*(f64 *)0x214C70`; `fabs` of a float difference as
   `__builtin_fabs` (`cvt.d.s; abs.d`); `2000.0f` passed to a `(Vec3 *, f32)` callee (`lui $a1, 0x44FA`). The two
   sub-state machines as nested `switch`es whose shared `m13C++` and `func_8010C35C` tails jump2 cross-jumps between
   the arms (case 20's `case 0:` falls into `case 1:`). Local judge 3800.
2. Hand edits, each judged: the float compare written `x > K` (the pool constant loads first); the `m142 = 1` arm
   first (`bnel` with the `0` store annulled); a ternary call argument written as one call per arm
   (`ternary_call_arms`); a table member tested after a store read into an `s32` local first (`s32 x = T[i].m8;
   p->mA0 = 0; if (x == 0)`: `lh`, store in the delay slot; an `s16` local gives `lhu; sll`); `(r->m2C = f(...)) == -1`
   for a stored and tested `s16` result. 2385 -> 2175 -> 1875 (app 1875; 6 rows apart from 11 relocation-rendering rows).
3. `s32 f = q->m1C; if (f & 2)` for `if (q->m1C & 2)` on an `s16` member: `lhu` -> `lh` (1875 -> 1675).
   decomp-repair `signed_bit_test_local` (#2854).
4. The callee `func_8010D9EC` (unmatched) takes the entity as a second argument: the target loads `lw $a1,
   %lo(D_8007B1A0)($v1)` and builds `$a0` from it; the callee keeps `$a1` in `$s2`. Without it the global sat in `$v1`
   and the mask in `$a1` (three register rows that no spelling of the block moved: 12 variants compiled identically).
   1675 -> 1650 locally, which is only the rendering rows; the app recorded it byte-identical (0). decomp-repair
   `call_arity_global_argument` (#2854).

Failed experiments that would otherwise be repeated:
- For the `lh`: `(s32) q->m1C & 2`, `(q->m1C & 2) != 0`, `(u16)` cast, `q->m1C << 30 < 0`, `(q->m1C >> 1) & 1`,
  `s16` local, a `volatile` read, signed and unsigned bit-field members: all `lhu` (or worse).
- For the case-2 registers: locals for either global, the statement order, `~0x8000` / `0xFFFF7FFF` / `0x8000U`
  masks, `s32` or `u32` field: identical instructions. `signatures.py` cannot flag a missing argument of an unmatched
  callee; read the callee's prologue for the argument registers it saves.

What is controlled evidence and what is one function:
One function. Both library families were run (`decomprepair propose --only`) on the 1875 state with the target's
assembly: their children judged 1675 and 1850 alone, 1650 together (= the app's match). The local judge and the
room host keep showing `lui $s0, 0x8008` / `lui $a1, 0x8003` against `%hi(...)` (unrelocated halves) and the jump
table's `.rdata`; the app's linked-byte verdict is the match. Why the `s32` user variable keeps the signed load is
an observation (SN's combine has no public source).
