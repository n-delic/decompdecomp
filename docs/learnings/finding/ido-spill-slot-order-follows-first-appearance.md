---
title: IDO spill slots of call-crossing temps follow the values' first appearance
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:
A non-leaf IDO 7.1 `-O2 -mips2 -G 0` function that passes `arg0 + K` pointers as call arguments. Three of them
(`arg0+0xB8`, `arg0+0x1D4` in a first call, `arg0+0x9C` in a later call) are saved across calls in stack temps. The target's
slots ascended in the order B8, 1D4, 9C; ours put `arg0+0x9C` lowest, two stack rows off (score 2).

The source change, and the measured result before and after (scores, the judge used):
Slots are handed out in the order the values first appear in the C, not in the order of their calls. Adding a dead first
statement `tmp = (s32)(arg0 + 0x9C);` (an existing integer local) and dropping a block-local `s32` that only copied a call's
result (each extra scalar local moves the aligned temp region one slot) took the function from 2 to 0 in the app's judge.
Each edit alone scored worse (7, 17, 24).

Failed experiments that would otherwise be repeated:
Reordering local declarations (all six orders: 2), a named pointer local for the value (frame grows: 17-24), removing the
duplicate guard (1657), folding `tmp` away (367-440). prove_chain over every family (742 children) found nothing.

What is controlled evidence and what is one function:
One function; the slot order rule is read off four variants and is a hypothesis, not confirmed in the compiler.
