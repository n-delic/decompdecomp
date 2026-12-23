---
title: a header word read as a member, and the data cursor set inside the count guard
kind: function
compiler: KMC GCC 2.7.2 -O2 -g
evidence: verified
date: 2026-12-23
---

A 184-instruction demo-file loader (`-G0 -mips3 -mgp32 -mfp32 -O2 -g`): a `switch` of calls loads a file, its first word
is a record count, and the records follow. The target keeps the file pointer in `$a1`, loads the count into `$v1`
before the `sw` of the previous global, and computes the cursor (`addiu $s2, $a1, 4`) in the slot of the `beqz` that
tests the count.

With `n = *file; cursor = file + 1; if (n != 0)`: 225. Both changes together, `n = file->count` and `cursor = file + 1`
as the first statement inside the guard: 0 (judge `fast_judge`, then accepted by the app).

Failed on the way: the member read alone, 3915 (the pointer takes `$v0`, so the switch's calls have no
`move $a1, $v0` left to share and are no longer cross-jumped); the cursor moved alone, still 225.

decomp-repair rule `header_word_member_read_cursor_into_guard`.
