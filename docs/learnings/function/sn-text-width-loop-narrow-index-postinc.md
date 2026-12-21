---
title: A string walk whose s16 index is stepped through a temporary is the post-increment inside the read
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

## Symptom

A 24-instruction N64 text-width loop: it walks a `u8` string with an `s16` index and adds each character's glyph width
plus one. The best stood at 120 after 50 attempts under build 0004, and at 40 under build 0006. In the target the loop
copies the index first and steps the copy:

```
move  $v1, $a2          <- ours has none
sll   $v0, $v1, 0x10
sra   $v0, $v0, 0x10
addu  $v0, $a1, $v0
addiu $v1, $v1, 1
move  $a2, $v1
sll   $v1, $v1, 0x10    <- the loop's test, `text[i]`
```

## Source change and measured result

```c
/* 40, build 0006: m2c's temporary, behind the search's fences */
do { { u8 *g; do { g = text; } while (0); p = g + i; } } while (0);
t = i + 1;
i = t;
width += *(u8 *)(font + *p - 0x1F) + 1;       /* } while (text[t] != 0); */

/* 0 */
while (text[i] != 0) {
    width += *(u8 *)(font + text[i++] - 0x1F) + 1;
}
```

Isolated judge, from the saved best (`int` width, fences, temporary):

| edit | build 0004 | build 0006 |
| --- | --- | --- |
| saved best | 120 | 115 |
| `s16` width | 550 | 40 |
| `s16` width, fences opened, temporary kept | 735 | 465 |
| `s16` width, post-increment, fences kept | 1050 | 855 |
| `s16` width, post-increment, fences opened | 595 | **0** |
| `int` width, post-increment, fences opened | 290 | 315 |

The app recorded 0 with the profile of build 0006 set for this function only; its matched caller has the same profile.
The spelling of the read (`text[i++]` in place, or `p = text + i++;` first) and of the loop (`while`, or m2c's `if` around
a `do`) made no difference.

## Why (read from the RTL dump)

The post-increment of a narrow variable first copies the old value to a pseudo of its own (`(set (reg:HI 90)
(reg/v:HI 84))`), steps from that copy, and sign-extends the copy for the address. That copy is the target's `move
$v1,$a2`. With `t = i + 1; i = t;` nothing copies the old value: the address reads the variable itself.

The symptom to look for: a `move` of the index at the top of a loop, the step and the sign extension both reading the
copy, and a second `move` back into the index.

## Failed experiments

- `i++;` as a statement of its own after the read: compiles exactly as m2c's temporary (465).
- `width = i = 0;` with an `s32` width: 315.
- `font` typed `u8 *` and read as `font[text[i++] - 0x1F]`: 5, the operands of one `addu` swapped. An `s32` font (its
  caller passes one) or a struct with the width table as a member gives the target's order.
- The caller itself matches with the temporary (`next = i + 1; i = next;`) under the same build, so the form is chosen per
  loop, not per file.

## Automation and scope

decomp-repair family `index_step_temp_postinc` folds the step into the statement that read the index, on the source as it
is and on its plain form (fences opened) in one child: 40 -> 0. No registered family made the edit: all 198 children
the library offered for the 40 left it there or made it worse. The width's type was already found by
`result_local_narrow_return` (115 -> 40). Evidence is one function.
