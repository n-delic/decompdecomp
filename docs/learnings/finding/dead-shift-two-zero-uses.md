---
title: Two proven-zero uses retain a dead left shift
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-05
---

An N64 update routine had a one-instruction gap after a call. The target reads a word with `lw $v0`, then
does `sll $v1,$v0,2`. The shift result is dead. The saved C kept the target load as a discarded volatile
read, but emitted no shift. It scored 100 under SN GCC 2.7.2 build 0001.

Read the word once as a volatile unsigned 32-bit value and bind `shifted = raw << 2` in an unsigned 32-bit
local. Use `shifted & 3U` as the condition for two identical copies of the existing halfword decrement
calculation. Use `(shifted << 30) >> 30` as a byte offset added to the address of the existing halfword
store. The low two bits of `shifted` are zero for every unsigned word. The second expression selects
those same bits using unsigned 32-bit shifts, so the store address is unchanged. There is still one
volatile load, one halfword read, and one halfword store in the edited region.

The live linked judge scored the result 0 across all 111 instructions under the same profile. The
compiler removed the branch and address adjustment while retaining the otherwise dead shift. Discarded
shift expressions and a plain dead local stayed at 100. Using only an always-zero address term also
failed to restore the shift. The exact pair was measured in one function. The pass that kept the shift
was not isolated.

The two uses are source scaffolding for this measured case. The existing `dead_local_stage` repair
stages real operands in unused locals, and `opaque_symbol_base` uses a zero term to preserve an
address base. Neither supplies this paired shape. Keep this as a manual probe pending independent
evidence that it generalizes.
