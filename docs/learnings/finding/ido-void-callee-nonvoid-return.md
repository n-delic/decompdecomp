---
title: IDO 7.1 void callee prototype leaves $v0 free for post-call multi-use constants (void * shifts them to $v1/$a0)
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-14
---

What the function (or case) looked like and the exact compiler and flags:

- `aero-fighters-assaul` `func_8029C0AC` (47 instructions, C++ constructor with `SystemHeap_Malloc`, vtable store, three `SystemHeap_RunBlockFunc8` calls, and seven trailing byte/word constant stores).
- Compiler: `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
- After the third `SystemHeap_RunBlockFunc8` call, the target materializes two multi-use byte constants (`0xFF` stored to `+0x14E8`/`+0x14FC`, `0x37` stored to `+0x14E9`/`+0x14FD`) into `$v1` and `$a0`, skipping `$v0`.
- On the plain source (`plain.c`, `void SystemHeap_RunBlockFunc8(...)`, score 30), IDO allocated `0xFF` to `$v0` and `0x37` to `$v1` (6 regalloc rows).
- On the saved best (`best.c`, score 15), an earlier search had wrapped the first half of the body and the first `0xFF` store in `do { ... } while (0);`, which swapped the two constants so `0xFF` landed in `$v1` and `0x37` in `$v0` (3 regalloc rows).

The source change, and the measured result before and after (scores, the judge used):

- Hypothesis (IDO 7.1 has no public compiler source): when the preceding callee is declared `void`, IDO's `uopt` treats `$v0` as free immediately after the call and assigns post-call multi-use constants starting at `$v0`, `$v1`. When the callee is declared to return a word/pointer (`void *SystemHeap_RunBlockFunc8(...)`, matching its actual definition), `$v0` is treated as defined by the call, shifting post-call multi-use constants up by one register (`$v0 -> $v1`, `$v1 -> $a0`).
- Measured with `fast_judge.py` and confirmed with `compile_and_diff` (`ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):
  - Saved best (`best.c`, with `do { ... } while (0);` and `void SystemHeap_RunBlockFunc8`): **15** (3 regalloc rows: `$a0` vs `$v0` for `0x37`).
  - `best.c` with `void *SystemHeap_RunBlockFunc8` (keeping `do { ... } while (0);`): **15** (unchanged — the fence masks the return-type effect).
  - Unfenced `plain.c` with `void SystemHeap_RunBlockFunc8`: **30** (6 regalloc rows: `$v1`/`$a0` vs `$v0`/`$v1`).
  - Unfenced `plain.c` with `void *SystemHeap_RunBlockFunc8`: **0** (byte-identical, 47/47 instructions).
- Implemented in `decomp-repair` as the Rust-only family `void_callee_nonvoid_return` (emits both the standalone `void -> void *` prototype flip and the combined unfenced + prototype-flip child).

Failed experiments that would otherwise be repeated:

- Switching compilers (`ido-7.1-ncc`, `ido-5.3`) on `plain.c` with `void SystemHeap_RunBlockFunc8`: all scored **30** with the exact same `$v0`/`$v1` vs `$v1`/`$a0` diff.
- Changing `void SystemHeap_RunBlockFunc8` -> `void *` on `best.c` without stripping the `do { ... } while (0);` fence: stayed **15**.
- Interleaving the `0xFF`/`0x37` stores, chained assignments, `const` locals, early `return NULL`, or struct field access on multiline source: **90–835**.

What is controlled evidence and what is one function:

- Controlled single-variable comparison on `func_8029C0AC` (`plain.c` `void` -> `void *`: 30 -> 0; `best.c` unfence + `void *`: 15 -> 0). Single function observation; the mechanism is the exact converse of `discarded_result_void` and `ido-void-call-comma-deref-base.md`.
