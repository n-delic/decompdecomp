---
title: an audio DMA callback is the SDK sample's source, exact as published under SN build 0006
kind: function
compiler: sn-n64-272-0006 (SN GCC 2.7.2) -G0 -mips3 -O2 -mgas -meb -mhard-float
evidence: verified
date: 2026-12-21
---

What the function (or case) looked like and the exact compiler and flags:

A 120-instruction N64 function returned as a callback by a small "initialise the list" function: it walks a list of
buffers for one that covers `addr .. addr + len`, else takes one off a free list, links it in, starts a 0x200-byte
`osPiStartDma` and returns `osVirtualToPhysical(ptr) + (addr & 1)`. That is `dmaCallBack` of the audio manager in the
N64 SDK's sample programs (its neighbours are `dmaNew` and `clearAudioDMA`), here with a debug check on the message
count before and after the DMA. The saved best was m2c's shape tuned under build 0004: 1125, and 1045 under 0006.

The source change, and the measured result before and after (scores, the judge used):

Written again from the sample's structure (a `DMABuffer` of next, prev, startAddr, lastFrame, ptr; a state of
initialized, firstUsed, firstFree) it was 0 at the first compile under 0006, and 820 under 0004. From the saved best,
under 0006 with the app's judge, the edits that carry it:

| edit | score |
|---|---|
| saved best | 1045 |
| `else if (state.firstUsed) { last = state.firstUsed; .. } else { .. }`, not `last = ..; if (last == NULL)` | 765 |
| the same with the stores in the sample's order (`firstUsed` first in both arms) | 715 |
| + the message index stepped in the argument, `&mesg[count++]`, and the buffer passed as the local that holds it | 140 |
| + the buffer read right after the count check, before the odd-byte arithmetic | 30 |
| + `delta = addr & 1;` right before `addr -= delta;`, and one `freeBuffer` for both returns | 0 |

- The field tested by itself is a value of its own: `lw $a1; beqz $a1; move $s1, $a1`. Loaded into the local first, it is
  `lw $s1; bnel $s1`.
- `count++` in the argument loads the counter once and stores it before the `jal`; `count += 1;` after the call has to
  load it again.
- The last two edits are 45 each alone and 0 together: they swap `$s1` (the buffer) and `$s4` (the odd bit). Hypothesis:
  the shared `freeBuffer` has more references and the mask a shorter life, so the buffer is allocated first.

decomp-repair rules: `else_load_tested_in_guard`, `call_argument_global_postinc`, `mask_at_use_shared_call_local`; with
`typed_member_slide` and `store_pair_move` they go from the saved best to 0 (the last step needs `--combine`).

Failed experiments that would otherwise be repeated:

- The same edits under 0004 look like dead ends: the counter step takes 1125 to 1610, and the finished source is 820.
- The tail test with the null arm first (`if (state.firstUsed == NULL)`): 1025 to 1135 alone, 310 to 420 with every other
  edit in place. Earlier attempts tested the field only this way round.
- The counter step without the local for the buffer's address: 420 with every other edit in place.

What is controlled evidence and what is one function:

One function. Each row was judged separately, and the combinations with and without each edit.
