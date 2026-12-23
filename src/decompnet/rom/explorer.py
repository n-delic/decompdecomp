"""An evidence ledger for every analysis-image byte, separate from exact code matching.

Imported mappings and relocations are facts about the current analysis, not proof of
runtime reachability. Statistical and format clues remain explicitly tentative.
"""
from __future__ import annotations

import bisect
import hashlib
import math
import re
import struct
import zlib
from collections import Counter
from functools import lru_cache

PAGE_BYTES = 64 * 1024
SAMPLE_BYTES = 4096
DECODE_BYTES = 1024 * 1024
MAX_DECODE_PROBES = 256  # pictures and sounds identified per scan
# zlib and gzip are bounded by what they expand to, not by how many there are: one game packs thousands of small
# streams, and a 256-stream cap left 5 MB of them "unknown". A wrong header fails within a few bytes.
MAX_STREAM_EXPANSION = 512 * 1024 * 1024
MAX_STREAM_PROBES = 65536
STREAM_CHUNK = 16 * 1024
MAX_LZ_EXPANSION = 64 * 1024 * 1024  # what Yaz0, Yay0 and MIO0 blocks may expand to per scan (pure Python: ~10 s)
MAX_FORMAT_CLUES = 8192
MAX_ARCHIVE_EXPANSION = 256 * 1024 * 1024
HEADERS = re.compile(b'\x1f\x8b\x08|\x78[\x01\x5e\x9c\xda]|Yaz0|Yay0|MIO0|RNC[\x01\x02]|\x89PNG\r\n\x1a\n|RIFF|OggS|VAGp|\xff\xd8\xff')
STRINGS = re.compile(rb'[\x20-\x7e]{8,}\x00')
FILL = re.compile(rb'\x00{256,}|\xff{256,}')
MAX_FILL_CUTS = 200_000  # a bound on rows for a huge, mostly empty image
MIN_TABLE_FILES = 8  # fewer rising offsets are too easily a coincidence
MIN_TABLE_BYTES = 64 * 1024  # what the files of one table must span, at least
MAX_BASE_SEARCHES = 4  # tables per scan whose base is looked for in the image
MAX_LZHUF_EXPANSION = 32 * 1024 * 1024  # what the tables' LZHUF files may expand to per scan (pure Python: ~5 s)
CONTINUATION_SLACK = 0x1000  # bytes a segment's continuation may run past the last address the code references
ALIAS_REFERENCES = 4  # physical-address references needed before they count: small numbers are easy to mistake for them
BOOT_COPY = 0x100000  # how much of a cartridge the N64's boot code copies to RAM
MAX_REFERENCE_GAP = 0x4000  # a longer stretch of addresses the code never names ends a segment's data
BOOT_REFERENCES = 16  # addresses that must name a gap at the boot segment's offset, when its own offset names none
MIN_LOOSE_CODE = 32  # fewer loose bytes that decode are as likely a few pointers or floats as instructions
MAX_LOOSE_CODE = 64 * 1024  # a longer unclaimed stretch inside a segment is not decoded to tell


def _clue(image, offset, budget):
    """Validate common streams within a fixed output budget; headers alone stay leads."""
    head = image[offset:offset+16]
    label = None
    if head.startswith(b'\x1f\x8b\x08'):label = 'gzip'
    elif len(head) >= 2 and head[0] == 0x78 and (head[0]*256+head[1]) % 31 == 0:label = 'zlib'
    if label:
        clue = dict(offset=offset, label=label, confidence='tentative',
                    reason='Recognized stream header; decoding not validated within the scan budget.')
        if budget[0] > 0 and budget[2] > 0:
            budget[0] -= 1
            try:
                decoder = zlib.decompressobj(31 if label == 'gzip' else 15)
                # Fed a chunk at a time: copying a megabyte for each of thousands of short streams adds up.
                at, limit, expanded = offset, min(len(image), offset + DECODE_BYTES), 0
                while at < limit and not decoder.eof and expanded < DECODE_BYTES:
                    chunk = image[at:min(limit, at + STREAM_CHUNK)]
                    expanded += len(decoder.decompress(chunk, DECODE_BYTES - expanded))
                    at += len(chunk)
                budget[2] -= expanded
                if decoder.eof:
                    clue.update(kind='compressed',confidence='validated', size=at-offset-len(decoder.unused_data),
                                 expanded_size=expanded, reason='Decoder reached the stream end and validated its checksum.')
            except zlib.error:
                clue['confidence']='rejected'
                clue['reason'] = 'Rejected compression signature: decoding failed. These bytes are not classified as compressed.'
        return clue
    for magic, name, kind in ((b'Yaz0','Yaz0','compressed'), (b'Yay0','Yay0','compressed'),
                              (b'MIO0','MIO0','compressed'), (b'RNC','RNC','compressed'),
                              (b'\x89PNG\r\n\x1a\n','PNG image','image'), (b'\xff\xd8\xff','JPEG image','image'),
                              (b'OggS','Ogg container','audio'),(b'VAGp','VAGp audio','audio')):
        if head.startswith(magic):
            clue=dict(offset=offset,kind=kind,label=name,confidence='tentative',reason='Format signature only; payload and extent have not been validated.')
            if name in ('Yaz0','Yay0','MIO0') and budget[3] > 0:
                from .asset_formats import MAX_BYTES, AssetError, unpack_extent
                try:
                    output, _, used = unpack_extent(image[offset:offset+MAX_BYTES])
                except AssetError:
                    return clue
                budget[3] -= len(output)
                clue.update(size=used, expanded_size=len(output), confidence='validated',
                            reason='The block decodes to the size its header declares.')
            if kind in ('image','audio') and name!='Ogg container':
                from .asset_formats import MAX_BYTES, AssetError, identify
                # A JPEG check only walks its markers, so it takes nothing from the budget for decodes: a game with
                # thousands of JPEG backgrounds left 15 MB of them unknown after the first 256.
                if name!='JPEG image':
                    if not budget[1]:return None
                    budget[1]-=1
                try:
                    info=identify(image[offset:offset+MAX_BYTES])
                    clue.update(preview_settings=dict(format='auto',source='rom',offset=offset),
                                size=info['size'],format=info['format'],rate=info.get('rate'),seconds=info.get('seconds'),width=info.get('width'),height=info.get('height'),confidence='tentative' if info['format']=='JPEG' else 'validated',
                                reason=info.get('note','Bounded dimensions, container structure and payload checks passed.'))
                except AssetError:return None
            return clue
    if head.startswith(b'RIFF'):
        subtype = head[8:12]
        clue=dict(offset=offset,kind='audio' if subtype==b'WAVE' else 'container',label='RIFF '+subtype.decode('ascii','replace'),confidence='tentative',reason='Container header only; payload and extent have not been validated.')
        if subtype==b'WAVE':
            from .asset_formats import MAX_BYTES, AssetError, identify
            if not budget[1]:return None
            budget[1]-=1
            try:
                info=identify(image[offset:offset+MAX_BYTES]);clue.update(preview_settings=dict(format='auto',source='rom',offset=offset),size=info['size'],format=info['format'],rate=info['rate'],seconds=info['seconds'],confidence='validated',reason='PCM WAVE structure, format and duration checks passed.')
            except AssetError:return None
        return clue
    return None


def _archive_clues(image, check):
    """Name each ZIP member's bytes by its path in the archive.

    An N64 rally game keeps 7.7 MB of stages, scripts and demos as deflated members of one ZIP; without the archive's
    own directory the scan showed them as 1,194 unknown high-entropy regions. A member is validated only when its data
    expands to the declared size and checksum, within a total expansion budget.
    """
    from .asset_archives import member_bytes, zip_members
    from .asset_formats import AssetError
    clues=[];budget=MAX_ARCHIVE_EXPANSION;archives=[]
    members=zip_members(image,check=check,archives=archives)
    for archive in archives:
        clues.append(dict(offset=archive['central'],size=archive['end']-archive['central'],kind='container',
                          label=f"ZIP central directory ({archive['count']:,} entries)",confidence='validated',
                          reason="Every record agrees with its file's local header and the end record."))
        clues+=[dict(offset=f['offset'],size=f['size'],kind='container',label=f"ZIP folder: {f['name']}",archive_path=f['name'],
                     confidence='validated',reason='A folder entry in the ZIP; it holds no data.') for f in archive['folders']]
    for member in members:
        check()
        clue=dict(offset=member['offset'],size=member['size'],kind='compressed' if member['method']==8 else 'data',
                  label=f"ZIP member: {member['name']}",archive_path=member['name'],expanded_size=member['expanded'],
                  confidence='tentative',reason='Listed in a ZIP central directory that agrees with its local header; '
                  'the expansion budget was reached, so its data was not checked.')
        if member['expanded']<=budget:
            budget-=member['expanded']
            try:member_bytes(image,member)
            except AssetError as error:
                clue.pop('kind');clue.update(confidence='rejected',reason=f'Listed in a ZIP central directory, but its data failed: {error}')
            else:clue.update(confidence='validated',reason='Listed in a ZIP central directory; its data expanded to the declared size and checksum.')
        clues.append(clue)
    return clues


def _offset_table_clues(image, functions, big_endian, check, inside=()):
    """Name the files a run of rising offsets divides the image into.

    An N64 puzzle game keeps ~210 compressed resources behind a plain table of offsets and a second archive behind a
    table of offsets from its own start; with no header to recognise, the scan showed 1.9 MB of them as hundreds of
    unknown high-entropy slices. A table is a run of more than MIN_TABLE_FILES word-aligned, strictly rising words,
    each a multiple of four, whose files lie outside the table, inside the image and in no function, and span at
    least MIN_TABLE_BYTES. Offsets are absolute, or, when the first is 0, counted from the table's start or from a
    base the loader keeps in its code (that game's counts from 0xBDBF0, found by _padded_base). Each entry ends where
    the next begins, so the last word is the end of the last file. Contents are not checked: the files stay tentative.
    Words inside `inside` (validated assets' spans) are those assets' own fields: a 2-D party game's sound bank lists
    its instruments as rising pointers, which read as one 8 MB file.
    """
    size=len(image);fmt='>' if big_endian else '<'
    words=struct.unpack_from(f'{fmt}{size//4}I',image)
    code=sorted((f['rom_offset'],f['rom_offset']+f['size']) for f in functions if f.get('rom_offset') is not None)
    code_starts=[c[0] for c in code];code_ends=[]
    for c in code:code_ends.append(max(code_ends[-1] if code_ends else 0,c[1]))

    def in_code(lo,hi):
        i=bisect.bisect_left(code_starts,hi)-1
        return i>=0 and code_ends[i]>lo

    def files_at(start,values,base):
        """The files these words describe counted from `base`, or None when they can't be files."""
        end=start+4*len(values)
        files=[(base+a,base+b) for a,b in zip(values,values[1:])]
        if base==start:files[0]=(max(files[0][0],end),files[0][1])  # a table counted from itself is in its first file
        files=[f for f in files if f[0]<f[1]]
        if len(files)<MIN_TABLE_FILES or files[-1][1]>size or files[-1][1]-files[0][0]<MIN_TABLE_BYTES:return None
        if any(lo<end and start<hi for lo,hi in files) or any(in_code(lo,hi) for lo,hi in files):return None
        return files

    searches=[MAX_BASE_SEARCHES];claimed=[]

    def padded(files):
        return sum(1 for lo,_ in files[1:] if not image[lo-1])

    inside=sorted(inside);inside_starts=[a for a,_ in inside];inside_ends=[]
    for a,b in inside:inside_ends.append(max(inside_ends[-1] if inside_ends else 0,b))

    def table(start,values,extent=None):
        """The table's clues, or [] when these words don't describe files."""
        i=bisect.bisect_right(inside_starts,start)-1
        if i>=0 and start<inside_ends[i]:return []
        # A leading 0 is the first file counted from a base, or a word of padding before an absolute table: of the
        # readings that make files, keep the one whose files most often begin right after padding.
        readings=[(start,values,0)] if values[0] else [(start+4,values[1:],0),(start,values,start)]
        found=[(padded(f),-n,s,v,b,f) for n,(s,v,b) in enumerate(readings) if (f:=files_at(s,v,b)) is not None]
        # Dropping the 0 is the speculative reading: beside another reading, it needs the padding to back it.
        if len(found)>1:found=[c for c in found if c[2]==start or c[0]>=0.6*len(c[5])]
        if not values[0] and searches[0] and max((c[0]/len(c[5]) for c in found),default=0)<0.6:
            searches[0]-=1  # each search reads the whole image: a few per scan
            if (base:=_padded_base(image,values,check)) is not None and (f:=files_at(start,values,base)):
                found.append((padded(f),-len(readings),start,values,base,f))
        if not found:return []
        _,_,start,values,base,files=max(found,key=lambda c:c[:2])
        if any(files[0][0]<hi and lo<files[-1][1] for lo,hi in claimed):return []
        claimed.append((files[0][0],files[-1][1]))  # several tables into the same data (sub-indexes) name it once
        origin='ROM 0' if not base else 'the table itself' if base==start else f'{base:#x}, where most files begin after padding'
        name=f'offset table {start:#x}'
        clues=[dict(offset=start,size=extent or 4*len(values),kind='container',label=f'Offset table ({len(files):,} files)',
                    confidence='tentative',reason=f'{len(values):,} rising, aligned offsets, counted from {origin}, that '
                    'divide the image into files outside the table and any function. Inferred from the words alone: '
                    'the code that reads the table has not been found.')]
        clues+=[dict(offset=lo,size=hi-lo,kind='archive file',label=f'{name}, file {i}',archive_path=f'{name}/{i}',
                     confidence='tentative',reason=f'Entry {i} of the offset table at {start:#x} begins this file and '
                     'the next entry ends it. Its format is unidentified (often compressed).')
                for i,(lo,hi) in enumerate(files)]
        _lzhuf_files(image,clues[1:],fmt,budget)
        return clues

    budget=[MAX_LZHUF_EXPANSION]

    clues=[];run=0
    for i,v in enumerate(words):
        if i%65536==0:check()
        if v%4 or v>size or run and v<=words[i-1]:
            if run>MIN_TABLE_FILES:
                values=words[i-run:i]
                # A table of starts followed by the table of their ends: the second repeats the starts from the
                # second on and adds the last file's end, which the starts alone leave unmapped.
                skip=0 if values[0] else 1  # a zero word of padding before the table joins its run
                starts=values[skip:]
                end_at=i+len(starts)-1
                last=words[end_at] if end_at<len(words) else 0
                if words[i:end_at]==starts[1:] and starts[-1]<last<=size and not last%4:
                    clues+=table(4*(i-run+skip),starts+(last,),extent=8*len(starts))
                else:clues+=table(4*(i-run),values)
            run=0 if v%4 or v>size else 1
        else:run+=1
    if run>MIN_TABLE_FILES:clues+=table(4*(len(words)-run),words[len(words)-run:])
    # Tables of (start, end) pairs where each file ends at the next one's start: the words repeat, so they never rise
    # strictly. An N64 adventure game lists its ~70 streams this way (240 KB shown as unknown).
    i=0
    while i<len(words)-3:
        if i%65536==0:check()
        if words[i+1]!=words[i+2] or not words[i]<words[i+1] or words[i]%4:
            i+=1;continue
        j,values=i,[words[i]]
        while j+1<len(words) and words[j]==values[-1]<words[j+1]<=size and not words[j+1]%4:
            values.append(words[j+1]);j+=2
        if len(values)>MIN_TABLE_FILES:clues+=table(4*i,tuple(values),extent=4*(j-i))
        i=max(j,i+1)
    return clues


def _lzhuf_files(image,files,fmt,budget):
    """Validate the files of one table that are an expanded size and an LZHUF stream (decompassets.lzhuf).

    The puzzle game's resources are each a 32-bit expanded size, then LZHUF; nothing else marks them, so a file counts
    only when the stream ends within 16 bytes of the file's end. A table whose first two files aren't LZHUF isn't tried
    further; MAX_LZHUF_EXPANSION bounds the work per scan.
    """
    from decompassets.lzhuf import unpack

    from .asset_formats import MAX_BYTES, AssetError
    misses=0
    for n,clue in enumerate(files):
        if misses==2 and n==2 or budget[0]<=0:return
        lo,size=clue['offset'],clue['size']
        expected=struct.unpack_from(f'{fmt}I',image,lo)[0] if size>8 else 0
        if not 0<expected<=min(MAX_BYTES,budget[0],size*64):  # tiny files can shrink: 128 bytes held 119
            misses+=1;continue
        budget[0]-=expected
        try:_,used=unpack(image[lo+4:lo+size],expected)
        except AssetError:used=-1
        if not 0<=size-4-used<=16:
            misses+=1;continue
        clue.update(kind='compressed',confidence='validated',label=clue['label']+' (LZHUF)',expanded_size=expected,
                    reason=clue['reason'].replace('Its format is unidentified (often compressed).',
                                                  f'An expanded size, then an LZHUF stream that expands to it and ends '
                                                  f'{size-4-used} bytes before the file does.'))


def _padded_base(image,values,check):
    """Where offsets counted from 0 most likely start: the 8-aligned base at which most files begin right after a zero
    byte. It must hold for at least 60% of the files and twice as many as any base more than 16 bytes away; random
    rising numbers often fit several bases about equally, real files fit one. Mostly empty images are refused."""
    size=len(image);starts=values[1:-1]
    if len(starts)<2*MIN_TABLE_FILES or image.count(0)>size*0.6:return None
    probe=sorted(starts)[-4:]  # a cheap filter before every file is checked
    scores=[]
    for n,base in enumerate(range(8,size-values[-1]+1,8)):
        if n%65536==0:check()
        if any(image[base+v-1] for v in probe):continue
        scores.append((sum(1 for v in starts if not image[base+v-1]),base))
    if not scores:return None
    score,base=max(scores)
    rival=max((s for s,b in scores if abs(b-base)>16),default=0)
    return base if score>=0.6*len(starts) and score>=2*rival else None


def _boot_data(segments, bss, size):
    """Gaps between segments that the boot loader already copied to RAM: everything from the first segment's start up
    to the .bss its entry code clears is the program's initialised data.

    A puzzle game's import ended its last code segment 0x2b0 KB short of the .bss its entry code clears, and 180 KB of
    tables between, pointed at only by other data, stayed unknown: no function names them.
    """
    code = sorted((s for s in segments if s['rom_end'] > s['rom_start']), key=lambda s: s['rom_start'])
    if bss is None or not code:
        return []
    first = code[0]
    base = first['vram']-first['rom_start']
    end = bss-base
    # The N64 boot code copies 1 MiB; a .bss further off means the game loads the rest itself.
    if not first['rom_start'] < end <= min(size, first['rom_start']+BOOT_COPY):
        return []
    result, at = [], first['rom_start']
    for lo, hi in sorted((s['rom_start'], s['rom_end']) for s in code)+[(end, end)]:
        if at < min(lo, end):
            result.append(dict(first, rom_start=at, rom_end=min(lo, end), vram=base+at,
                               continued='Before the .bss the entry code clears: initialised data the boot loader '
                                         'copies to RAM with the program.'))
        at = max(at, hi)
    return result


def _continuations(segments, functions, symbols, assets, size):
    """Bytes right after a code segment that load with it, though the import's segment stops short of them.

    An import can end a segment at its last code and leave what follows as raw bytes: the RSP microcode a game links
    between two code ranges, or the `.data` after its last function. A packed shooter's first two segments share
    one ROM-to-RAM offset with 12.5 KB of microcode between them, and its code reads 26 KB of data past its second.
    A gap that ends where the next segment starts at the same offset loads with both; a gap the game's own
    relocations and symbols point into loads with the segment before it, up to the last address they name before a
    MAX_REFERENCE_GAP stretch they never name (.bss) or a recognised asset (plus what lies before that asset, within
    CONTINUATION_SLACK). Each becomes a mapping marked
    `continued`, so references and symbols there resolve; nothing else about the segment changes.
    """
    code = sorted((s for s in segments if s['rom_end'] > s['rom_start']), key=lambda s: s['rom_start'])
    if not code:
        return []
    claimed = sorted((s['rom_start'], s['rom_end']) for s in segments)
    vram_ranges = [(s['vram'], s['vram']+s['rom_end']-s['rom_start']) for s in segments]
    addresses = sorted({a for f in functions for _, _, a in f.get('relocs', ())}
                       | {s['address'] for s in symbols if s.get('kind') not in ('bss', 'function', 'func')})
    ends = {s['address']: s['address']+(s.get('size') or 0) for s in symbols}
    asset_starts = sorted(a['offset'] for a in assets if a.get('confidence') == 'validated')
    result = []
    for s in code:
        lo = s['rom_end']
        if any(a <= lo < b for a, b in claimed):
            continue
        hi = min([a for a, _ in claimed if a > lo] or [size])
        if hi <= lo:
            continue
        base = s['vram'] - s['rom_start']
        follower = next((t for t in code if t['rom_start'] == hi), None)
        if follower and follower['vram'] - follower['rom_start'] == base:
            reason = (f"Between {s['name']} and {follower['name']}, which load at one ROM-to-RAM offset: "
                      'these bytes load with them.')
            result.append(dict(s, rom_start=lo, rom_end=hi, vram=base+lo, continued=reason))
            continue
        # The data stops at the first asset recognised after it, and at the first long stretch the code never
        # names: past it, the addresses are its .bss, which takes no ROM bytes.
        after = bisect.bisect_right(asset_starts, lo)
        limit = min(hi, asset_starts[after] if after < len(asset_starts) else hi)
        def named_at(base, lo=lo, limit=limit):
            named, reach = [], base+lo
            for a in addresses[bisect.bisect_left(addresses, base+lo):bisect.bisect_left(addresses, base+limit)]:
                if any(v <= a < w for v, w in vram_ranges):
                    continue
                if a - reach > MAX_REFERENCE_GAP:
                    break
                named.append(a)
                reach = max(reach, ends.get(a, a+1), a+1)
            return named, reach
        owner = 'the segment'
        name_base = base
        named, reach = named_at(base)
        # A game that runs a segment through the TLB at its physical address names its data there: one N64 game's
        # jump tables and floats after its 45 KB overlay are read at 0x0020A810, not 0x8020A810.
        if not named and base+lo >= 0x80000000:
            aliased, reached = named_at(base-0x80000000)
            if len(aliased) >= ALIAS_REFERENCES:
                named, reach, name_base = aliased, reached, base-0x80000000
        # A packed model-and-level game's second segment runs from a relocated copy, while the 160 KB of data after
        # it stays where the boot code loaded it: the first segment's offset, which 687 of its addresses name.
        boot = code[0]['vram'] - code[0]['rom_start']
        if not named and boot != base:
            named, reach = named_at(boot)
            if len(named) < BOOT_REFERENCES:
                continue
            base, name_base, owner = boot, boot, code[0]['name']
        if not named:
            continue
        end = min(limit, reach-name_base)
        end = limit if limit-end <= CONTINUATION_SLACK else min(limit, (end+15) & ~15)
        reason = (f"Past the end of {s['name']}, and the code references it ({len(named)} addresses): "
                  f"data that loads with {owner}, at its ROM-to-RAM offset.")
        result.append(dict(s, rom_start=lo, rom_end=end, vram=base+lo, continued=reason))
    return result


def _decoded_program_clues(assets, size):
    """The decoded copy of each packed program the analysis image carries: what no function or symbol covers there is
    the program's data, which loads with it. Only bytes nothing else explains take it: text and loose code keep theirs.

    An import appends a packed program's decoded bytes to its working image and maps the code it finds; a 2-D party
    game's 0.8 MB program left 348 KB of its tables after the last function unknown. A clue, not an asset, so formats
    inside the copy are still looked for and preferred.
    """
    clues = []
    for asset in assets:
        start = (asset.get('resource_fields') or {}).get('expanded_image_offset')
        expanded = (asset.get('compression') or {}).get('expanded_bytes')
        if start is None or not expanded or not 0 <= start < start+expanded <= size:
            continue
        clues.append(dict(offset=start, size=expanded, confidence='tentative', label='Decoded program image', decoded_program=True,
                          reason=f"The decoded copy of the packed program at {asset['offset']:#x}: bytes no function "
                                 'or symbol covers are its data, which loads with it.'))
    return clues


def _instructions(code, address, capstone):
    """Whether `code` is wholly instructions with a jump or branch in it: code that no function covers.

    Bytes inside a segment that no function, symbol or asset claims are either data between functions (a few floats or
    pointers, which on MIPS also decode) or code the function list missed (a game's entry routine before its first
    function, a function after another's end). Every byte decoding, and a control transfer among them, tells the second.
    `capstone` is the processor's (architecture, mode), Arch.capstone.
    """
    import capstone as cs
    if not capstone or not MIN_LOOSE_CODE <= len(code) <= MAX_LOOSE_CODE:
        return False
    md = cs.Cs(*capstone)
    md.detail = True
    decoded = transfers = 0
    for insn in md.disasm(code, address):
        decoded += insn.size
        transfers += any(insn.group(g) for g in (cs.CS_GRP_JUMP, cs.CS_GRP_CALL, cs.CS_GRP_RET, cs.CS_GRP_BRANCH_RELATIVE))
    return decoded == len(code) and transfers > 0


def analyse(image, segments, functions, symbols, *, big_endian=True, progress=lambda _: None, check=lambda: None, ranges=(), assets=(),
            header=(), capstone=None, bss=None):
    """Partition the entire image, retaining overlapping mappings rather than choosing an overlay.

    `header` is the console's fixed layout at the image's start ((start, end, label), Console.rom_header: the N64's
    cartridge header and IPL3), bytes the console reads and the game never does: recorded, not unknown.
    `capstone` is the processor's (architecture, mode), to tell loose code inside a segment from data.

    Large anonymous spans are display pages, not inferred asset boundaries. Function
    references use imported relocation targets, including interior addresses.
    """
    size = len(image)
    # A split can leave a segment with no bytes (a racing game's "main" ended where it began): it maps nothing.
    segments = [dict(s) for s in segments if s['rom_start'] != s['rom_end']]
    for s in segments:
        if not 0 <= s['rom_start'] < s['rom_end'] <= size:
            raise ValueError('A segment exceeds the analysis image. Reimport the project before scanning.')
    continued = _continuations(segments, functions, symbols, assets, size) + _boot_data(segments, bss, size)
    segments += continued
    by_address=sorted(segments,key=lambda s:s['vram'])
    addresses=[s['vram'] for s in by_address]
    furthest=[]
    for s in by_address:furthest.append(max(furthest[-1] if furthest else 0,s['vram']+s['rom_end']-s['rom_start']))

    @lru_cache(maxsize=8192)
    def lookup(address):
        result=[]
        i=bisect.bisect_right(addresses,address)-1
        while i>=0 and furthest[i]>address:
            s=by_address[i]
            if address<s['vram']+s['rom_end']-s['rom_start']:
                result.append(dict(segment=s['name'],rom=s['rom_start']+address-s['vram']))
            i-=1
        return result

    identity = hashlib.sha256(image).hexdigest()
    conflicts = []
    cuts = {0, size, *range(0, size, PAGE_BYTES)}
    events = {}

    def span(lo, hi, kind, record):
        if not 0 <= lo < hi <= size:return
        cuts.update((lo, hi))
        events.setdefault(lo, []).append((True, kind, record))
        events.setdefault(hi, []).append((False, kind, record))

    for i, r in enumerate(ranges):span(r['start'],r['end'],'transfer',i)
    header = [h for h in header if 0 <= h[0] < h[1] <= size]
    for i, h in enumerate(header):span(h[0], h[1], 'header', i)
    for i, s in enumerate(segments):span(s['rom_start'], s['rom_end'], 'mapping', i)
    for i, f in enumerate(functions):
        check()
        if f.get('rom_offset') is not None:span(f['rom_offset'], f['rom_offset']+f['size'], 'function', i)
    symbol_spans = []
    for s in symbols:
        check()
        if s['kind'] in ('function','func','bss') or not s['size']:continue
        mappings = lookup(s['address'])
        if len(mappings) > 1:
            # Splat's per-bank symbol names append the segment after its VRAM.
            # Generic labels still have every plausible mapping.
            suffix = re.fullmatch(r'[^_]+_([0-9A-Fa-f]{8})_(.+)', s['name'])
            if suffix and int(suffix[1],16) == s['address']:
                scoped = [m for m in mappings if m['segment'] == suffix[2]]
                if len(scoped) == 1:
                    mappings = scoped
        for m in mappings:
            lo, hi = m['rom'], m['rom']+s['size']
            seg = next(v for v in segments if v['name']==m['segment'] and v['rom_start']<=lo<v['rom_end'])
            if hi > seg['rom_end']:continue
            entry = dict(s, segment=m['segment'], ambiguous=len(mappings)>1)
            symbol_spans.append(entry)
            span(lo, hi, 'symbol', len(symbol_spans)-1)
    assets = [*assets, *_archive_clues(image, check)]
    clues = [dict(asset) for asset in assets] + _decoded_program_clues(assets, size)
    asset_starts = sorted(c['offset'] for c in assets)
    asset_ends = []
    for c in sorted(assets,key=lambda c:c['offset']):
        asset_ends.append(max(asset_ends[-1] if asset_ends else 0,c['offset']+c['size']))
    for clue in clues:
        cuts.update((clue["offset"],clue["offset"]+clue["size"]))
    budget = [MAX_STREAM_PROBES,MAX_DECODE_PROBES,MAX_STREAM_EXPANSION,MAX_LZ_EXPANSION]
    format_limit=False;contained_end=0
    # Scan each byte once, including headers straddling a display page.
    for lo in range(0, size, PAGE_BYTES):
        check()
        for hit in HEADERS.finditer(image,lo,min(size,lo+PAGE_BYTES+16)) if not format_limit else ():
            if hit.start() >= lo+PAGE_BYTES:break
            asset_index=bisect.bisect_right(asset_starts,hit.start())-1
            if hit.start()<contained_end or asset_index>=0 and hit.start()<asset_ends[asset_index]:continue
            if len(clues)-len(assets)>=MAX_FORMAT_CLUES:
                format_limit=True;break
            clue = _clue(image, hit.start(), budget)
            if clue:
                clues.append(clue)
                cuts.add(clue['offset'])
                if clue.get('size'):
                    cuts.add(clue['offset']+clue['size'])
                    if clue['confidence']=='validated':contained_end=max(contained_end,clue['offset']+clue['size'])
        progress(dict(phase='Reading image',done=min(size,lo+PAGE_BYTES),total=size))
    # After the signature scan, so a format header inside a table's file is still found and preferred.
    validated_spans = [(c['offset'], c['offset']+c['size']) for c in assets
                       if c.get('confidence') == 'validated' and c.get('size')]
    for clue in _offset_table_clues(image, functions, big_endian, check, validated_spans):
        clues.append(clue);cuts.update((clue['offset'],clue['offset']+clue['size']))
    for i,c in enumerate(clues):
        span(c['offset'],min(size,c['offset']+c.get('size',16)),'clue',i)
    # Runs of fill nothing else claims become their own rows, so padding inside an unexplained page is counted as
    # padding (the kit's ledger: holes of zero or 0xFF fill are padding, the rest unknown).
    claimed = sorted([(f['rom_offset'], f['rom_offset']+f['size']) for f in functions if f.get('rom_offset') is not None]
                     + [(c['offset'], c['offset']+c.get('size',16)) for c in clues])
    claimed_starts = [c[0] for c in claimed]
    claimed_ends = []
    for c in claimed:claimed_ends.append(max(claimed_ends[-1] if claimed_ends else 0, c[1]))
    for hit in FILL.finditer(image):
        lo, hi = hit.span()
        i = bisect.bisect_left(claimed_starts, hi)-1
        if i >= 0 and claimed_ends[i] > lo:continue
        if len(cuts) > MAX_FILL_CUTS:break
        cuts.update((lo, hi))
    ordered = sorted(cuts)
    active = {k:set() for k in ('mapping','function','symbol','clue','transfer','header')}
    rows = []
    for lo, hi in zip(ordered, ordered[1:]):
        check()
        for add, kind, idx in events.get(lo, []):
            (active[kind].add if add else active[kind].discard)(idx)
        maps = [dict(segment=segments[i]['name'],address=segments[i]['vram']+lo-segments[i]['rom_start'])
                for i in sorted(active['mapping'])]
        syms = [symbol_spans[i] for i in sorted(active['symbol'])]
        owners = [functions[i]['name'] for i in sorted(active['function'])]
        sample = image[lo:min(hi,lo+SAMPLE_BYTES)]
        counts = Counter(sample)
        entropy = round(-sum((n/len(sample))*math.log2(n/len(sample)) for n in counts.values()), 2) if sample else 0
        # A validated child can start inside another asset's source range. Give it its own usable preview.
        # At the same start, a recognized image or sound is more useful than the generic compressed block.
        evidence = sorted((clues[i] for i in sorted(active['clue'])),
                          key=lambda c: (c['confidence']!='validated', c['offset']!=lo,
                                         c.get('kind') == 'compressed'))
        if active['transfer']:
            count = len(active['transfer'])
            if count == 1:
                transfer = ranges[next(iter(active['transfer']))]
                reason = f"Call arguments describe ROM {transfer['start']:#x}–{transfer['end']:#x} (exclusive); may contain code or assets."
            else:
                reason = f'{count} possible loader source ranges overlap; inspect the loader chains for each extent.'
            evidence.append(dict(label='Loader source range', confidence='inferred', reason=reason))
        kind, confidence = 'unknown', 'unknown'
        validated = [e for e in evidence if e.get('confidence') == 'validated' and ('preview_settings' in e or 'kind' in e)]
        if owners and validated:
            # The function list and a validated asset both claim these bytes; code wins the label, but one of the
            # two is wrong (the kit's ledger drops the later claim and lists it: here both stay, as a conflict).
            conflicts.append(dict(start=lo, end=hi, size=hi-lo, functions=owners,
                                  asset=validated[0].get('label') or validated[0].get('kind')))
            evidence.append(dict(label='Conflicting claims', confidence='tentative',
                                 reason=f"Function {owners[0]} covers bytes a validated {validated[0].get('kind') or 'asset'} also claims. "
                                        'Check the function\'s boundary or the asset\'s extent.'))
        if active['header'] and not owners:
            kind, confidence = 'rom header', 'recorded'
            evidence.append(dict(label=header[min(active['header'])][2], confidence='recorded',
                                 reason="The console's fixed layout at the image's start: read by the console, not the game."))
        elif owners:kind, confidence = 'code', 'recorded'
        elif any('preview_settings' in e for e in evidence):
            asset=next(e for e in evidence if 'preview_settings' in e)
            kind,confidence=asset['kind'],asset['confidence']
        elif syms:
            kind, confidence = ('strings' if all(s['kind']=='string' for s in syms) else 'data'), 'recorded'
            if any(s['ambiguous'] for s in syms):confidence = 'tentative'
        elif any('kind' in e for e in evidence):
            clue=next(e for e in evidence if 'kind' in e);kind,confidence=clue['kind'],clue['confidence']
        elif sample and len(counts)==1 and sample[0] in (0, 0xff) and image[lo:hi].count(sample[:1]) == hi-lo:
            # The whole range, not only its sample, is one fill byte: padding, as the kit's ledger fills holes.
            kind, confidence = 'padding', 'validated'
        elif sample and len(counts)==1:
            # This is a sample clue, never a claim that the whole range is padding.
            kind, confidence = 'repeated bytes', 'tentative'
        elif STRINGS.search(sample):kind, confidence = 'strings', 'tentative'
        continued = [segments[i]['continued'] for i in sorted(active['mapping']) if segments[i].get('continued')]
        if continued:
            evidence.append(dict(label='Loads with its segment', confidence='tentative', reason=continued[0]))
            if kind == 'unknown':kind, confidence = 'data', 'tentative'
        elif kind == 'unknown' and maps:
            # Inside a segment, so loaded with the program: a 9 MB N64 game left its entry routine, a function the
            # list missed and a few hundred bytes of floats and pointers between functions as unknown.
            segment = maps[0]['segment']
            if _instructions(image[lo:hi], maps[0]['address'], capstone):
                kind, confidence = 'code', 'tentative'
                evidence.append(dict(label='Instructions no function covers', confidence='tentative',
                                     reason=f'Every byte decodes as instructions, with jumps or branches, inside {segment}. '
                                            'The function list may have missed a function here.'))
            else:
                kind, confidence = 'data', 'tentative'
                evidence.append(dict(label='Loads with its segment', confidence='tentative',
                                     reason=f'Inside {segment}, between what its functions and symbols cover.'))
        if kind == 'unknown' and any(e.get('decoded_program') for e in evidence):
            kind, confidence = 'data', 'tentative'
        if not owners:
            if STRINGS.search(sample):evidence.append(dict(label='Text',confidence='tentative',reason='Printable, NUL-terminated text in the sample.'))
            if entropy >= 7.5:evidence.append(dict(label='High entropy',confidence='tentative',reason='Could be compressed, encrypted or dense raw data. Entropy alone cannot identify a format.'))
        rows.append(dict(id=f'{lo:x}-{hi:x}',start=lo,end=hi,size=hi-lo,kind=kind,confidence=confidence,
                         mappings=maps,symbols=syms,functions=owners,evidence=evidence,entropy=entropy,
                         sampled_bytes=len(sample),references=[],pointers=[],
                         detected_asset=next((e for e in evidence if 'preview_settings' in e),None),
                         archive_path=next((e['archive_path'] for e in evidence if 'archive_path' in e and e['confidence']!='rejected'),None)))
    starts = [r['start'] for r in rows]

    def region(offset):
        i = bisect.bisect_right(starts,offset)-1
        return rows[i] if i>=0 and offset<rows[i]['end'] else None

    # Keep instruction and overlay provenance. Cross-overlay candidates are useful
    # leads but are not reported as certain uses of the same runtime address.
    for n, f in enumerate(functions):
        check()
        source = [s for s in segments if f.get('rom_offset') is not None and
                  s['rom_start'] <= f['rom_offset'] < s['rom_end']]
        source_names = {s['name'] for s in source}
        for off, rtype, address in f.get('relocs', []):
            mappings = lookup(address)
            local = [m for m in mappings if m['segment'] in source_names]
            chosen = local or mappings
            for m in chosen:
                row = region(m['rom'])
                if row is None:continue
                row['references'].append(dict(function=f['name'],instruction=f['vram']+off,
                    target=address,offset=m['rom'],segment=m['segment'],relocation=rtype,
                    confidence='recorded' if len(chosen)==1 else 'tentative',
                    reason='Imported address reference' if len(chosen)==1 else 'Address has multiple possible overlay mappings'))
        progress(dict(phase='Linking function references',done=n+1,total=len(functions)))
    fmt = '>I' if big_endian else '<I'
    for n,row in enumerate(rows):
        check()
        progress(dict(phase='Inspecting data clues',done=n+1,total=len(rows)))
        if row['kind']=='code':continue
        lo, hi = row['start'], row['end']
        # Aligned pointer words provide a second hop, never transitive proof of use.
        raw = image[(lo+3)//4*4:min(hi,lo+SAMPLE_BYTES)]
        raw = raw[:len(raw)//4*4]
        pointer_count = 0
        for j, (address,) in enumerate(struct.iter_unpack(fmt,raw)):
            maps = lookup(address) if address not in (0,0xffffffff) else []
            if maps:
                pointer_count += 1
                if len(row['pointers'])<32:
                    row['pointers'].append(dict(at=(lo+3)//4*4+j*4,target=address,
                                               destinations=[dict(m,region=region(m['rom'])['id']) for m in maps if region(m['rom'])]))
        if pointer_count >= 4 and pointer_count >= len(raw)//8:
            row['evidence'].append(dict(label='Possible pointer table',confidence='tentative',reason=f'{pointer_count} sampled aligned words point into mapped regions; integer coincidences remain possible.'))
            if row['kind']=='unknown':row.update(kind='pointer table',confidence='tentative')
        row['reference_count'] = len(row['references'])
    runtime=[]
    runtime_refs=sorted((address,f['name'],f['vram']+off) for f in functions for off,_,address in f.get('relocs',[]))
    runtime_addresses=[ref[0] for ref in runtime_refs]
    for symbol in symbols:
        if symbol['kind']!='bss':continue
        check()
        lo=bisect.bisect_left(runtime_addresses,symbol['address'])
        hi=bisect.bisect_left(runtime_addresses,symbol['address']+symbol['size'])
        refs=[dict(function=name,instruction=at,target=address) for address,name,at in runtime_refs[lo:hi]]
        runtime.append(dict(symbol,references=refs))
    # Display pages cut one overlap into several rows: report each overlap once.
    merged = []
    for c in conflicts:
        if merged and merged[-1]['end'] == c['start'] and merged[-1]['functions'] == c['functions'] and merged[-1]['asset'] == c['asset']:
            merged[-1].update(end=c['end'], size=c['end']-merged[-1]['start'])
        else:merged.append(c)
    conflicts = merged
    totals = Counter()
    kinds = Counter()
    for row in rows:
        row['reference_count'] = len(row['references'])
        kinds[row['kind']] += row['size']
        totals['recorded' if row['confidence'] in ('recorded','validated') else 'unknown' if row['confidence']=='unknown' else 'tentative'] += row['size']
    return dict(schema=1,image_hash=identity,size=size,regions=rows,runtime_symbols=runtime,totals=dict(totals),kinds=dict(kinds),conflicts=conflicts,complete=True,
                decoder_probes=MAX_STREAM_PROBES-budget[0],media_probes=MAX_DECODE_PROBES-budget[1],format_limit=format_limit,
                note=('Media-validation budget reached; additional media headers were not classified. ' if not budget[1] else '')+('Format-candidate limit reached; additional signatures were not inspected. ' if format_limit else '')+'Coverage describes the analysis image, which may include expanded code. Recorded labels come from the import; validated labels confirm a bounded stream or asset structure, not runtime use. Anonymous spans are display pages, not asset boundaries. References can be incomplete; no references found does not mean unused. Pointer chains are leads, not proven data flow. Entropy and pointer sampling examine at most 4 KiB per region. No code or matching status is changed.')
