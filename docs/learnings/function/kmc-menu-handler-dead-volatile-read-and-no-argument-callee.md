---
title: A menu button handler's dead volatile read, a callee that takes no argument, and arm stores kept apart
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-22
---

What the function looked like: a 54-instruction N64 menu button handler. It reads the pad's pressed buttons, then on
A (0x8000) plays a sound, and on B/Start (0x5000) plays the button sound. Both arms then pick a close code (0x13 with a
global flag set to 1 when a byte global is set, else 8) and call one closer with it. The first arm also makes one more
call when the byte parameter is nonzero. The saved best was m2c's draft with search scaffolding (a phantom
`long long`, a `once` goto ladder), and it scored 405.

The source change and measurements (app judge, `fast_judge` and `compile_and_diff`; exact source 0, each line its
score with only that edit undone):
- `*(volatile u16 *)&D_80134840;` after `pressed = buttonsPressed[padIndex].f0;`: 480 without it. The target's
  `lui; addiu; lhu $v0, 0x0($v0)` loads a value nothing reads. The matched menu neighbours all have this line.
- `playMenuSound(0x56)`, not m2c's `playMenuSound(arg0, 0x56)` (the callee's matched C takes one argument): 105.
- `func_80064750()` with `void func_80064750(void);`, not `func_80064750(8)`: 200. The `$a0 = 8` before the `jal` is
  the join's `code = 8` that the `beqz` put in its delay slot, and the `jal`'s own slot is a `nop`. The callee is
  unmatched, but its first block writes `$a0` before anything reads it.
- `if (arg0 & 0xFF) { func_80064750(); } code = 8;`, not `code = 8; if (..) { f(); code = 8; }`: 527.
- In the first arm, `code = 0x13; menuToggleValue = 1;`, the reverse of the second arm's order: 750 in the same order.
  Equal statements end in equal insns, so jump2 cross-jumps one arm into the other's tail. The scheduler gives both
  copies the same final order, so the bytes of the two arms still agree.

What the library does (decomprepair 0.6.1127, every module and rule run directly on each leave-one-out state):
`call_arity_from_registers` drops the stray first argument, `adjacent_init_swap` and `same_line_store_reverse` reverse
the arm's stores, and `default_into_else` / `delay_slot_duplicate` sink the constant. Nothing inserts the dead volatile
read (the symbol is only in the target), and nothing drops an argument that only the unmatched callee's code shows
is unused. Both are on the repair list. From the saved best no single child improves: all five edits are needed together.

Failed experiments: the m2c order in both arms (750); `code = 8` before and inside the `if` (527); `target_call_arity`'s
child drops playMenuSound's last argument, not its first (no better).

Second case (same game, same profile): a 121-instruction menu-state dispatcher (a guard that calls one function, then
a 23-entry `switch` of calls). The target has the same dead `lui; addiu; lhu $v0, 0x0($v0)` of D_80134840 between the
first global's load and its compare, with the prologue's `sw $ra` scheduled inside it. The read is the body's first
statement, ahead of the `if`, not after an assignment: `(void)*(vu16 *)D_80134840;` (with `extern u8 D_80134840[];`,
the neighbours' spelling) on the plain saved best was 460 -> 0. On the saved best with its search scaffolding
(`__repair_literal` local, `do { } while (0)` fence) the read alone gives 420 -> 120, and decomprepair 0.6.716's
`explicit_loop_backedge` then reaches 0 in one step. The read is the only step the library lacks (same repair request).

Third case (same game, same profile): a 230-instruction menu list cursor handler. The dead `lhu $v0, 0x0($v0)` of
D_80134840 sits in the delay slot of the first `if`'s `bnez` (`lbu` of the table entry, `lui; addiu` of D_80134840,
`bnez`, `lhu`), so it runs on both paths. The read is the third statement, after two byte stores and before the `if`:
`D_800E217E = 0; D_800E217D = 0; *(volatile u16 *)&D_80134840; if (menuItemTable[..] == 0) ...`. Placed after the
`if`'s opening line it scores 315; after the `if` block, 485. The header does not declare D_80134840, so the candidate
also needs `extern u16 D_80134840;`. On the saved best (420) the read alone gave 0. The best's phantom `long long` was not
needed, and of its double `do { } while (0)` fence around `padIndex * 0x30` one level was enough. With no fence the
score was 205 (an extra `move $a1, $v1` copy in a delay slot), and decomprepair 0.6.716's `record_slot_table` reached 0
from there in one step. The read is again the only step the library lacks (same repair request, third case).

Controlled evidence: three functions. A KMC menu handler whose target has an unused `lhu` of a hardware-shadow global right
after the pad read needs the discarded `*(volatile u16 *)&G;` statement. A constant left in `$a0` by a branch's delay
slot before a `jal` whose own slot is a `nop` belongs to the join, not to the call.
