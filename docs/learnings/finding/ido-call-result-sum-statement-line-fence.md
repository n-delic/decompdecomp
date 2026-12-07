---
title: ido call result sum statement line fence
kind: finding
compiler: IDO 7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-07
---

What the function (or case) looked like and the exact compiler and flags:

A 91-instruction N64 title-screen draw routine in a C++ game (C equivalent judged; the function's own profile above,
ido-5.3 the same). It prints credit lines with `print(x, y, str)`; two of them sit right of a label:
`print(width(&label) + 0x55, y, &value)`. The target sets the arguments as

```
lui   $a2, %hi(value)
addiu $a0, $v0, 0x55
addiu $a2, $a2, %lo(value)
jal   print
addiu $a1, $zero, 0x1E
```

while every plain spelling gives `lui; addiu $a2; addiu $a0,$v0,0x55` (4 operand rows, score 40).

The source change, and the measured result before and after (scores, the judge used):

```c
x = width(&label) + 0x55;
do { print(x, 0x1E, &value); } while (0);   /* the call on the line after the sum */
```

40 -> 0, app judge byte-identical (both sites changed; a do-while(0) print macro used for every print call also
matches). `if (1)`, `while (1) { ...; break; }` and `switch (1) { case 1: ... }` around the call do the same.

The rule, from the as1 input (`cc -S`) and assembling hand-edited `.s` files with the same as1:
- as1 keeps a `la` pair together whenever the competing argument is one instruction, in every input order
  (`addu`, `li`, `lw`, `sll` alike); it splits the pair only when a `.loc` (a new source line) sits between the
  sum and the `la`, or when the other argument is a two-instruction chain.
- ugen emits the sum under the earlier statement's `.loc` only when uopt does not sink it into the call. A plain next
  statement (`x = ...; f(x, ...)`, a bare `{ }` block, `;`, a comma) is sunk; a do/if/while/switch scope is not.
- The line matters: `{ s32 x = w + 0x55; do { f(x, ...); } while (0); }` on ONE line scores 40, the same with a
  newline before `do` scores 0 (no `.loc` change on one line).

decomp-repair family `call_result_sum_line_fence` writes the local, the newline and the fence as one child.

Failed experiments that would otherwise be repeated:

- Return and parameter types (`s16`, `u16`, `char *` and K&R for both callees), variadic and unprototyped
  declarations, string literals, one record holding all strings, `0x50 + width + 5` and other operand orders, a
  temporary in the same or an outer scope, multi-line arguments, C++ inline wrappers under NCC, `#pragma no side
  effects`, labels and empty if/else after the call: all 40.
- as1 CPU models: `-Wab,-tfp` does split the pair but breaks the rest (1615); `-r3000/-r6000/-r4600` worse.

What is controlled evidence and what is one function:

Controlled on this function (each site alone moves its own two rows; the one-line form and the unfenced form undo
it) and on snippets assembled by hand. Why uopt leaves the sum at a structured statement's boundary is a hypothesis.
