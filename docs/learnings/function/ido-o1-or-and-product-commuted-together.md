---
title: IDO -O1 register rows only in an audio envelope mixer, a halfword-pair word and a table product each commuted, together
kind: function
compiler: IDO 5.3 -O1 -mips1 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function looked like: a 259-instruction N64 audio routine that builds envelope-mixer commands (libultra's `env.c`
`_pullSubFrame`: it calls its source filter through a pointer, writes two `aSetBuffer` commands, then in an `if` on the
filter's `first` flag computes two volume targets from an `s16` power table, `(volume * table[pan]) >> 15`, calls a rate
helper twice and writes seven more commands). The saved best (325, after several sessions) had every instruction and
stack slot right and 65 register-only rows, starting at the second command's word:

    target                       ours
    addiu $t9, $t6, 0x6c0        addiu $t1, $t6, 0x6c0
    andi $t2, $t9, 0xffff        andi $t0, $t1, 0xffff
    addiu $t1, $t6, 0x800        addiu $t2, $t6, 0x800
    andi $t0, $t1, 0xffff        andi $t4, $t2, 0xffff
    sll $t4, $t2, 0x10           sll $t9, $t0, 0x10
    or $t5, $t0, $t4             or $t5, $t9, $t4

The source change, and the measured result (`fast_judge.py`):

| edit on the saved best | score |
|---|---|
| none | 325 |
| the word `((x + 0x800) & 0xFFFF) \| (((x + 0x6C0) & 0xFFFF) << 16)` written shifted half first | 340 |
| the product `table[pan] * volume` written `volume * table[pan]` | 345 |
| both | 0 |

Both are the order the SDK's source has (`_SHIFTL(l, 16, 16) | _SHIFTL(r, 0, 16)` in `aSetBuffer`; `e->volume * eqpower[e->pan]`).
The function was first matched by writing `env.c` with its command macros and a typed filter record, exact on the
first compile and confirmed by the app's `compile_and_diff`; the table above is that source reduced to the edits that
matter. For code that is recognisably the SDK's, write the SDK's source before tuning registers.

How to read the rows: the target's `or` names the unshifted half first (`$t0`) although the source writes the shifted
half first, and its `multu` names the table element first although the source writes the field first. So the operand
order of the target's instruction is not the source's order here; try the other one, and don't discard an exchange
because it scores worse alone. Temporaries are handed out in rotation through the whole function, so one wrong order
renames every later one.

decomp-repair: the rule `ido_or_and_product_commute` offers both exchanges as one child (and each alone).
`or_operand_commute_pair` exchanges two `|` stores and `commute_factor` one product, so neither had the mixed pair.

Failed experiments that would otherwise be repeated:
- Earlier sessions tried the word's exchange alone (340) and dropped it, permuted the declarations (382 to 457) and
  held the `0x6C0` half in a block-scoped register temporary (the frame grows, 1821).
- No effect on the score, alone or with the two edits: the second table read as `table[128 - pan - 1]` in place of the
  folded symbol `table_end[-pan]`; unsigned casts in the word; the rate word's two halves exchanged.

What is controlled evidence and what is one function: the scores are one function, each edit judged alone and in pairs
and triples. Probes with the same compiler and flags (`compile_snippet.py`) agree on the `|`: with the pointer
reloaded from the stack, `(hi << 16) | lo` gives `or lo, hi` and `lo | (hi << 16)` gives `or hi, lo`; in a leaf that
reads through `$a0` the written order is kept. In the probes the product's instructions were the same in both orders,
so its effect here is on the numbering of the temporaries around it; why is a hypothesis (the order in which the two
operands' temporaries are freed).
