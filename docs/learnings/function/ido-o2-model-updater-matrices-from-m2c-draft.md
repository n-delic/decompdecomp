---
title: "IDO -O2 model updater: 64-byte matrices copied whole, the buffer a dispatcher takes in $a1, and record pointers read in place"
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 304-instruction N64 scene-graph model updater: seven 4x4 float matrices in the frame, five block copies (`lw $at; sw $at`,
three words a pass), a near/far clamp, a perspective call, two countdown loops over an array of nodes. The function's
profile was `-O1 -mips1`, where 135 attempts had stopped at 31287. Filled delay slots, `beql`/`bc1fl` and no nop after a load say
ido-5.3 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. A closer attempt under that profile was kept at 3486.

The source change, and the measured result before and after (scores, the judge used):

Written from the target with typed records and members (`node->data->cur.m30 *= 16.0f;`, `arg0->m10C = spA0;`,
`&cam->norm[arg0->frame]`), one counter for both loops, it was exact at the first compile (`fast_judge.py`, then the app's
own judge). Two unread words above the first `spXX` size the frame.

From m2c's draft under the same flags, by library steps only:

| step | score |
|---|---|
| the draft | 14898 |
| `M2C_MEMCPY_ALIGNED(d, s, 0x3C)` and the word at 0x3C after it are one 0x40-byte assignment | 5548 |
| `f(0x41800000, 0x40000000, &m, ..)`: $f12 and $f14 leftovers, dropped from the call and prototype | 4268 |
| a dispatcher called `f(p)` hands $a1 on: `f(p, &out)` or `f(p, &s)`, read off the multiply that follows | 2155 |
| the pointer of a copy read in the copy | 1902 |
| address-only `f32 spXX` as 64-byte records; `P + K + (i * 2)` for `P + (i * 2) + K` | 1902 |
| `merge_disjoint_temporaries`, `field_copy_reread`, byte steps and sums (six), `inferred_record_layout` | 25 |
| `ido_sp_declaration_order`, `unread_stack_scalars_drop`, `m2c_value_temporaries_readback` | 1 |
| the last matrix declared after every scalar | 0 |

Steps two to six and the last are decomp-repair #4592's rules.

From the 3486 near-match: its three record-pointer locals read in place at every use (`p->data` again after each float
store) 1032, the NULL test reading the field itself 648, one counter for both loops 155, a pad word and the loop's flag test in
place 140, the shift's index a record member 5, the constant summed before the index 0.

Failed experiments that would otherwise be repeated:

- Tuning the `-O1` best: 28400 at `-O2`. Start from the draft or from the target.
- `prove_chain.py --families all` from the draft at 800 judged variants: 6323; from the near-match at 400: 2565 (it takes a
  read fence first).
- Inlining a copy's pointer when the copy names it twice leaves one use unset (3072 for 1902).
- `struct { f32 m[16]; } sp54;` in the function: `ido_sp_declaration_order` cannot place it (21). With the type at file scope it can (1).
- `&((T *) p)[i]` for `p + (i << 6)` through casts changes nothing; `i` read as `*(u8 *)((u8 *) p + 4)` costs 135 against a member.

What is controlled evidence and what is one function:

Each score is one edit in this one function. Taking single choices out of the exact source: the member index 135, one
counter a loop 520, a local for the loop's flags 115, the loop's entry test written `i = n - 1; if (n != 0 && i != 0)` 200. The
order of a compound assignment, the steps' order in the loop and `do`/`while` against `for` change nothing here.
