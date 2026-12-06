---
title: m2c cursor misbase and pool constant caps
kind: finding
compiler: SN GCC 2.8.1 (sn-n64-281) -G0 -mips3 -O2 -mfp32
evidence: observation
date: 2026-12-02
---

What the function (or case) looked like and the exact compiler and flags:

A 3,047-instruction N64 object renderer (a long if/else chain on the object's type that sets scale, rotation and
translation, then display-list commands, two vertex loops and a fill rectangle), saved best an m2c draft at 101040
under the function's `-mfp64` profile. The target uses only even float registers: `-mfp32` was 99302 (kept as the
closer attempt through a `compiler_experiments` trial; not applied, it is not exact).

The source change, and the measured result before and after (scores, the judge used, all `-mfp32`, app judge-worker):

- m2c addressed a command's first word through the cursor after writing it back (`G = X + 8; M2C_FIELD(G, s32 *, 8) =
  w0;` stores at X + 16; the target stores `0(X)`). Writing the word at the command's base, ten sites: 99302 -> 94937.
  decomp-repair `cursor_advanced_base_store` reaches nine of them (95077).
- m2c's goto-joined type chain (`goto block_165` and shared `sp38 -= D_80001974` labels) written as the plain
  `else if` chain with each arm's statements copied: 94937 -> 83374. jump2 cross-jumps the identical arm tails back.
- 85 pool floats and 22 pool doubles (`lui $at; lwc1/ldc1 %lo(D)($at)`) written as literals: 83374 -> 69245. The
  library's float_literal_global / double_literal_global combined only the first eight symbols and the app offered
  sixteen; with every symbol the two combined children give 83374 -> 82763 -> 69338.
- m2c's float-to-u32 expansion with the 2**31 constant as a pool symbol, written `(u8) (u32) f`: one site -885; the
  other (inside a loop whose 255.0f and 2**31 the target keeps in `$f22`/`$f20`) was worse written that way.
- `drawModel(NULL, var_a1, ...)` at a `block_262:` join that 20 arms jump to after setting `var_a1`: one call per arm
  (a `switch` with `default: return` for one group, an `else if` chain for the other): 64824 -> 56219.
- `x / (locked ? 74.8f : 1.8f)` held in a local: two arms each with both divisions (the target cross-jumps the tails
  after the per-arm `lh; lui $at; lwc1`): -895. The 8-way render-mode select as an `else if` chain in the target's test
  order: -150. The fill-rectangle block as `GfxCmd` post-increment records with `s32` clamp locals: -1100.

Failed experiments that would otherwise be repeated:

- A local for `sSlotLocked` across the first two tests: no change. Dropping `volatile` from the saved best's `sp128`:
  worse at every stage (99302 -> 99830; 54647 -> 54895).
- The target spills about 16 flags and pointers (`lw $t8/$t9, 0x124..0x170($sp)` reloads); the candidate keeps most
  in saved registers and its frame is 0x198 against 0x1b0. That is most of the remaining register rows; no edit here
  moved it.
- `translation[2] = -z * K;` followed by `translation[2] = -15000.0f;` keeps the first store in the target but not in
  the candidate; unsolved.

What is controlled evidence and what is one function:

One function. The cursor misbase and the pool-constant caps are mechanical and have unit tests in decomp-repair; the
rest is this function's own shape. Best recorded in the app: 55914 (own profile), 54647 under `-mfp32`.
