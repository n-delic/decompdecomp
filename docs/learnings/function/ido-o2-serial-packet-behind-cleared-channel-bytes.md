---
title: IDO -O2 four zero bytes stored through two symbols before an unaligned record copy are a cursor clearing loop
kind: function
compiler: ido-5.3 -O2 -mips2 -G 0 -non_shared -Xcpluscomm -Wab,-r4300_mul
evidence: verified
date: 2026-12-22
---

What the function (or case) looked like and the exact compiler and flags:

libultra's EEPROM read-packet builder (35 instructions) in an N64 puzzle game whose default profile is `-O1 -mips1`. After
50 attempts the saved best was 3906 under that default. The target fills a small record on the stack, clears four bytes of a
global buffer and copies the record in behind them:

```
lui $at, %hi(G); lui $v0, %hi(G+1); addiu $v0, $v0, %lo(G+1)
sb  $zero, %lo(G)($at); sb $zero, 2($v0); sb $zero, 1($v0); sb $zero, ($v0)
lw  $at, ($t1); addiu $v0, $v0, 0xF; swl $at, -0xC($v0); swr $at, -9($v0); lw $t3, 4($t1); swl $t3, -8($v0); ...
```

- `G+1` has a symbol of its own, but it is the same buffer. IDO `-O2` unrolled `for (i = 0; i < 4; i++) *ptr++ = 0;`.
- `lwl`/`swl` pairs are a whole-record copy through a `u8 *` cursor, so the record holds bytes.
- `swl $t3` straight after `lw $t3` means `-mips2`: `-mips1` code puts a `nop` there.

The source change, and the measured result before and after (scores, the judge used):

The SDK's shape, exact at the first try:

```c
u8 *ptr;            /* declared before the record: the record's home follows it */
Packet packet;
s32 i;

ptr = (u8 *) &G;
G.status = 1;
packet.txsize = 2; packet.rxsize = 8; packet.cmd = 4; packet.address = address;   /* u8 address; one per line */
for (i = 0; i < 4; i++) { *ptr++ = 0; }
*(Packet *) ptr = packet;
ptr += sizeof(Packet);
ptr[0] = 0xFE;
```

From the saved best, judged with `fast_judge.py` under the profile above: 4190. The cursor and loop, declared before the
record: 425. The one-byte record parameter as `u8`: 42. The header bytes stored in field order: 0. The app's trial was exact
and was applied with `suggest`, so this function's profile is now `-O2 -mips2`.

The write-packet sibling (43 instructions) is 0 in the same shape with `packet.data[i] = *buffer++;` in a loop of eight before the
clearing loop.

decomp-repair #4270: `serial_packet_draft_record_copy` takes both functions from m2c's draft to 0 in one child;
`cleared_channels_cursor_loop`, then the extended `byte_record_parameter_plain`, then the existing
`member_store_declaration_order` take the saved best to 0.

Failed experiments that would otherwise be repeated:

- The exact source under the default `-O1 -mips1`: 5165, worse than the saved best. Under `-O2 -mips1`: 980.
- `ptr++` in the `for` header instead of the body: 20 (the two `lui`s change places).
- The cursor declared after the record: 5 (the record sits 4 bytes too high). With a pad in its place: 3 to 8.
- An `s8` parameter: 80.
- Write packet: `buffer[i]` instead of `*buffer++`: 198. `ptr` set just before the clearing loop: 35. (The read packet does not mind.)

What is controlled evidence and what is one function:

The scores above are controlled edits on these two functions. That the declaration order sets the record's home was seen
only here and in other IDO entries; why the header step swaps the `lui`s was not looked into.
