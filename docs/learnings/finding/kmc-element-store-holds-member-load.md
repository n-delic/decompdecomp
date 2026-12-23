---
title: A local vector's element stores hold back a member load; byte-offset stores do not
kind: finding
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

What the function (or case) looked like and the exact compiler and flags: a 296-instruction N64 billboard matrix
setup whose `switch` arms each build a local `f32` pair (`rot[0] = 0.0f; rot[1] = 1.0f;`), test a member of the
node (`lw $a1, 0x24($s3); ...; beqz $a1`) and pass it to a rotate call. The target builds the constant
(`lui; mtc1; nop`), loads the member, then does both stores (`sw $zero`, and `swc1` in the branch's delay slot).

The source change, and the measured result before and after (scores, the judge used): element stores keep the member
load behind them (the two may be the same memory to GCC), and reading the member into a local first puts it before
the `lui`. Writing the stores as `*(f32 *) ((u8 *) rot + 0 * 4) = 0.0f;` with `p->angle` read directly in the test
and the call lets the scheduler place the load: 880 to 0 on the app's judge (decomp-repair rule
`float_pair_offset_store_before_load`). In the same function, three loads through a pointer followed by stores to
separate `f32` globals were scheduled together until the globals were written as elements of one unsized array
(1267 to 240; the existing family `unsized_extern_array` finds it).

Failed experiments that would otherwise be repeated: the stores moved after a copy of the member (240); the stores
in an inline helper taking the vector's address (640, the call's `$a0` is built early); a struct with two members
(880).

What is controlled evidence and what is one function: one function; the four arms all behaved the same way.
