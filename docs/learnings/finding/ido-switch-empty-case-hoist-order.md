---
title: IDO 7.1 -O2 empty switch case placement before default controls hoisted constant register order
kind: finding
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-21
families: switch_empty_case_before_default
---

What the function (or case) looked like and the exact compiler and flags:

A 138-instruction N64 controller-pak scanner (`aero-fighters-assaul` `scanControllerPaks`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`) that loops `for (i = 0; i < 4; i++)` over the four controller ports, queries each port, and switches on `osPfsInitPak` (`func_80238F10`) over cases `0`, `1`/`4` (empty `break;`), `10`, `11`, and `default:`. Three loop-invariant constants are hoisted into `$fp`, `$s7`, and `$s6`: `1` (byte store to `u8 gPortRumbleFlags[i]`), `2` (halfword store to `s16 gControllerPakTypes[i]`), and `1` (halfword store to `s16 gControllerPakTypes[i]`).

The source change, and the measured result before and after (scores, the judge used):

Measured with the app's exact judge (`fast_judge.py` and `compile_and_diff`, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`):

- Clean rewrite with true ROM jump-table case numbers (`jtbl_80254354`), `if (repair == 10) { gPortRumbleFlags[i] = 1; ... } else { gControllerPakTypes[i] = 1; }` and `s8 gPortRumbleFlags[]`: **score 945**.
- Moving `break;` into the `else` arm (`if (repair == 10) { gPortRumbleFlags[i] = 1; } else { gControllerPakTypes[i] = 1; break; }` followed by `if (initMotorPak(...) == 0) ...`): **score 425** (exact block layout in `case 10`).
- Typing `gPortRumbleFlags` as `u8[]` (differing signedness from `s16 gControllerPakTypes[]`; `u16 gControllerPakTypes[]` + `s8 gPortRumbleFlags[]` scored identically): **score 50** — splits the constant `1` into two hoisted registers (`$fp` and `$s7`), matching frame `0x60`, stack slot `0x5B($sp)`, and every instruction except the order of the 3 hoisted constants (`$fp=1(s16), $s7=1(u8), $s6=2(s16)` vs target `$fp=1(u8), $s7=2(s16), $s6=1(s16)`).
- **Moving the leading empty `case 1: case 4: break;` arm from before `case 0:` to just before `default:`**: **score 0 (exact match)**, with zero other instruction changes. Implemented as the schema-1 JSON rule `rules/switch_empty_case_before_default.json` in `RetroReversing/decomp-repair#3871`.

Hypothesis (unconfirmed in IDO source): all three hoisted constants have 2 loop uses and equal `uopt` priority; moving the empty `case 1: case 4: break;` arm after `case 11:` shifts the CFG block/expression numbering that breaks ties during `uopt` global colouring.

Failed experiments that would otherwise be repeated:

- `u32 i`, `u32 ret`, or wrapping the body in `if ((type & 4) && (status & 1)) { ... } else { return; }`: all compiled to identical instructions (score 50).
- `do { ... i++; } while (i < 4);`: score 110.
- Both `u16 gControllerPakTypes[]` and `u8 gPortRumbleFlags[]` (same signedness): score 425 (merges the two `1` constants back into one register).
- Reordering non-empty `switch` cases (`case 10, 11, 0` -> 305; `case 11, 10, 0` -> 720): moves case bodies in ROM.
- `ido-5.3 -O2`: score 50 (same swapped hoist order); `ido-7.1-ncc -O2`: score 2826.

What is controlled evidence and what is one function:

Controlled single-edit measurements on one function (`aero-fighters-assaul` `scanControllerPaks`, `ido-7.1 -O2`): each of the three steps (break-in-else 945 -> 425, opposite-signedness array type 425 -> 50, empty `case 1: case 4: break;` moved before `default:` 50 -> 0) was verified in isolation with `fast_judge.py`, and the final 50 -> 0 edit is reproduced byte-for-byte by `rule:switch_empty_case_before_default`.
