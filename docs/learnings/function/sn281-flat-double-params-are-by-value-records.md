---
title: Flat f64 parameters after an unused word are two by-value records (SN GCC 2.8.1)
kind: function
compiler: sn-n64-281 -G0 -mips3 -O2 -mgas -meb -mcpu=VR4300 -mhard-float -mfp32
evidence: verified
date: 2026-12-14
families: flat_double_params_struct_by_value
---

What the function (or case) looked like and the exact compiler and flags:

A 38-instruction leaf in a bowling game: the cross product of two `Vec3d` (three `f64`) written to `*out`. m2c and
the saved best read it as `Vec3d *f(Vec3d *out, s32 arg1, f64 X, f64 A, f64 B, f64 C, f64 D, f64 E)`. The target's
first double arrives in `$a2`/`$a3`, is stored with two `sw` at `0x20($sp)` (the caller's home slot, frame 0x18) and
reloaded with `ldc1`; under scalar parameters SN GCC gives it a frame slot of its own (frame 0x20) and a `mov.d`.
The function's saved profile was `-mfp64`; the target uses only even float registers.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py` (the app's judge-worker):
- saved best, `-mfp64`: 614 (frame 0x20, the x component stored late).
- `Vec3d *f(Vec3d *out, Vec3d a, Vec3d b)` with `a.y * b.z - a.z * b.y` etc., `-mfp64`: 80 (registers only).
- the same, `-mfp32`: 0. Recorded through a `compiler_experiments` trial plus `suggest`.
- `Vec3d f(Vec3d a, Vec3d b)` (struct return) is also 0 under `-mfp32`.
O32 aligns a record holding a double to 8 bytes, so after one pointer `$a1` is a gap (m2c's unused `arg1`) and the
record starts in `$a2`/`$a3`; a by-value record's register words are homed in the caller's frame, scalars are not.
The decomp-repair family `flat_double_params_struct_by_value` regroups such a run of `f64` parameters into records
of a double-only typedef and drops the unread gap word; its child of the saved best scores 0 under `-mfp32`.

Failed experiments that would otherwise be repeated:

Every library family on the saved best (372 families, 76 children): best 599. KMC 2.7.2 with the scalar signature:
1110. SN `-mfp32` with the scalar signature: 975 (it moves the double through `mtc1` pairs instead of the home slot).

What is controlled evidence and what is one function:

One function. The ABI rule (8-byte alignment of a double record, home slots for record words) is general O32.
