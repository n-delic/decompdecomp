---
title: A parameter stepped in place keeps addiu -1 before each store (KMC GCC 2.7.2)
kind: finding
compiler: gcc-2.7.2-kmc -G0 -mips3 -mgp32 -mfp32 -O2
evidence: verified
date: 2026-12-23
---

A 64-instruction N64 leaf that writes hex digits backwards into a caller's buffer, `gcc-2.7.2-kmc -G0 -mips3 -mgp32
-mfp32 -O2` (`-g` changes nothing). The target has `addiu $v0, $a1, 0xA` and then `addiu $v0, $v0, -1; sb x, 0($v0)`
per character.

The source change: `u8 *p = buf + 10; ... *--p = c;` (3015) to `buf += 10; ... *--buf = c;` with `return buf` (0, the
app's judge). cse knows the local cursor as `buf` plus a constant while `buf` is unchanged and folds every step into an
offset (`sb x, 9($a1)`); overwriting the parameter leaves no such base. On the saved best, which returned nothing, the
change alone went from 2865 to 820.

Failed, all with the same folded offsets: a `do {} while (0)` per digit, `p--;` as its own statement, a `volatile`
pointee, a static inline writer, `p = buf; ` after `buf += 10` (the copy keeps the equivalence), `-fforce-addr`, `-O1`.

One function; the rule is decomp-repair's `cursor_parameter_walked_in_place`.
