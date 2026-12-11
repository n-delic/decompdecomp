---
title: IDO 7.1 NCC mangled .mdebug entries duplicated unmangled .symtab entries in _single_definition
kind: finding
compiler: ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712
evidence: verified
date: 2026-12-11
---

What the function (or case) looked like and the exact compiler and flags:

A 39-instruction N64 float function (`K - K * *p + 3.5f` after a call with three out-parameters),
built in C++ with `ido-7.1-ncc -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul -woff 649,838,712`.
Under the project's default `ido-7.1` (C `cfe`), the saved C scored 5 (`mul.s $f8, $f0, $f6` vs
`mul.s $f8, $f6, $f0`). Under `ido-7.1-ncc` (`edgcpfe`), `compiler_experiments` confirmed it was
EXACT (score 0), but `suggest(function=..., trial_id=...)` refused to apply the function-only bundle
with `"Automatic bundle recheck did not compile as one function. Additional function definitions
remain; a separately verified compiler context is required."`

The source change, and the measured result before and after (scores, the judge used):

- Root cause: `ido-7.1-ncc` emits the C++-mangled symbol (e.g. `func_802DA3D0__FifT2`) in both
  `.symtab` and `.mdebug`. `_single_definition()` calls `elfobj.unmangle()`, which rewrites `.strtab`
  so `.symtab` has `func_802DA3D0` at `(4, 0, 156)`, while `.mdebug` retains `func_802DA3D0__FifT2`
  at the same `(4, 0, 156)`. `_read_function_symbols()` merged `{**metadata_functions(elf), **out}`
  by name only, producing two entries for one body and making `_single_definition()` return `False`.
- Workaround on the live app (before the fix): wrapping the C++ source in
  `#ifdef __cplusplus extern "C" { #endif ... #ifdef __cplusplus } #endif` suppressed mangling in
  both `.symtab` and `.mdebug`, allowing `suggest()` to apply `ido-7.1-ncc` and record score 0
  (5 -> 0, app judge).
- App fix: `_read_function_symbols()` in `src/decompnet/elfobj.py` now drops `.mdebug` entries whose
  `(section, offset, size)` span is already represented in `.symtab`, while still keeping distinct
  hidden `static` functions at other spans. Plain (non-`extern "C"`) `ido-7.1-ncc` sources now pass
  `_single_definition()` directly.

Failed experiments that would otherwise be repeated:

- Calling `suggest()` on plain (non-`extern "C"`) `ido-7.1-ncc` source failed identically across 8
  prior attempts before the `.mdebug` duplication was diagnosed.

What is controlled evidence and what is one function:

The `.mdebug` vs `.symtab` duplication is controlled: tested directly with both a synthetic ELF
(`tests/test_export.py::test_cpp_single_definition_ignores_stale_mangled_mdebug_entry`) and a real
`ido-7.1-ncc` compile (`tests/test_n64_ido71_ncc.py::test_ncc_mangled_single_definition_passes_bundle_recheck`).
