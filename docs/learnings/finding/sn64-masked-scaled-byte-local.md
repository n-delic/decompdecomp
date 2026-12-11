---
title: SN64 masked scaled byte locals affect constant hoisting
kind: finding
compiler: sn-n64-272-0001 -G0 -mips3 -O1 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-11
---

An N64 display-list builder used a byte-masked index to read a small local table. It scaled that index by a power of two and read the scaled value only through byte masks while building packed words.

Changing the scaled local from a signed word to an unsigned byte and keeping all masks reduced the linked-byte judge score from 2032 to 1620. The target and candidate both used a shift for the product. The declaration change also restored a loop-invariant texture word in a callee-saved register. Narrowing is behavior-preserving here because the input is already bounded to 0 through 255, the multiplication fits a signed word, and every read observes the same low byte.

A separate near-match showed an interaction with register allocation. Assigning a shift only on the edge that skipped one callback shortened the shift pseudo's live range from ten to eight and let it use the target return register. The target and candidate both put that shift in the branch delay slot. The change also altered which pair of constants stayed in saved registers, so the overall score went from 25 to 445. The three observed constant pseudos all had four references. All three grew by two instructions in the liveness report, yet their allocation order changed. A byte declaration for the first packet discriminator recovered the correct constant registers at score 215 and left a cursor copy and an additional low-bit mask. Retyping that discriminator to a halfword, moving the first mask around the cursor advance, or assigning an explicit local for the constant did not recover all target instructions.

These measurements are from a single linked-byte case under one compiler profile. Synthetic tests for the repair establish source and target recognition.
