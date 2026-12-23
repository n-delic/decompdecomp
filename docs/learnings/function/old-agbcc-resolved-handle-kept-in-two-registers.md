---
title: old agbcc resolved handle kept in two registers
kind: function
compiler: old_agbcc -mthumb-interwork -O2 -fno-cse-skip-blocks
evidence: observation
date: 2026-12-23
---

A 58-instruction GBA sprite-state callback resolves a 16-bit heap handle (`p = *slot; if (p) p = *(u16 *)p + base;`),
updates two animation records and sets a flag in the resolved entry. The target reads the entry through one register
and sets the flag through a second copy of it (`adds r5, r4, #0` right after the resolve), loading the offset into the
handle's own register. Compiler: old_agbcc `-mthumb-interwork -O2 -fno-cse-skip-blocks` (under plain `-O2` the same
source scores 690).

Source changes, judged by the app's judge-worker:
- The entry resolved in a `u32` local with a dead `if (p & 0x10000) base = 0;` between the load and the add (without
  it combine loads the offset into a third register: 10).
- The object pointer assigned from that local; the first member read through the `u32`, the flag store through the
  pointer. With one variable for both the copy disappears (690).
- One-shot loops (`do { } while (0)`, four deep) around the read through the first argument, or around the two final
  callback statements, for register weight (without: 60, the argument and the entry swap registers).
- From the saved best (480) the library's families reach 0 with decomp-repair `resolve_entry_call_word_handle_copy`
  under this profile.

Failed: copying a pointer inside one variable, two `resolve` calls, `-fno-expensive-optimizations`,
`-fno-rerun-cse-after-loop` (each near but never exact).

One function; the profile matches a neighbouring function's (same handle shape). Not a controlled test.
