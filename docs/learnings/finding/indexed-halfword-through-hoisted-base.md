---
title: Read the indexed halfword through the hoisted table base
kind: finding
compiler: SN64 GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-11
---

A 137-instruction N64 display-list setup loads up to eight texture
records, gated by the corresponding active counts. The draft tested
a 32-bit word through a byte pointer stepped by two. The game reads
only the selected 16-bit count. The table's address is built before
the loop in a saved register. The target shifts the index, adds the
held base and performs an unrelocated `lhu` at offset zero.

The existing `command_post_increment` and `masked_counter_loop` repairs
brought the app's score from 4625 to 620, then to 200. At 200, changing
`*(s32 *)((index * 2) + counts) != 0` to
`*(u16 *)((index * 2) + counts) != 0` alone scored 0. A declared
`u16` array and normal subscript also scored 0. The app recorded the
array form as byte-identical using the original compiler profile.

The first draw callee used only its first two incoming registers
before making calls of its own. Removing a redundant third argument scored
200 on its own. Adding a full prototype for the texture call to the
array candidate scored 50 because the caller allocated its surviving
loop values differently. Replacing the cursor-address cast with a
direct typed global increment scored 4020.

The Rust `indexed_halfword_read` family follows the relocated table
base established before the first branch and checks the actual
shift/add/halfword-load sequence. It skips bases that are reassigned
and indices scaled for a different width. The scores are from one
function under the specified compiler.
