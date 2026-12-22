---
title: A volume copy carried in the dead parameter, and float conversions staged in their own variables (KMC GCC 2.7.2)
kind: function
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: observation
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

An N64 sound-effect setter of 142 instructions (`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, the project's profile): a
16-slot loop that stops every voice playing the effect, then a pitch `p = (((f32) (pitch & 0xFFFF) - 512.0f) * (1/512)) + 1.0f`
and a volume `v = ((f32) G / 40.0f) * (f32) (vol & 0xFFFF)` (`G` a signed byte global), the volume truncated to an
unsigned int, kept as a halfword and passed to the sequencer calls. The saved best was 130 with register rows only:
the volume parameter, the masked effect id and the halfword copy in the wrong saved registers, and the float
temporaries of the two scales one register round (`$f2`/`$f4`/`$f6` where the target has `$f4`/`$f2`/`$f4`, and the
pitch's conversion in a scratch register where the target converts straight into `$f20`).

The source change, and the measured result before and after (scores, the judge used):

Each step judged with the app's judge-worker (`fast_judge.py`), the last one recorded by the app as matched:
1. The halfword copy (a search-made `s16 __repair_var_a1_s16;`) is the volume parameter itself: `s16 vol` in the
   signature, `vol = truncated;` after its last read, and `vol` at the two uses. Target: the parameter's `$s2` is
   reused for the copy (`addu $s2, $a1, $zero` in a branch slot). 130 -> 120.
2. m2c's `goto` loop as `do { } while (n < 0x10);`: flow.c weights the parameter's compare in the loop by its depth
   only in a real loop, and that lifts the effect id (0.12) over the masked id (0.15 before), giving the target's
   `$s3`/`$s4`. 120 -> 60 (decomp-repair `goto_backward_loop` does it).
3. The pitch's conversion staged in its variable, `p = (f32) (pitch & 0xFFFF); p = ((p - 512.0f) * K) + 1.0f;`:
   the conversion is then a set of the user variable and goes straight into `$f20`. 60 -> 55.
4. The volume written one statement per operation, `v = (f32) G; v /= 40.0f; v *= (f32) (vol & 0xFFFF);`. 55 -> 0.

Why 4 works (read from the `-dl -dg` dumps with `passes.py`): as one expression, the conversion and the quotient are
block-local quantities that local-alloc ties together and colours before the 512.0f constant's chain (priority
about 1.6 against 1.0), so the quotient takes `$f2` and the constant `$f4`. Written into the variable, the conversion
and the quotient are sets of a global pseudo that global.c colours after local-alloc, so the 512.0f chain keeps `$f2`
and the quotient, whose life now conflicts with `$f0` and `$f2`, takes `$f4`. Library: rule
`float_scale_dividend_in_place` (decomp-repair #4078) offers 3 and 4 as one child.

Failed experiments that would otherwise be repeated:

- The parameter reused at its own width for the truncation itself (`vol = (u32) v;`, no separate `var_a1`): 310;
  the call argument keeps a pseudo of its own in `$a1` that is copied into the parameter.
- `u16 vol` with `(s16) vol` at the uses: 120, the same as `s16 vol`.
- Step 4 as `v = (f32) G; v = (v / 40.0f) * x;`: 135; as `v = (f32) G / 40.0f; v *= x;`: 140. Each operation needs its
  own statement.
- Step 3 fully split (`p -= 512.0f; p *= K; p += 1.0f;`) with step 4: 315; and the pitch statement after the volume
  statements: 155. The pitch arithmetic stays one statement, after the conversion, before the volume.
- Step 4 without step 3: 275; step 3 without step 4: 55 (each alone on the saved best: 345 and 125).
- Grids over operand order and statement order of the two scales as expressions (16 and 12 candidates): nothing
  under 55; the last 12 compiled to identical instructions.

What is controlled evidence and what is one function:

One function. The register reasons in step 2 and step 4 are read from this function's allocation dumps, not from a
reduced test program; the rule's two sites were checked to make no child on the matched source.
