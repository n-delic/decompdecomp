---
title: GCC 2.7.2 recognizes a direct packed-record pointer increment
kind: finding
compiler: SN GCC 2.7.2 (sn-n64-272-0001) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: observation
date: 2026-12-12
---

A Nintendo 64 renderer walks a fixed stride of six halfwords. Inside one triangle loop, a halfword pointer is initialized three words into the record. The old tail increments that view by six and reconstructs the next record's byte pointer by subtracting the three-word bias.

The loop pass's `basic_induction_var` routine recognizes an RTL addition when one operand is the destination register and the other is loop invariant. It can follow a register copy to the preceding instruction. It does not trace back through the entire chain that reconstructs this record base from a biased cursor.

Advance the original byte pointer by twelve at the loop tail. In the measured source, the ordinary local counter is decremented first and written back after the pointer advance. The before dump verifies the counter as a basic induction variable. The after dump verifies the byte pointer with a step of twelve and combines the halfword addresses onto a second pointer initialized six bytes into the record. The target uses that same offset. The linked score improved from 101,701 to 100,851, and the 400-byte stack frame stayed the same. The candidate grew from 11,788 to 11,790 instructions.

Compare the compiler's `.loop` dumps at the affected loop to distinguish a missing basic induction variable from a [different choice of combined address base](gcc-27-loop-address-base-order.md). This observation uses the same target, compiler and flags with one local tail rewrite. The recorded score remains nonzero. The `advance_packed_triangle_base` repair offers the measured source shape for a proven fixed-size layout.
