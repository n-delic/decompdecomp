"""Recover closed CPU bodies throughout corroborated loader banks, including quiet gaps.

A loaded bank can also contain assets. Require calls, materialized callbacks,
corroborated callees or contiguous accepted code; unrelated patterns stay raw.
"""
import hashlib
from bisect import bisect_right
from collections import defaultdict

from ...arch.mips import JR_RA, is_frame
from ...arch.mips_code_recovery import MAX_BYTES, called_extent, leaf_extent
from ...arch.mips_gaps import extent
from ...arch.mips_references import references
from . import sdk_linked


def _called_trapping_frame(image, start, end, vram, table_ranges):
    """Validate a directly called assembly body whose stack adjustment traps on overflow.

    A game's exception-vector installer uses ADDI for both stack adjustments;
    the ordinary C-shaped frame reader deliberately accepts only ADDIU. Validate
    its original flow, then reuse the same stack checks on a private copy with
    just those two encodings changed. This establishes an extent, not C code.
    """
    if start + 8 > end or int.from_bytes(image[start:start + 4], 'big') >> 16 != 0x23bd:
        return None
    amount = 0x10000 - (int.from_bytes(image[start:start + 4], 'big') & 0xffff)
    if not amount or amount % 8 or amount > 0x1000:
        return None
    end = min(end, start + MAX_BYTES)
    info = extent(image, start, end, vram, 'big', table_ranges=table_ranges, max_steps=MAX_BYTES // 4)
    if not info['direct_flow_closed'] or info['step_limit']:
        return None
    size = info['extent_bytes']
    body = bytearray(image[start:start + size])
    words = [int.from_bytes(body[at:at + 4], 'big') for at in range(0, size, 4)]
    calls = [i for i, w in enumerate(words) if w >> 26 == 3 or w & 0xfc1f003f == 0x00000009]
    if calls:
        saved = {w & 0xffff for w in words[1:calls[0]]
                 if w >> 16 == 0xafbf and (w & 0xffff) <= amount - 4 and not (w & 3)}
        restored = {w & 0xffff for w in words[calls[-1] + 1:] if w >> 16 == 0x8fbf}
        if not saved & restored:
            return None
    body[:4] = (0x27bd0000 | (0x10000 - amount)).to_bytes(4, 'big')
    pop = (0x23bd0000 | amount).to_bytes(4, 'big')
    replacements = 0
    for at in range(4, size, 4):
        if body[at:at + 4] == pop:
            body[at:at + 4] = (0x27bd0000 | amount).to_bytes(4, 'big')
            replacements += 1
    if not replacements:
        return None
    return called_extent(bytes(body), 0, size, vram, asm_check=lambda _: None)


def complete(image, segments, banks, taken=(), log=print, *, table_ranges=(), what='full verified loader ranges', entries=(),
             shared_slot=False):
    """Scan every unowned bank interval, then follow newly exposed calls to a fixed point. `table_ranges`: where
    the game's data is mapped, so a switch's own jump table can close its body (mips_code_recovery).
    `shared_slot`: the bank shares its RAM address with others, so a call from outside it may mean any of them."""
    banks=sorted(banks)
    spans=sorted(list(segments)+list(taken))
    covered=sorted((a,b) for a,b,_ in spans)
    gaps=[]
    for lo,hi,vram in banks:
        cursor=lo
        for a,b in covered:
            if b<=cursor or a>=hi:continue
            if cursor<a:gaps.append((cursor,min(a,hi),vram+cursor-lo))
            cursor=max(cursor,b)
        if cursor<hi:gaps.append((cursor,hi,vram+cursor-lo))
    if not gaps:return sorted(segments)
    starts=[a for a,_,_ in gaps]
    check=getattr(log,'check_cancel',lambda:None)
    calls=set();incoming=defaultdict(set);entries=set(entries)  # (addresses the game was seen running too)
    def read_calls(lo,hi,vram):
        for target,at,kind in references(image,lo,hi,vram):
            incoming[target].add(at)
            if kind=='call':calls.add(target)
            if kind in ('call','address'):entries.add(target)
    for a,b,v in spans:
        check()
        read_calls(a,b,v)
    sdk_fingerprints = None
    def independent(a,b,v):
        def rejects(at):
            if a<=at<b:return False
            # An address another bank of the same RAM slot also covers says nothing about this one's bodies.
            return not shared_slot or any(lo<=at<hi for lo,hi,_ in banks)
        return any(v<t<v+b-a and any(rejects(at) for at in sites) for t,sites in incoming.items())
    # Validate all frames, not just the first N hits or most common mappings.
    bodies={}
    for lo,hi,vram in gaps:
        check()
        for at in range(lo,hi-3,4):
            if at%0x1000==0:check()
            if not is_frame(int.from_bytes(image[at:at+4],'big')):continue
            size=called_extent(image,at,hi,vram+at-lo,cpu='vr4300',table_ranges=table_ranges)
            if size:bodies[at]=(at,at+size,vram+at-lo)
            # Some compilers load a global just before allocating the frame.
            # Start only at a two-instruction address/load pair after a hard
            # control-flow boundary; the whole body still needs corroboration.
            entry=at-8
            if entry >= lo and _leading_global_load(image, entry, lo):
                size=called_extent(image,entry,hi,vram+entry-lo,cpu='vr4300',table_ranges=table_ranges)
                if size:bodies[entry]=(entry,entry+size,vram+entry-lo)
                continue
            # The scheduler can also put a whole float setup (`lui $at; lwc1; mtc1; nop; mul.s`) ahead of
            # the frame. Such a function's first instructions read float registers nothing in it wrote:
            # starting at the frame left them in the gap and the body with undefined inputs.
            if (entry := _leading_float_setup(image, at, lo)) is not None:
                size=called_extent(image,entry,hi,vram+entry-lo,cpu='vr4300',table_ranges=table_ranges,
                                   max_lead=FLOAT_LEAD)
                if size:bodies[entry]=(entry,entry+size,vram+entry-lo)
    # A quiet framed function can be dead code or a callback. Its own calls to
    # independently established CPU callees corroborate it even without an incoming
    # edge. Require an RA spill/restore too; an asset's frame-like word is insufficient.
    callee_cache={}
    def closed_callee(target):
        if target not in callee_cache:
            owners=[(lo,hi,ram) for lo,hi,ram in list(banks)+list(taken) if ram<=target<ram+hi-lo]
            valid=False
            if len(owners)==1:
                lo,hi,ram=owners[0];at=lo+target-ram
                valid=bool(called_extent(image,at,hi,target,cpu='vr4300',table_ranges=table_ranges) or leaf_extent(image,at,hi,target,cpu='vr4300',table_ranges=table_ranges))
            callee_cache[target]=valid
        return callee_cache[target]
    def linked_frame(a,b,v):
        words=[int.from_bytes(image[at:at+4],'big') for at in range(a,b,4)]
        frame=next((i for i,w in enumerate(words[:FLOAT_LEAD+1]) if is_frame(w)),None)
        if frame is None or frame not in (0,2) and not _is_float_setup(words[:frame]):return False
        amount=0x10000-(words[frame]&0xffff)
        spills={w&0xffff for w in words if w&0xffff0000==0xafbf0000 and (w&0xffff)<amount}
        restores={w&0xffff for w in words if w&0xffff0000==0x8fbf0000}
        return bool(spills&restores) and any(kind=='call' and (target in calls or closed_callee(target))
            and not v<=target<v+b-a for target,_,kind in references(image,a,b,v))
    accepted={};examined=set()
    while True:
        check();before=len(accepted)
        # Only the actual bank owning a destination can supply its ROM offset.
        for target in sorted(entries-examined):
            examined.add(target)
            owners=[(lo,hi,v) for lo,hi,v in banks if v<=target<v+hi-lo]
            if len(owners)!=1:continue
            lo,_,v=owners[0];at=lo+target-v;i=bisect_right(starts,at)-1
            if i<0 or not gaps[i][0]<=at<gaps[i][1]:continue
            if at not in bodies:
                size=(called_extent(image,at,gaps[i][1],target,cpu='vr4300',table_ranges=table_ranges)
                      or leaf_extent(image,at,gaps[i][1],target,cpu='vr4300',table_ranges=table_ranges))
                if not size and target in calls:
                    size=_called_trapping_frame(image,at,gaps[i][1],target,table_ranges)
                if not size and target in calls:
                    # A complete linked SDK digest and image identity prove
                    # assembly that the C-shaped extent readers must reject.
                    if sdk_fingerprints is None:
                        sdk_fingerprints = sdk_linked.assembly_fingerprints(image)
                    sizes = [n for n, digests in sdk_fingerprints.items()
                             if at+n <= gaps[i][1] and hashlib.sha256(image[at:at+n]).hexdigest() in digests]
                    if len(sizes) == 1:
                        size = sizes[0]
                if size:bodies[at]=(at,at+size,target)
        # Grow anchored runs in either direction. Padding is allowed only when
        # it is zero and no direct call names an interior instruction.
        anchors=list(spans)+list(accepted.values())
        pending={at:body for at,body in bodies.items() if at not in accepted}
        while pending:
            progress=False
            # A called entry can precede a stack frame whose own calls would
            # otherwise make that interior frame look independently viable.
            # Give direct entries first choice; independent interior calls
            # still reject the enclosing body above.
            for at,body in sorted(pending.items(), key=lambda item: (item[1][2] not in calls, item[0])):
                a,b,v=body;mapping=v-a
                if independent(a,b,v):continue
                anchored=v in entries or linked_frame(a,b,v) or any(base-start==mapping and
                    (0<=a-end<=12 and not any(image[end:a]) or
                     0<=start-b<=12 and not any(image[b:start])) for start,end,base in anchors)
                if not anchored:continue
                if any(x<b and a<y and (x,y,base)!=body for x,y,base in accepted.values()):continue
                accepted[at]=body;anchors.append(body);del pending[at];progress=True
                read_calls(*body)
            if not progress:break
        if len(accepted)==before:break
    # Later callees may expose an independent interior entry. Never let iteration
    # order select one overlapping body or swallow such a destination.
    result=[r for r in accepted.values() if not independent(*r)
            and not any(r!=s and r[0]<s[1] and s[0]<r[1] for s in accepted.values())]
    if result:log(f'Recovered {len(result)} closed CPU bodies across {what}; other loaded bytes remain raw.')
    return sorted(list(segments)+result)


def _leading_global_load(image, entry, gap_start):
    """A LUI/load pair after a return or unconditional jump and its delay slot."""
    upper=int.from_bytes(image[entry:entry+4],'big')
    load=int.from_bytes(image[entry+4:entry+8],'big')
    register=(upper>>16)&31
    if (upper>>26 != 15 or register in (0,29) or (load>>21)&31 != register
            or load>>26 not in (32,33,35,36,37)):
        return False
    if entry == gap_start:
        return True
    if entry-8 < gap_start:
        return False
    previous=int.from_bytes(image[entry-8:entry-4],'big')
    return previous == 0x03e00008 or previous>>26 == 2


FLOAT_LEAD = 12  # words of float setup the scan will take ahead of a frame


def _is_float_setup(words):
    """Only what GCC schedules ahead of `addiu $sp` when a float constant or global is needed first: `lui`, `ori`,
    `addiu` from $zero, `nop`, `lwc1` and coprocessor-1 arithmetic or moves (no branches), with at least one of
    the coprocessor-1 ones."""
    float_ops = 0
    for word in words:
        op = word >> 26
        if op == 0x11 and (word >> 21) & 31 != 8 or op == 0x31:
            float_ops += 1
        elif not (word == 0 or op in (13, 15) or op == 9 and (word >> 21) & 31 == 0):
            return False
    return bool(float_ops)


def _leading_float_setup(image, frame, gap_start):
    """Where a float setup begins that sits between a hard boundary (a return or jump and its delay slot, or the
    gap's start) and the frame at `frame`, or None."""
    words = []
    at = frame
    while len(words) < FLOAT_LEAD:
        at -= 4
        if at < gap_start:
            return None
        words.append(int.from_bytes(image[at:at+4], 'big'))
        before = int.from_bytes(image[at-8:at-4], 'big') if at-8 >= gap_start else None
        if at == gap_start or before == JR_RA or before is not None and before >> 26 == 2:
            return at if _is_float_setup(words) else None
    return None
