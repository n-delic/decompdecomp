---
title: IDO -O1 register homes follow the declared width and order (byte register locals, a moved pointer home), then two | operands exchanged together
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-17
---

What the function looked like: a 299-instruction N64 display-list routine (a puzzle game's piece renderer). It reads a
byte field of its record argument into `$s0`, an alpha value into `$s1` (one of three arms multiplies two bytes and
shifts by 8), calls a function pointer and five helpers, then writes `G_SETPRIMCOLOR`, `G_SETENVCOLOR` and
`G_RDPPIPESYNC` words through `Gfx *` macro locals (the store-then-reload pairs `sw $s5, 0x68($sp); lw $t4, 0x68($sp)`)
and a `switch` on a mode byte with a texture-rectangle arm and a four-word arm. The target saves `$s0, $s1, $s5, $s6, $s7`
only: `$s2..$s4` are never used, the cursor is `$s5`, the record pointer `$s6` and the switch value `$s7`. Frame `-0x78`.

The saved best (82, after about 100 attempts by six agents) had every instruction right but the frame `-0x88`: every
stack offset 0x10 off. It declared `register s32` for the two bytes and for three unused `pad_s2..pad_s4` (which keep
`$s2..$s4` free), then `register u8 *dl, *st`, then the macro locals and a phantom `s32 mode;`.

How IDO lays the frame out (probes of small functions, then the function itself):
- Every declared local has a frame home, `register` locals too, in declaration order, the first declared highest; the
  home has the declared width, so three unused `register s32` cost 12 bytes and three `register u8` pack into 4.
  (`register int` x3 used: frame 0x38; plus three unused: 0x48.)
- An unused `register` local still takes the next saved register number (the target's gap), and does not save it.
- A `register` local declared in a block keeps its home and its register after the block ends.
- A `switch` value lives in a saved register of its own that has no home.
- The home of a `register` local declared between two stack locals sits between their slots: the target's unused word
  at 0x5C between the pipe-sync local (0x60) and the first switch-arm local (0x58) is the record pointer's home.

The source change, and the measured result (the app's judge, `fast_judge.py`, confirmed by `compile_and_diff`):

| step | edit | score |
|---|---|---|
| 0 | saved best | 82 |
| 1 | byte register locals: `register u8` for the field byte, the alpha and the three pads; the alpha's `& 0xFF` dropped (`a = (u32)(x * y) >> 8;` compiles to the target's `mflo; srl; move; andi; move`) | 115 alone |
| 2 | `register u8 *st;` moved into the phantom `s32 mode;`'s place, after the three macro locals | 115 alone |
| 1+2 | together: frame `-0x78`, every slot right, 13 register rows left | 65 |
| 3 | `G_SETTILESIZE` w1 written `tile << 24 \| lrs << 12 \| lrt` (was `lrt \| (tile << 24 \| lrs << 12)`) | 95 alone |
| 4 | the `0xF1` word written `lo \| hi << 16` (was `hi << 16 \| lo`) | 120 alone |
| 3+4 | together | 0 |

Steps 3 and 4 each show as an `or rd, rs, rt` with its operands the other way round; IDO hands out temporaries in
rotation through the function, so either fix alone renames every later temporary. The match relies on the three unused
`register u8` pads (they stand for whatever the original kept in `$s2..$s4`).

Library families (decomp-repair): `ido_register_byte_home` (steps 1+2 as one child; `ido_register_byte_home_narrow`
and `ido_register_home_slot` alone) and `or_operand_commute_pair` (steps 3+4 as one child; `or_operand_commute` alone).
Before them, `prove_chain --families all` judged 400 of 1062 children of the saved best with no improvement, and from
the 65 state `reassociate` (ten children, three-operand chains only) with `--combine 10` found nothing.

Failed experiments that would otherwise be repeated:
- Removing the pads: 413 (the cursor and record pointer move to `$s2`/`$s3`). Pads in a block at the top: 374, frame
  unchanged.
- Removing `s32 mode;` alone: 106. Two more unused `register s32`: frame `-0x90`, 939.
- `register u8` for the byte and alpha while keeping the alpha's `& 0xFF`: 1060 (an extra `andi`).

What is controlled evidence and what is one function: the frame rules come from small probes compiled with the same
compiler and flags (`compile_snippet.py ido-5.3`) and agree with the function; the operand-order behaviour of `|` and
the rotation of temporaries are one function.
