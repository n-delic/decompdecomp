---
title: IDO -O2 indexed element pointer local inflates frame and exit-guard assignment sink
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: controlled
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:
- 59-instruction N64 sound emitter slot allocator (`func_80301C74`, IDO 7.1 `-O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).
- Saved best (score 475, 98 attempts) carried m2c-derived scaffolding (`sentinel_const0`, `__repair_home3 = &arg3`, `s32 temp_v0`, `void *temp_v1`) that inflated the stack frame to `0x38` vs target `0x28`, had `func_80301C20(s32, u8)` causing `andi $a1, $s0, 0xff` vs target `move $a1, $s0`, and assigned `var_s0` before the early-return priority guard instead of after it.

The source change, and the measured result before and after (scores, the judge used):
- All measurements used `fast_judge.py` (exact IDO 7.1 `-O2 -mips2 -G 0` judge) and confirmed via the live app MCP judge (`setup.py try`):
  - Saved best: `475` (frame `0x38`, `andi $a1, $s0, 0xff`, `lui`/`andi` order).
  - Clean typed struct array indexing (`arg0->slots[var_s0].mX`) with `u8 func_80201388(void)`, `void func_80301C20(s32, s32)`, `u8 var_s0`, no `temp_v1` local (`t9.c`): `460` (only 4 rows differ: `andi $s0`/`lui $a0` order and `bnel $at, $zero, 0x78; move $a0, $s1` vs target `bnez $at, 0x74; nop`).
  - Sinking `var_s0 = arg0->m2020;` past the early-return guard `if (arg0->slots[arg0->m2020].m18 >= arg3) { debugPrintf(...); return 0; }` (`t9a.c`, already offered by `exit_guard_assignment_sink`): `460 -> 0` (byte-identical).
- Controlled ablations on the exact match (`t9a.c`):
  - Keeping a `Slot *temp_v1; temp_v1 = &arg0->slots[var_s0];` pointer local (`t9a_tempv1.c`): `0 -> 12` (12 stack-offset rows: frame `0x30` vs `0x28`, spill `sw $v1, 0x24($sp)` vs `0x20($sp)`). Automated as `decomp-repair` Rust-only family `indexed_element_pointer_inline` (PR RetroReversing/decomp-repair#3792), verified `12 -> 0` via `decomprepair run` + `fast_judge.py`.
  - Keeping `void func_80301C20(s32, u8);` (`t9a_u8.c`): `0 -> 200` (`andi $a1, $s0, 0xff` vs `move $a1, $s0`; already covered by `callee_prototype_repairs` `callee_parameter_width`).

Failed experiments that would otherwise be repeated:
- Writing raw pointer arithmetic `((Rec_v1 *)((void *)(arg0 + (var_s0 << 5))))->m0` without a struct array (`t9a_inline_raw.c`): `2083` (spills `var_s0` to `0x2f($sp)` and loses `$s0` allocation).
- Using `if (m18 < arg3) { var_s0 = arg0->m2020; } else { debugPrintf(...); return 0; }` (`t9b.c`): `420` (emits `beqz` + `b` instead of `bnez $at; nop`).
- Using `arg0->slots[var_s0]` inside the priority guard (`t9c.c`): `2280` (forces `var_s0` spill to `0x27($sp)`).
- Trying `-mips1`, `-O1`, `-O3`, or `ido-5.3`: `-mips1` adds a `nop` after `lwc1`, `-O1` scores `4992`, `-O3` and `ido-5.3` match `-O2` behavior.

What is controlled evidence and what is one function:
- Controlled on `func_80301C74`: single-change ablations isolate the `Slot *temp_v1 = &arg0->slots[var_s0]` 8-byte frame penalty (`0 <-> 12`), the `u8` callee parameter mask (`0 <-> 200`), and the pre-guard vs post-guard `var_s0` assignment (`0 <-> 460`, including `bnel` vs `bnez; nop`).
- General mechanism (`indexed_element_pointer_inline`): under IDO 7.1 `-O2`, every declared pointer local reserves a stack slot even when uopt spills the CSE'd element address across a call; inlining `p = &base[idx]` into direct `base[idx].field` accesses eliminates the extra 8 bytes of frame.
