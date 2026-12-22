---
title: a nop between `add.s`/`sub.s` and `mul.s` means `-g`, and the source's line breaks decide where
kind: finding
compiler: KMC GCC 2.7.2 -O2
evidence: verified
date: 2026-12-22
---

What the case looked like: a 22-instruction N64 3D vector cross product under
`gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2`, every instruction right but one missing `nop`: the target has
`mul.s; nop; mul.s; sub.s; nop; mul.s`, ours had no `nop` after the `sub.s`. SN 2.7.2 builds and gcc 2.8.1 did not
give it either.

The rule (read from the pinned `as`, `read_a_source_file`, its disassembly; it isn't in the plain binutils 2.6 files):
KMC's VR4300 multiply workaround is textual. A `mul.s`/`mul.d` gets a `nop` in front when the source line before it
was a `mul` or began in column 0 (a label, a `#` comment, a blank line). A tab-indented instruction clears that
state. cc1 writes column-0 lines inside straight-line code only under `-g`: a `.LN:` label before the first
instruction of each new source line. So under `-g` the line breaks of the C are part of the bytes.

The source change: add `-g` to the function's flags, and put every statement on one physical line except the last
expression statement (the one whose multiply follows the `sub.s`). Measured with the app's judge: `-g` with the
usual layout 100, the layout without `-g` 100, both 0. decomp-repair rule `debug_statement_run_line_join` writes the
layout.

Failed experiments: empty control constructs in C (`switch (0)`, `do { break; } while (0)`, `goto` to the next line,
an unused label address) leave no label in cc1's output; `-g1` writes none either.

Controlled evidence: the assembler's behaviour on hand-written listings. One function: the match. In that game no
matched function had the `mul; sub; nop; mul` shape and 25 open ones did; that they are built the same way is a
hypothesis.
