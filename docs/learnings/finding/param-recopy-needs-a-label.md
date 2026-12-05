---
title: A parameter copied back into $a0 before a call survives only past a label (jump2 no-op moves)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2 -g
evidence: verified
date: 2026-12-05
---

What the function (or case) looked like and the exact compiler and flags:

A 99-instruction list walker in an N64 game (KMC GCC 2.7.2). The prologue copies the first parameter
(`addu $s0, $a0, $zero`); before the first call the target copies it back (`addu $a0, $s0, $zero`, in the delay
slot of the `beq` that skips the call) although `$a0` still holds it. Every candidate compiled without that copy and
left the slot empty: one differing row. Its epilogue (`addiu $sp; jr $ra; nop`, the slot unfilled) is what KMC
2.7.2 -O2 writes with `-g` (reorg leaves the epilogue delay list empty), and SN GCC 2.7.2 (`sn-n64-272-0001
-G0 -mips3 -O2`) writes it without `-g`: both are exact with the source below.

The rule (gcc 2.7.2 `jump.c`, `reload.c`): the last jump pass (jump2, `jump_optimize (insns, 1, 1, 0)` in
`toplev.c`) deletes a register copy whose value the destination already holds. `find_equiv_reg` walks back from the
copy, finds the prologue's `s0 = a0` and nothing between that sets either register, a call, or a CODE_LABEL. A
label stops the walk. The label that exists at jump2 and leaves no trace is the one after a conditional store flow
deleted as dead: the jump to it ("jumps to .+1 left by dead-store-elimination") goes in jump2's main loop, after its
no-op pass has already kept the copy.

The source change, and the measured result before and after (scores, the judge used):

- The saved best (m2c, a `do { } while (0)` fence around the two loads): 240 under `-O2`, 220 under `-O2 -g`.
- Fence opened: 200 under `-O2 -g` (only the copy differs).
- A dead guarded load before the first test, into the variable the later loop assigns before reading:
  `if (temp_a1 == -1U) var_s2 = M2C_FIELD(arg0, u32 *, 8);` — 0 under `-O2 -g` (applied as a per-function profile
  through a `compiler_experiments` trial and `suggest`).
- The same store guarded on the parameter (`if (arg0 != NULL) var_s2 = arg0->count;`) is exact at the start of the
  function, of the outer `if` body and just before the call; just before the first `if` on the loaded index it is 20.
- decomp-repair family `param_copy_label_guard` emits these guards when the target re-copies the parameter.

Failed experiments that would otherwise be repeated:

- Flags: `-g1/-g2/-g3/-ggdb/-gstabs/-gdwarf`, `-fno-schedule-insns(2)`, `-fno-delayed-branch`, `-fforce-mem`,
  `-fno-peephole`, `-O3`, `-funroll-loops`, other SN builds and gcc 2.8.1: none keeps the copy.
- Source: loads swapped, `for`/`while`/`do-while (0)`/`switch` shapes, an inline helper, a copy of the parameter in
  another local, the parameter as `s32`: all identical (the copy is deleted after register allocation).
- A constant dead store (`if (c) v = 0;`) is folded by the first jump pass: no label survives. The store must load.
- A forced label (`static void *x = &&L;`) keeps the copy too but changes flow and allocation everywhere except at
  the very top of the function.

What is controlled evidence and what is one function:

The rule is read from the compiler source and reproduced on a made-up function (the copy appears with a label,
disappears without). The guard is one function's match; whether the original had such a store (debug code compiled
out leaves exactly this) is unknown. Scaffolding: the dead store.
