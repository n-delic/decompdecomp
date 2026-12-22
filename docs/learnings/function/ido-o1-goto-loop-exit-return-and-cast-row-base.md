---
title: IDO -O1 a goto loop whose exit is its own return is a do/while with a returning else; a byte-pointer row subscript adds the product first, an element or (&p[0])[i * K] the base first
kind: function
compiler: ido-5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

A 193-instruction N64 menu cursor routine that steps backward over an array of 0x38-byte records (the forward twin right
after it was matched already), IDO 5.3 `-O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul`. The saved best stood at
580: nine instructions (a call, `lw $v0; b`) after the loop's `bgez` where the target has them before the step, and four
`addu $t5, $t4, $s0` for `addu $t5, $s0, $t4`.

The source change, and the measured result before and after (scores, the judge used):

`fast_judge.py`; the exact source also by the app's `compile_and_diff`:

| Source | Score |
| --- | --- |
| saved best | 580 |
| the loop as `do { } while` with a returning `else` | 20 |
| the rows as record elements, alone | 560 |
| both | 0 |

- **The loop.** `if (i >= 0) { loop: ..; if (c) { ..; i -= 1; if (i < 0) { return e; } goto loop; } f(); return i; } return;`
  is `if (i >= 0) { do { ..; if (c) { .. } else { f(); return i; } i -= 1; } while (i >= 0); } return e;`. The leaving arm
  stands before the step, and `return e;` is written once.
- **The rows.** `*(u16 *) (((char *) (&p[i * 0x38])) + 0x24)` on a `register u8 *p` adds the product first in the loads. The base
  comes first for `p[i].flags` on a record pointer, `((u8 (*)[0x38]) p)[i][0x24]`, `((u8 *) p)[i * 0x38]` (a cast to its own type)
  and `(&p[0])[i * 0x38]`: all four 20 -> 0. The stores had the base first in every spelling.

decomp-repair does both: `goto_loop_else_return_do_while` (second site) and `char_cast_row_subscript_base_first` take the
saved best 580 -> 20 -> 0.

Failed experiments that would otherwise be repeated:

- Only rewriting the exit (`if (i < 0) return e; goto loop;`, `while (i >= 0) goto loop;`) with the leaving call still after the
  loop: 1100 (earlier agents' notes). The `else` has to come with it.
- The first loop written plainly as `do { if (..) { four stores } } while ((p[++i].flags & 0x8000) != 0x8000);` on top of the exact
  source: 845, temporaries one round off. The match keeps the search's `goto` loop with a `do { } while (0)` around
  the loop and one around the four stores.
- `prove_chain.py --families all` had no step from 580 (496 children) or 20 (544), nor had a newer library's `propose`.

What is controlled evidence and what is one function:

One function, verified by the app's judge; one edit at a time on the same compiler and flags. Why the subscript's base
decides the order is not known; only the output was seen.
