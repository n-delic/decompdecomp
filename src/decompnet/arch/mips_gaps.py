"""Bounded evidence for unanalysed MIPS ROM code; reports never alter targets or prove code."""
from bisect import bisect_right
from collections import Counter

from .mips import JR_RA, asm_reason, boundary_reason, is_frame, rabbitizer_category

MAX_STEPS = 4096
MAX_CANDIDATES = 128
KSEG1 = 0xA0000000  # the uncached view of the same physical memory as KSEG0, 0x20000000 lower
# Placing code the game calls but no segment loads (after N64-Decomp-Kit's place_unmapped, GPL-3.0; thresholds only).
PLACE_ANCHORS = 32       # call targets that vote; the rest only check a placement
PLACE_MIN_VOTES = 4      # call targets that must land on one base's stack frames
PLACE_AGREEMENT = 0.6    # share of the targets a placement maps that must land on stack frames
PLACE_MAX_FRAMES = 1 << 16


def place_unmapped(image, targets, regions, order, check=lambda: None):
    """ROM ranges that could hold the code behind calls into no loaded segment: report only.

    Each anchor target T and each stack-frame start p in a raw gap vote for the load base B = T - p. A base needs
    PLACE_MIN_VOTES anchors, and of all targets it maps into p's gap, PLACE_AGREEMENT must land on frame starts (leaf
    functions have none). A placement is evidence for a new segment, never one.
    """
    from collections import Counter
    gaps = [(a, b) for a, b, kind in regions if kind == 'raw gap']
    frames = []
    for a, b in gaps:
        check()
        frames.extend(at for at in range((a+3) & ~3, b-3, 4) if is_frame(int.from_bytes(image[at:at+4], order)))
        if len(frames) > PLACE_MAX_FRAMES:
            return [], True
    if not targets or not frames:
        return [], False
    frame_set = set(frames)
    targets = sorted(targets)
    step = max(1, len(targets) // PLACE_ANCHORS)
    votes = Counter()
    for t in targets[::step][:PLACE_ANCHORS]:
        check()
        votes.update(t - p for p in frames)
    placements, taken = [], set()
    for base, count in votes.most_common():
        if count < PLACE_MIN_VOTES:
            break
        for a, b in gaps:
            mapped = [t for t in targets if a <= t - base < b]
            landed = [t for t in mapped if t - base in frame_set]
            if len(landed) < PLACE_MIN_VOTES or len(landed) < PLACE_AGREEMENT * len(mapped) or (a, b) in taken:
                continue
            taken.add((a, b))
            placements.append(dict(rom_start=a, rom_end=b, vram=base + a, calls=len(mapped), landed=len(landed),
                                   examples=landed[:8]))
        if len(placements) >= 16:
            break
    return placements, False



def _entry_calls(image, spans, entry, order, cpu, check):
    """Direct calls reachable from one uniquely mapped entry, bounded to its code mapping."""
    import rabbitizer

    owners = [(lo, hi, vram) for lo, hi, vram in spans if vram <= entry < vram + hi - lo]
    if len(owners) != 1:
        return []
    lo, _, vram = owners[0]
    mapping = vram - lo
    ranges = [(a, b) for a, b, v in spans if v - a == mapping]
    pending = [entry - mapping]
    seen, calls = set(), []
    while pending and len(seen) < MAX_STEPS:
        at = pending.pop()
        if at in seen or at < 0 or at + 4 > len(image) or not any(a <= at < b for a, b in ranges):
            continue
        if not len(seen) % 128:
            check()
        word = int.from_bytes(image[at:at + 4], order)
        insn = rabbitizer.Instruction(word, 0, rabbitizer_category(cpu))
        if not insn.isValid():
            continue
        seen.add(at)
        op = word >> 26
        regimm = op == 1 and (word >> 16) & 31 in (0, 1, 2, 3, 16, 17, 18, 19)
        conditional = regimm or op in (4, 5, 6, 7, 20, 21, 22, 23) or op == 17 and (word >> 21) & 31 == 8
        indirect = op == 0 and word & 63 in (8, 9)
        transfer = conditional or op in (2, 3) or indirect
        if not transfer:
            # Exception instructions stop a bootstrap path; treating following data as code would create false leads.
            if not (op == 0 and word & 63 in (12, 13)):
                pending.append(at + 4)
            continue
        if at + 8 > len(image) or not any(a <= at + 4 and at + 8 <= b for a, b in ranges):
            continue
        delay = rabbitizer.Instruction(int.from_bytes(image[at + 4:at + 8], order), 0, rabbitizer_category(cpu))
        if not delay.isValid() or delay.hasDelaySlot():
            continue
        pc = at + mapping
        if op in (2, 3):
            target = ((pc + 4) & 0xf0000000) | ((word & 0x3ffffff) << 2)
            if op == 3:
                calls.append((target, pc))
                pending.append(at + 8)
            else:
                pending.append(target - mapping)
        elif conditional:
            delta = word & 0xffff
            pending.extend((at + 8, at + 4 + (delta - 0x10000 if delta & 0x8000 else delta) * 4))
        elif word & 63 == 9:  # an indirect call returns; an indirect jump ends this path
            pending.append(at + 8)
    return calls


def extent(image, start, end, vram, order, cpu="", *, table_ranges=(), mapping_choices=(), max_steps=MAX_STEPS,
           resolved_indirect=None, allow_load_delay=False):
    """Follow proven edges. Load-delay tables are opt-in for already established mappings and review."""
    import rabbitizer

    from .mips_indirect import jump_table

    edges = resolved_indirect or {}
    if (not isinstance(edges, dict) or (edges and table_ranges) or len(edges) > 8
            or any(type(site) is not int or site % 4 or not 0 <= site < end-start
                   or not isinstance(targets, (tuple, list)) or not targets or len(targets) > 256
                   or any(type(t) is not int or t % 4 or not 0 <= t < end-start for t in targets)
                   for site, targets in edges.items())):
        raise ValueError('Resolved indirect edges must be aligned offsets inside the function.')
    pending=[start];seen=set();returns=0;unknown=False;highest=start;indirect=[];tables=[];resolved=[]
    while pending and len(seen)<max_steps:
        at=pending.pop()
        if at in seen:continue
        if at<start or at+4>end:
            unknown=True;continue
        w=int.from_bytes(image[at:at+4],order)
        if not rabbitizer.Instruction(w,0,rabbitizer_category(cpu)).isValid():
            unknown=True;continue
        seen.add(at);highest=max(highest,at+4);op=w>>26
        transfer=op in (1,2,3,4,5,6,7,20,21,22,23) or (op==17 and (w>>21)&31==8) or (op==0 and w&63 in (8,9))
        if not transfer:
            pending.append(at+4);continue
        if at+8>end:
            unknown=True;continue
        delay=rabbitizer.Instruction(int.from_bytes(image[at+4:at+8],order),0,rabbitizer_category(cpu))
        if not delay.isValid() or delay.hasDelaySlot():
            unknown=True;continue  # a transfer inside a delay slot is unpredictable
        seen.add(at+4);highest=max(highest,at+8)
        if w==JR_RA:
            returns+=1;continue
        if op==3 or (op==0 and w&63==9):  # calls return; the callee is a separate audit seed
            pending.append(at+8);continue
        if op==0:
            if at-start in edges:
                destinations = edges[at-start]
                resolved.append({'state':'validated','address':vram+at-start,
                                 'targets':[vram+t for t in destinations], 'source':'loader relocation'})
                pending.extend(start+t for t in destinations)
                continue
            table=jump_table(image,start,end,vram,at,order,table_ranges,mapping_choices,cpu=cpu,
                             allow_load_delay=allow_load_delay) if len(tables)<8 else None
            if table:
                tables.append(table)
                if table['state']=='validated':
                    pending.extend(start+t-vram for t in table['targets'])
                    continue
            if len(indirect)<8:indirect.append({'address':vram+at-start,'register':(w>>21)&31})
            unknown=True;continue
        if op==2:
            pc=vram+at-start
            target=start+((((pc+4)&0xf0000000)|((w&0x3ffffff)<<2))-vram)
        else:
            delta=w&0xffff;delta=delta-0x10000 if delta&0x8000 else delta
            target=at+4+delta*4
            pending.append(at+8)
        pending.append(target)
    # A case from one resolved table must not enter another dispatch after its
    # bound check. Those indirect edges are absent from the static branch scan.
    validated=[t for t in tables if t['state']=='validated']
    for target_table in validated:
        if any(target_table['guard_address']<dest<=target_table['address']+4
               for source_table in validated for dest in source_table['targets']):
            unknown=True;target_table['state']='unresolved'
            target_table['reason']='a table edge bypasses this guard'
    return {'decoded_instructions':len(seen),'return_sites':returns,'direct_flow_closed':bool(returns and not unknown and not pending and not tables and not resolved),
            'flow_closed':bool(returns and not unknown and not pending),'flow_bounded':not unknown and not pending,
            'jump_tables':tables+resolved,
            'extent_bytes':highest-start,'step_limit':bool(pending),'unresolved_transfers':indirect}


def _overlapping_frames(image, fn, spans, order, cpu, table_ranges, check):
    """Review a closed frame hidden after a return inside an existing split function."""
    from .mips_code_recovery import MAX_BYTES, called_extent

    lo, end, base = fn['rom'], fn['rom']+fn['size'], fn['vram']
    owners = [(a, b, v) for a, b, v in spans if a <= lo < end <= b and v+lo-a == base]
    if len(owners) != 1:
        return
    _, bank_end, _ = owners[0]
    for at in range(lo+8, end, 4):
        if not at & 0xfff:
            check()
        if int.from_bytes(image[at-8:at-4], order) != JR_RA or not is_frame(int.from_bytes(image[at:at+4], order)):
            continue
        address = base+at-lo
        size = called_extent(image, at, min(bank_end, at+MAX_BYTES), address,
                             big_endian=order == 'big', cpu=cpu, table_ranges=table_ranges)
        if size is not None and size >= 64:
            yield dict(rom_offset=at, vram=address, gap_start=at, gap_end=at+size,
                       region='overlapping detected function', evidence='closed frame following a return',
                       overlapping_function=fn['name'], incoming=[], pointer_references=[])


def audit(image, segments, functions, *, big_endian=True, cpu="", progress=lambda _:None, data_mappings=(),
          review_ranges=(), full_scan=False, check=lambda:None, entrypoints=(), callback_checkpoint=None,
          candidate_store=None):
    """Frozen image + known code ranges. Even closed direct flow remains review-only."""
    order='big' if big_endian else 'little'
    spans=sorted((s['rom_start'],s['rom_end'],s['vram']) for s in segments)
    if any(not 0<=lo<=hi<=len(image) or lo%4 or hi%4 for lo,hi,_ in spans):
        raise ValueError('Code segments must be word-aligned ranges inside the image.')
    if any(f['rom']<0 or f['rom']%4 or f['size']<0 or f['size']%4 or f['rom']+f['size']>len(image) for f in functions):
        raise ValueError('Function ranges must stay inside the image.')
    if not isinstance(data_mappings,(list,tuple)) or any(not isinstance(s,dict) or not {'rom_start','rom_end','vram'}<=s.keys() or any(type(s[k]) is not int for k in ('rom_start','rom_end','vram')) for s in data_mappings):
        raise ValueError('Data mappings need integer rom_start, rom_end and vram fields.')
    table_ranges=[dict(rom_start=a,rom_end=b,vram=v) for a,b,v in spans]+list(data_mappings)
    if any(not 0<=s['rom_start']<s['rom_end']<=len(image) or s['rom_start']%4 or s['rom_end']%4 for s in table_ranges):
        raise ValueError('Data mappings must be aligned ranges inside the verified image.')
    mappings=Counter(v-s for s,_,v in spans)
    end=0x1000;gaps=[]
    for lo,hi,_ in spans:
        if lo>end:gaps.append((end,lo))
        end=max(end,hi)
    if end<len(image):gaps.append((end,len(image)))
    # Do not infer a mapping from data. Reuse only mappings established by code segments.
    mapping_choices=[m for m,_ in mappings.most_common(None if full_scan else 8)]
    # Unowned bytes inside code parents include splat's data/rodata children and
    # undisassembled text. They are review regions, never evidence of executable code.
    covered=sorted((f['rom'],f['rom']+f['size']) for f in functions)
    interiors=[]
    for lo,hi,_ in spans:
        check()
        pos=lo
        for a,b in covered:
            if b<=pos or a>=hi:continue
            if a>pos:interiors.append((pos,min(a,hi)))
            pos=max(pos,b)
        if pos<hi:interiors.append((pos,hi))
    regions=sorted([(a,b,'raw gap') for a,b in gaps]+[(a,b,'unowned segment interior') for a,b in interiors])
    if review_ranges:
        if any(not isinstance(r,(list,tuple)) or len(r)!=2 or any(type(x) is not int for x in r) or not 0<=r[0]<r[1]<=len(image) or r[0]%4 or r[1]%4 for r in review_ranges):
            raise ValueError('Review ranges must be aligned original-image intervals.')
        regions=sorted(set((max(a,lo),min(b,hi),kind) for a,b,kind in regions for lo,hi in review_ranges if a<hi and lo<b))
    starts=[a for a,_,_ in regions]
    candidates=candidate_store if candidate_store is not None else {};references=0;overflow=False
    def region_at(offset):
        index=bisect_right(starts,offset)-1
        if index>=0 and offset<regions[index][1]:return regions[index]
        return None
    def seed(offset,target,evidence):
        nonlocal overflow
        region=region_at(offset)
        if not region or offset%4:return None
        key=(offset,target)
        if not full_scan and key not in candidates and len(candidates)>=MAX_CANDIDATES:
            overflow=True;return None
        return candidates.setdefault(key,dict(rom_offset=offset,vram=target,gap_start=region[0],gap_end=region[1],
                                              region=region[2],evidence=evidence,incoming=[],pointer_references=[]))
    for entry in entrypoints:
        if type(entry) is not int:
            raise ValueError('Entry points must be integer addresses.')
        owners = [(a, b, v) for a, b, v in spans if v <= entry < v + b - a]
        if len(owners) != 1:
            continue
        mapping = owners[0][2] - owners[0][0]
        for target, pc in _entry_calls(image, spans, entry, order, cpu, check):
            offset = target - mapping
            region = region_at(offset)
            if region is None:
                continue
            info = extent(image, offset, min(region[1], offset + 0x10000), target, order, cpu)
            if not info['direct_flow_closed'] or info['decoded_instructions'] < 4:
                continue
            row = seed(offset, target, 'direct call reached from configured entry')
            if row is not None:
                references += 1
                witness = {'function': 'configured entry', 'source_kind': 'entry', 'address': pc,
                           'kind': 'call', 'mapping_relation': 'same'}
                if witness not in row['incoming'] and len(row['incoming']) < 8:
                    row['incoming'].append(witness)
    boundary_candidates=[];unmapped=set()
    for index,fn in enumerate(functions):
        check()
        if not index % 128:progress({'phase':'Checking detected function boundaries','step':1,'steps':6,'done':index,'total':len(functions)})
        if fn.get('handwritten'):continue
        if full_scan:
            for candidate in _overlapping_frames(image, fn, spans, order, cpu, table_ranges, check):
                offset = candidate['rom_offset']
                if review_ranges and not any(lo <= offset and candidate['gap_end'] <= hi for lo, hi in review_ranges):
                    continue
                candidates.setdefault((offset, candidate['vram']), candidate)
        reason=boundary_reason(image[fn['rom']:fn['rom']+fn['size']],big_endian)
        if not reason:continue
        offset=fn['rom']+fn['size'];target=fn['vram']+fn['size']
        boundary_candidates.append({'function':fn['name'],'vram':fn['vram'],'rom_offset':fn['rom'],
                                    'size':fn['size'],'continuation_offset':offset,'reason':reason})
        row=seed(offset,target,'fallthrough from incomplete detected entry')
        if row is not None:
            row['incomplete_function']=fn['name']
            row['incoming'].append({'function':fn['name'],'address':target-4,'kind':'fallthrough'})
    for index,fn in enumerate(functions):
        check()
        if not index % 128:progress({'phase':'Following direct transfers','step':2,'steps':6,'done':index,'total':len(functions)})
        if fn.get('handwritten'):continue  # microcode and kernel register conventions are not CPU-call evidence
        ordered_mappings=sorted(mapping_choices,key=lambda m:m != fn['vram']-fn['rom'])
        for at in range(fn['rom'],fn['rom']+fn['size']-3,4):
            w=int.from_bytes(image[at:at+4],order);op=w>>26
            pc=fn['vram']+at-fn['rom']
            if op in (2,3):target=((pc+4)&0xf0000000)|((w&0x3ffffff)<<2)
            elif op in (1,4,5,6,7,20,21,22,23) or (op==17 and (w>>21)&31==8):
                d=w&0xffff;target=pc+4+(d-0x10000 if d&0x8000 else d)*4
            else:continue
            # A non-linking branch back into its own function stays in that
            # function's active mapping. Trying every other overlay mapping
            # otherwise turns ordinary loops into thousands of raw-gap leads.
            link_branch = op == 1 and (w >> 16) & 31 in (16, 17, 18, 19)
            if op != 3 and not link_branch and fn['vram'] <= target < fn['vram'] + fn['size']:
                continue
            if op==3 and not any(v<=target<v+hi-lo for lo,hi,v in spans):
                unmapped.add(target)  # a call into no loaded segment: code the mapping never placed
            for mapping in ordered_mappings:
                row=seed(target-mapping,target,'incoming direct transfer')
                if row is None:continue
                references+=1
                relation='same' if mapping==fn['vram']-fn['rom'] else 'alternative'
                incoming={'function':fn['name'],'address':pc,'kind':'call' if op==3 else 'branch',
                          'mapping_relation':relation}
                if len(row['incoming'])<8:
                    row['incoming'].append(incoming)
                elif relation=='same' and not any(ref.get('mapping_relation')=='same' for ref in row['incoming']):
                    row['incoming'][-1]=incoming  # retain a same-bank witness even after eight other calls
    # Aligned words outside known function bodies can be callbacks or jump tables.
    # Test an apparent pointer's destination before consuming a candidate slot. A
    # value resembling an address is weaker evidence than an incoming CPU transfer.
    pointer_count=0;pointer_probes=0;pointer_limit=False
    total_bytes=sum(hi-lo for lo,hi,_ in regions);completed_bytes=0
    for lo,hi,_ in regions:
        check()
        progress({'phase':'Checking possible references','step':3,'steps':6,'done':completed_bytes,'total':total_bytes})
        for at in range((lo+3)&~3,hi-3,4):
            if not at & 0xffff:
                check();progress({'phase':'Checking possible references','step':3,'steps':6,'done':completed_bytes+at-lo,'total':total_bytes})
            value=int.from_bytes(image[at:at+4],order)
            if value%4:continue
            # A pointer into KSEG1 names the same code through the uncached segment: test it as its KSEG0 address.
            raw=value
            if KSEG1<=value<KSEG1+0x20000000:value-=0x20000000
            for mapping in mapping_choices:
                offset=value-mapping;region=region_at(offset)
                if not region:continue
                key=(offset,value)
                if key not in candidates:
                    if not is_frame(int.from_bytes(image[offset:offset+4],order)):continue
                    if not full_scan and pointer_probes>=512:
                        pointer_limit=True;continue
                    pointer_probes+=1
                    info=extent(image,offset,min(region[1],offset+0x10000),value,order,cpu)
                    if not info['direct_flow_closed'] or info['decoded_instructions']<4:continue
                row=seed(offset,value,'possible function-pointer reference')
                if row is None:continue
                pointer_count+=1
                if len(row['pointer_references'])<8:row['pointer_references'].append({'rom_offset':at,'value':raw})
        completed_bytes+=hi-lo
    # A small complete gap between known bodies can hold an uncalled leaf with
    # no frame. Keep this weaker, ABI-compatible evidence review-only: data can
    # also encode instructions. Never scan arbitrary offsets as leaf starts.
    known_ends={f['rom']+f['size'] for f in functions}
    known_starts={f['rom'] for f in functions}
    leaf_hints=0
    for lo,hi,kind in regions:
        check()
        if hi-lo>0x1000 or lo not in known_ends or hi not in known_starts or (not full_scan and leaf_hints>=32):continue
        leaf_start=lo
        while leaf_start+4<=min(hi,lo+12) and not any(image[leaf_start:leaf_start+4]):leaf_start+=4
        for mapping in (mapping_choices if full_scan else mapping_choices[:1]):
            info=extent(image,leaf_start,hi,leaf_start+mapping,order,cpu)
            size=info['extent_bytes'];body=image[leaf_start:leaf_start+size]
            if not info['direct_flow_closed'] or size<12 or hi-leaf_start-size>12 or any(image[leaf_start+size:hi]):continue
            if asm_reason(body,big_endian,cpu=cpu):continue
            ws=[int.from_bytes(body[i:i+4],order) for i in range(0,len(body),4)]
            if any(w>>26==3 or (w>>26==0 and w&63==9) for w in ws):continue
            row=seed(leaf_start,leaf_start+mapping,'closed leaf in a bounded unowned interval')
            if row is not None:leaf_hints+=1
    # Quiet framed bodies with no incoming transfer are weaker hints; cap them separately.
    hints=0;hint_limit=False
    completed_bytes=0
    for lo,hi,region_name in regions:
        check()
        progress({'phase':'Auditing binary gaps','step':4,'steps':6,'done':completed_bytes,'total':total_bytes})
        for at in range((lo+3)&~3,hi-3,4):
            if not at & 0xffff:check()
            if not full_scan and hints>=32:hint_limit=True;break
            w=int.from_bytes(image[at:at+4],order)
            if not is_frame(w):continue
            for mapping in (mapping_choices if full_scan else mapping_choices[:1]):
                key=(at,at+mapping)
                if key in candidates or (not full_scan and len(candidates)>=MAX_CANDIDATES):continue
                info=extent(image,at,min(hi,at+0x10000),at+mapping,order,cpu)
                if info['return_sites'] and info['decoded_instructions']>=4:
                    candidates[key]=dict(rom_offset=at,vram=at+mapping,gap_start=lo,gap_end=hi,
                                         region=region_name,evidence='frame/return pattern only',incoming=[],pointer_references=[],**info);hints+=1
                    if full_scan and info['direct_flow_closed']:
                        # A compiler can schedule instructions before the stack frame. These are
                        # review leads until an observed call establishes the actual entry.
                        from .mips_code_recovery import called_extent

                        end = at + info['extent_bytes']
                        for lead in range((max(lo, at - 32) + 3) & ~3, at, 4):
                            size = called_extent(image, lead, end, lead + mapping,
                                                 big_endian=big_endian, cpu=cpu)
                            if size != end - lead:
                                continue
                            lead_key = (lead, lead + mapping)
                            if lead_key not in candidates:
                                candidates[lead_key] = dict(rom_offset=lead, vram=lead + mapping,
                                    gap_start=lo, gap_end=hi, region=region_name,
                                    evidence='possible instructions before frame', incoming=[], pointer_references=[])
        completed_bytes+=hi-lo
    from .audit_spool import editable
    rows=candidates if candidate_store is not None else []
    source=editable(candidates) if candidate_store is not None else candidates.values()
    for index,row in enumerate(source):
        check()
        if not index % 128:progress({'phase':'Checking candidate flow','step':5,'steps':6,'done':index,'total':len(candidates)})
        info=extent(image,row['rom_offset'],min(row['gap_end'],row['rom_offset']+0x10000),row['vram'],order,cpu,table_ranges=table_ranges,mapping_choices=mapping_choices,allow_load_delay=True)
        if candidate_store is not None:row.update({**info,'review_only':True})
        else:rows.append({**row,**info,'review_only':True})
    from .mips_indirect import consumers
    unresolved_callbacks=[]
    progress({'phase':'Checking indirect references','step':6,'steps':6})
    consumer_limit=consumers(image,functions,rows,order,table_ranges,mapping_choices,unresolved_callbacks,check=check,
                             full_scan=full_scan,progress=progress,checkpoint=callback_checkpoint)
    rows.sort(key=lambda r:(not bool(r['incoming']),not r['direct_flow_closed'],
                            not any(i.get('mapping_relation')=='same' for i in r['incoming']),
                            r['rom_offset'],r['vram']))
    placements,place_limit=place_unmapped(image,unmapped,regions,order,check) if not review_ranges else ([],False)
    return {'unmapped_calls':len(unmapped),'unmapped_examples':sorted(unmapped)[:16],'unmapped_placements':placements,
            'placement_limit':place_limit,
            'review_ranges':list(review_ranges),'partial':bool(review_ranges),'gaps':len(gaps),'gap_bytes':sum(b-a for a,b in gaps),'candidates':rows,'incoming_references':references,
            'unresolved_callbacks':unresolved_callbacks,'callback_scan_limit':consumer_limit,'boundary_candidates':boundary_candidates,'interior_bytes':sum(b-a for a,b in interiors),'interior_regions':len(interiors),'pointer_references':pointer_count,'pointer_probe_limit':pointer_limit,
            'hint_scan_limit':hint_limit,'candidate_limit':overflow,'mapping_limit':not full_scan and len(mappings)>8,
            'note':'Review evidence only. Valid instructions, calls and returns can occur in data or microcode. No targets, statuses, source or compiler settings changed.'}
