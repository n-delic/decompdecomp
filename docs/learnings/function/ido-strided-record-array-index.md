---
title: IDO 7.1 -O2 strided record array indexing vs pointer locals
kind: function
compiler: ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: observation
date: 2026-12-18
---

## Case

`aero-fighters-assaul` `func_80212C84` (`_uvSurfGetNorm`, 104 instructions, `ido-7.1 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`).

The function indexes three 16-byte vertex records (`vtx[i0]`, `vtx[i1]`, `vtx[i2]`), computes two 3-float edge vectors `v1[3]` and `v2[3]` relative to `vtx[i0]`, calls `func_80234C78(out, v1, v2)` (cross product), and if `func_80234D30(out, out) == 0` logs five diagnostic messages dumping `i0/i1/i2` and the three vertices' `s16` coordinates.

The saved best (score 209) had m2c's strided pointer temps (`temp_v1`, `sp28`, `temp_s0`, `temp_s1`), `arg0_in`/`arg0` copy-and-zero scaffolding, `do { ... } while (0);` fences, and a mis-decompiled 2-argument call `func_80234C78(temp_fa0, arg4)` that left `sp44[3]` and `sp38[3]` written but never passed.

## Source change and measured result

- Typing `arg0` as a 16-byte record pointer (`VtxRec *vtx`), indexing `vtx[i0]`, `vtx[i1]`, `vtx[i2]` directly without pointer locals, caching `vtx[i0]`'s three `s16` coords in `f32` locals (`x0`, `y0`, `z0`), fixing `func_80234C78(out, v1, v2)`, and removing all `do { } while (0);` fences: **209 -> 0** (byte-identical, confirmed via `fast_judge.py` and `setup.py try`).
- Automated in Rust-only `decomp-repair` family `ido_strided_record_array_index` (`RetroReversing/decomp-repair#3628`): running `decomprepair run ido_strided_record_array_index` on the starting `best.c` produces a child that scores **209 -> 0** in one step.

## Failed experiments

- Fixing `func_80234C78(arg4, sp44, sp38)` in `best.c` while keeping the `do { } while (0);` fences and `sp28`/`arg0` scaffolding: **209 -> 22** (frame `0x60` vs target `0x50`).
- Clean C with explicit pointer locals `p0 = &vtx[i0]; p1 = &vtx[i1]; p2 = &vtx[i2];` (even with `x0/y0/z0` cached): **980** (IDO allocates `$s0`, `$s1`, `$s2` and spills `$a0`, producing a `0x68` frame instead of `0x50` with `$v1` spilled to `0x28($sp)`).
- Clean C with direct `vtx[i0]` indexing but without caching `x0/y0/z0` in `f32` locals: **3585** (IDO reloads and converts `vtx[i0].ob[0..2]` twice).

## Scope

One-function observation on `func_80212C84` (`ido-7.1 -O2`); `ido_strided_record_array_index` generalizes the strided-pointer-to-record-array folding, fence stripping, and unreferenced local-array call-argument repair for MIPS IDO functions.
