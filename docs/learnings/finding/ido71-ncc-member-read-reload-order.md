---
title: A byte member reloaded after the block's float reloads means C++ (IDO 7.1 ncc) reading the member directly
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-24
families: [cpp_embedded_object_virtual_call, cpp_embedded_object_virtual_inline_wrapper, block_matrix_call_argument_and_compared_call_words]
---

## Case

An 803-instruction N64 boss update: a state byte tested in every block, five 0x40-byte matrices, virtual calls through a `{s16 delta, s16
index, fn}` table (`lh $t, 0x10($v1); lw $t9, 0x14($v1); addu $a0, $t, $v0; jalr $t9`). As C under `ido-7.1` its best stayed at 60 on one
row: after `if (.. && state == 1) { p->flag = 1; }` the target reloads `lwc1; lwc1; lbu $v0, 0x28E($s0)`, ours `lbu; lwc1; lwc1`.

## Rule

uopt puts the reloads of members killed by a store at the end of that block, in the order the members were first read. A
`state = p->state;` statement in the source is not one of them and its load comes first. So the `lbu` after the floats says that the source
has no local: every test reads `p->state`.

Written that way in C (`cfe`) the byte goes to `$t` registers, loaded at each test (8005). The C++ front end's output for the same text keeps it
in `$v0` throughout. The two changes only pay off together:

- C, local, `ido-7.1`: 60. C, member read directly: 8005 (casts, `& 0xFF`, unsigned constants, `if (x)` for `x != 0`: the same or worse).
- The saved C with its local, wrapped in `extern "C" { }` with casts, `ido-7.1-ncc`: 1508.
- Member read directly and wrapped, `ido-7.1-ncc`: 103, only frame rows and the vtable calls' registers.
- Virtual calls through classes instead of vtable temporaries, no scaffolding: 1125, the last call apart from it 25.
- `p->part.update(x)` on an embedded object is a direct `jal`: called inside an inline method of its class, or through `(0, &p->part)->update(x)`,
  it uses the vtable. `(&p->part)->update(x)` stayed direct here.
- Each matrix declared in the block that fills it, one word above the last one for a nested call's result, one `f32` at the top for a call's
  result compared with a global: 0.

## Failed experiments

Under C, for the last row: `#line`, one-line blocks, statement order, `-g3` (560), `-O3` (60), `ido-5.3` (60). The best's `s32 buf[15]` passed as
`buf - 1`, its shared state locals and empty loops were all standing in for the C++ front end's frame, eight bytes smaller.

## Scope

One function. When a C best of a game with such vtables is stuck on order or frame rows, wrap it in `extern "C"`, add the casts C++ asks for and
judge it under `ido-7.1-ncc` before tuning it: "does not compile" there says nothing about the profile.
