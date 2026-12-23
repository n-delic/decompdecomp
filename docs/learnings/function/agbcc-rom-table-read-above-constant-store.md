---
title: agbcc rom table read above constant store
kind: function
compiler: agbcc old_agbcc -mthumb-interwork -O2
evidence: observation
date: 2026-12-23
---

A GBA object spawner (102 instructions, agbcc `old_agbcc -mthumb-interwork -O2`): walks 256 linked lists, builds a
record per entry, stores a constant in one of its fields and calls the record kind's callback, looked up as
`callbacks[types[obj->type].kind]`. The target loads `types[obj->type].kind` before the constant store
(`ldr r1, [r0]; movs r0, #1; rsbs r0, r0, #0; str r0, [r4]; lsls r0, r1, #3`).

The source change: the inner ROM table read in a local taken before the store, used by both the test and the call
(`kind = types[obj->type].kind; obj->state = -1; if (callbacks[kind].init != 0) callbacks[kind].init(obj, mgr);`).
Judged with the app's judge: the searched best went from 330 to 0 with only that edit, and a typed rewrite without the
local was also 330 and 0 with it. A table reached by a ROM address cannot be changed by the store, so the program is
the same.

Failed experiments that would otherwise be repeated: the local taken after the store stayed at 330; the local used only by
the test (the call reads the table again) was 1720, only by the call 1525. The library's 2522 children from the
searched best found no improvement. In the typed rewrite, the source pointer for the call's second argument also had to
be computed into a local before the destination pointer (315 inline, 60 declared after it); the searched best already
had that order.

Evidence level: one function, controlled before/after with the exact judge. The rule is decomp-repair
`rom_table_read_above_store` (#4870).
