---
title: IDO -O2 grid allocator, a rounded-up count taken in two steps and a walked pointer copied from its base before the call
kind: function
compiler: ido-5.3 -O2 -mips3 -32 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 241-instruction N64 function that allocates a backdrop record followed by a grid of vertices, four per 64 by 30 cell,
fills the record (size, viewport, two matrices, position and scale) and then the vertices. The saved best stood at 5838
after 170 attempts, a transcription of the target with the inner loop unrolled as IDO left it: one odd pass, then pairs
of passes whose stores the scheduler interleaved, half of them at negative offsets after the pointer's step. The
function's own profile was right.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`, then the app: 0. Edits on the saved best, each on top of the one before:

| edit | score |
|---|---|
| saved best | 5838 |
| `n = (a / K) + ((a % K) > 0);` as `n = a / K; n += (a % K > 0) ? 1 : 0;`, for both counts | 2254 |
| the unrolled loop as one `for`, `x += 0x40` and `y += 0x1E` as variables | 241 |
| the accumulator's step in the `for` header, `j++, x += 0x40` | 181 |
| the array's start in a local of its own, `p_base = E; ...; o->list = p_base; ...; p = p_base; f(..);` | 161 |
| the `0xFF` stores through `u8 *`, not `s8 *` | 11 |
| declarations in the order of the target's spill homes | 0 |

- The rounded-up count: a comparison used as a value has no branch, and the target has one, so `? 1 : 0` is needed
  (3149 alone on the folded loop, from 4924). With the division and the test still in one statement the division by 30
  is done twice (2926 on the otherwise exact source); the quotient assigned first is what leaves one `div` with both
  `mflo` and `mfhi` read.
- The walked pointer: the last difference was `addiu $t6, $zero, 0x3ff` and `addiu $a1, $v0, 0x148` exchanged (20). Set
  early, the pointer gets the right register and comes before the constant; set late, it comes after the constant and
  gets the wrong register (45). The separate base local gives both.
- Homes: at `-O2` a local spilled at offset O in a frame of size T is declaration number (T - O) / 4, and locals declared
  after the last spilled one add nothing to the frame.

decomp-repair #4361 has the first and the fifth step as rules (`quotient_round_up_ternary_step`,
`walk_pointer_base_local_copy`). The header step is `for_tail_step_to_header` and the byte stores
`constant_store_unsigned`, both in the library already. Folding the loop and ordering the declarations are on the
repair list.

Failed experiments that would otherwise be repeated:

- `x` and `y` as `j * 0x40` and `i * 0x1E`: the inner loop is unrolled four times, not twice (17341).
- For the last 20: several thousand orders of the record's stores, statements joined on one line, chained stores, other
  spellings of the constant, of `arg * 2` and of the address, the pointer set before the call and again after it, and
  `-O3`, `-g3` and `-mips1`. None was below 20.
- `sizeof` in the allocation's size: unsigned arithmetic, which under `-mips3` adds `dsll32`/`dsrl32` (535 against 20).
- Reading the pointer back from the record before the loop: 1900 against 80.

What is controlled evidence and what is one function:

One function. Each edit above is controlled (one change on otherwise identical source). Why the separate base changes
the order is a hypothesis: the allocator seems to number the base first while the scheduler sees its copy later.
