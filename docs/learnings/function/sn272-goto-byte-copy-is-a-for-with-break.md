---
title: a goto loop that copies bytes through a call until a zero is a for with a break, the byte read twice
kind: function
compiler: SN GCC 2.7.2 (sn-n64-272-0004), -G0 -mips3 -O2 -mgas
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags: a 48-instruction N64 file-name formatter: a loop maps up to
16 bytes through a call into a stack buffer until a zero byte, then adds an extension and prints the buffer. SN GCC 2.7.2
(`sn-n64-272-0004`, byte-identical under `-0006` too), `-G0 -mips3 -O2 -mgas`. The target's loop starts `lbu $v0, 0($s0); beqz $v0;
move $a0, $v0`, then `addiu $s0; jal; addiu $s2`; the saved best (225) had `lbu $a0; beqz $a0; nop` and the two steps swapped.

The source change, and the measured result before and after (scores, the judge used): m2c's
`i = 0; loop: t = *p; if (t != 0) { i += 1; p += 1; *d = f(t); d += 1; if (i < 16) goto loop; }` written as

```c
for (i = 0; i < 16; i++) {
    if (*p == 0) break;
    *d++ = f(*p++);
}
```

gave 225 -> 5, and `return 0;` for the loop counter that a search had left as the return value gave 5 -> 0 (220 alone). The byte is
read twice in the source; one `lbu` is left and the second read is a copy, the `move $a0, $v0` that fills the branch's slot.
Isolated judge, then the app recorded 0. decomp-repair rules `goto_mapped_copy_for_break`, `return_local_target_zero`.

Failed experiments that would otherwise be repeated (isolated judge, `return 0` in all): the `for` with the byte kept in a temporary
495; the `goto` kept with the byte read twice 80. In a rewrite from scratch with the same tail: the same body as
`do { ... } while (i < 16)` 815, `do`/`while` with a temporary 1045, `while (i < 16 && *p != 0)` with the counter stepped first 10.
None of the 243 children of the library's families improved the saved best.

What is controlled evidence and what is one function: one function, each edit undone alone; which pass makes the copy was not traced.
