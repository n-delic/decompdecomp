---
title: gcc28 pointer local address operand order
kind: finding
compiler: SN64 GCC 2.8.1 (sn-n64-281) -O2 -G0 -mips3 -mno-check-zero-division
evidence: observation
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

An N64 mesh display-list builder (SN GCC 2.8.1) indexes a global pointer to 16-byte texture records,
`MeshImage *D_8002C1B0`, by a texture number. The target computes every such address as
`sll $v0,$t,4; lw $v1,%lo(D_8002C1B0)($s7); addu $rd,$v0,$v1` (the scaled index first).

The source change, and the measured result before and after (scores, the judge used):

`img = &D_8002C1B0[tex];` (a pointer local) gives `addu $rd,$v1,$v0` (the base first); `D_8002C1B0[tex].width` used
directly gives the index first. The reason is GCC 2.8's `expand_binop`: for a commutative operation it swaps the operands
when the target is not a register and the first operand is not a register while the second is. The base is a load
(still a MEM when expanded) and the scaled index a register, so an address expanded for a memory reference or into a
temporary comes out index first; assigning to a register variable passes that variable as the target, nothing is swapped,
and the base comes first. The same holds in an inline helper's arm reached after `img` was set elsewhere: the arm
recomputes the sum in the base-first form. Choosing per arm between `img->` and direct indexing moved the function from
1621 to 775 (fast judge), but the two arms whose branch shape needs `img` keep the base-first `addu`.

Failed experiments that would otherwise be repeated:

`(img = &D_8002C1B0[tex])->width == ...` and `(img = D_8002C1B0 + tex)->...` (1955); setting `img` after a direct
comparison (index first, but an extra copy of the address and other registers: 966-1471); `tex[D_8002C1B0]` is the same
tree as `D_8002C1B0[tex]` (the C front end always puts the pointer first).

What is controlled evidence and what is one function:

One function; the operand rule is read from GCC 2.8's `expand_binop` and matches every arm measured here.
