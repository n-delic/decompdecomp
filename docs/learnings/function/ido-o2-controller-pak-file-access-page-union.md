---
title: IDO -O2 a frame halfword read whole and byte by byte is a page number union, in libultra's controller pak file access
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's file read/write on a controller pak (220 instructions, frame 0x170) in an N64 puzzle game whose default profile is
`-O1 -mips1`. m2c's draft scored 4459 under the profile above, a cleaner earlier attempt 1943. What gives the routine away: five
argument guards that return 5, a check that returns 2, a 32-byte directory entry read to the stack, `sra 5` block counts, and a
loop that calls the controller RAM read or write by a flag. The same frame halfword is read three ways:

```
lhu $t7, 0x152($sp); lbu $t9, 0x152($sp); lbu $t1, 0x153($sp)      range test, then a copy: sh $t7, 0x48($sp)
lbu $t9, 0x48($sp); lbu $t1, 0x49($sp); sll $t2, $t1, 3            bank byte, page byte * 8
```

m2c has no name for the low byte (`unksp49`), and `(u8) sp48` is the low byte where the target reads the high one: both sources
were a wrong program, whatever they scored.

The source change, and the measured result before and after (scores, the judge used):

Written from the SDK's shape (typed records, `union { struct { u8 bank; u8 page; } b; u16 ipage; }`, real prototypes, locals in the
SDK's order: result, directory entry, inode table, page, three words, the bank byte), judged with `fast_judge.py`: 50 at the
first try, and 0 with the bank comparison the other way round, `pfs->activebank != page.b.bank`. The app's trial was exact and was applied
with `suggest`, so this function's profile is now `-O2 -mips2`.

The same match as edits of the 1943 attempt, each one a rule of decomp-repair #4415 (rules only, nothing compiled):

- the block number computed once into a `u16` local before the `if` that picks read or write
  (`both_arms_masked_argument_u16_local`): 1943 -> 1380
- the halfword and its copy as the union (`range_tested_halfword_byte_pair`): 312
- `u16` and `u8` prototypes for the three controller pak helpers, the `& 0xFFFF` dropped (`controller_pak_access_prototypes`): 37.
  The parameter's width gives `andi $t3, $a2, 0xFFFF; move $a2, $t3` and `lbu $t9; ...; move $a1, $t9`.
- the flag parameter compared directly, not through m2c's `sp34 = arg2` (`tested_parameter_spill_copy_drop`): 25. The `sw $s0, 0x34($sp)`
  is uopt's own spill.
- the result declared above the record and the byte after the three word locals (`frame_byte_local_after_word_locals`): 0. The hole
  between 0x48 and 0x3B is three words that live in registers.

Failed experiments that would otherwise be repeated:

- The exact source under the default `-O1 -mips1`: 24552.
- From the 1943 attempt, each of these alone changed nothing: the prototypes, the comparison's operand order, the counter steps after the
  error check. The parameter copy dropped alone was 1977, the declarations alone 1986.
- Leaving one of the needed edits out of the finished source costs 25 (declarations), 37 (parameter copy), 235 (`u8` prototype), 275 (`u16`
  prototypes), 1068 (union) or 1590 (block number local).
- The operand order that cost 50 in the SDK-shaped source did not matter in the edited attempt once the `u8` prototype was there (0 both ways).

What is controlled evidence and what is one function:

The scores are controlled edits on this one function. Why the comparison's operand order matters in one source and not in the
other was not looked into (the edited attempt reads the byte through a cast pointer, the other through a record member).
