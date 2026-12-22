---
title: An IDO -O1 LZO1X decompressor with -5 and -6 error returns is the bounds-checked one, exact from its published shape in one rule
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 356-instruction N64 leaf, IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`, saved best 30184 after 98
attempts by 13 agents, all from m2c's goto draft ("Flowgraph is not reducible"). It sits right after the unchecked LZO1X
decompressor (docs/learnings/function/ido-o1-lzo1x-decompressor-from-source.md) and shows the same constants: `slti $at,
$t9, 0x12`, `addiu $t3, $t0, -0x801`, `andi $t8, $t2, 0x8; sll $t7, $t8, 11`, `-0x4000`, `lbu $t2, -0x2($t1); andi 0x3`.
What it adds is `lw K($sp); subu; sltu $at; bnez` before every copy, and four small exits returning -4, -5, -6 and -7:
the bounds-checked decompressor.

The source change, and the measured result before and after (scores, the judge used):

The matched neighbour's C plus the published checks was exact at the first compile (30184 -> 0, the app's judge):

- two more ends in the frame, declared after the four `register` locals: `u8 *ip_end = arg0 + arg1; u8 *op_end = arg2 +
  *arg3;` (the output's room is read from the length before `*arg3 = 0`);
- `if ((u32) (op_end - op) < (u32) (n)) goto output_overrun;` and the same for the input before each copy, the output's
  first; one check of a byte (`< 1`) before a zero run and inside it, after the step;
- `if (m_pos < arg2) goto lookbehind_overrun;` after each distance;
- `while (ip < ip_end)` for both loops, and `return -7;` after them;
- the 0x40 token's own two checks, then `goto copy_match;` past the shared ones.

decomp-repair rule `lzo1x_decompressor_published_shape` (#4576) writes the whole body, and the parameters' types, when
the target shows the format: 30184 -> 0 in one child, and the unchecked decompressor 0 from a stub.

Failed experiments that would otherwise be repeated:

- `prove_chain.py --families all` from the saved best: 30149 at its cap of 400 judged variants. The draft was a wrong
  program (a zero run without its `+= 0xFF`, a trailing length never set), so respelling it could not be exact.
- One change at a time from the exact source: no `register` 74740; the outer loop as `while (1)` 2110; the 0x40 token
  falling through to the shared checks 1970; three `return`s for the nested `?:` 1066; the two ends declared in the
  other order 511; each copy of a group on its own line 320; the two ends declared before the `register` locals 23.
- The closer score under GCC 2.7.2 (25752) that the brief offers is no evidence of the compiler: the code is IDO's.

What is controlled evidence and what is one function:

The scores are the judge's on this function, the ablations included; the rule was also judged on the unchecked
decompressor. That a library's published source is the start, not the search's best, now holds for three functions of
one library.
