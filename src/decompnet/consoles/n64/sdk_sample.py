"""The SDK's sample audio manager, offered as a starting source for its DMA callback.

Many N64 games copied the audio manager of the SDK's sample programs. That file is not libultra, so library detection
and `app/library_units.py` (which reads ultralib's own files) never name it. Its three list functions are `dmaNew`
(returns the callback), `dmaCallBack` and `clearAudioDMA`; the callback keeps a list of buffers that each hold a slice
of the sample bank, reuses one that covers the request, and otherwise takes a free one and starts an `osPiStartDma`.

A player that matched it by hand began from the sample's structure, written with the project's own symbols, and it was
exact at the first compile under SN's GCC 2.7.2 (the saved best of the machine's drafts stood far off, after many
attempts). `recognise` finds the callback from what the target does and reads the project's symbols out of it, and
`sources` writes the sample's structure with them. Nothing here is the SDK's text: the function is written from what
it does, with the names and offsets the target itself shows.

What identifies the callback (every one is needed, none alone):
- calls to `osVirtualToPhysical`, `alUnlink`, `alLink` and `osPiStartDma`, named by library detection;
- an `andi reg, reg, 1`: the odd-address adjustment of the device address;
- a store of one constant (0x200 here, 0x400 in other copies) at 0x14($sp): the DMA size, which is also the buffer
  length the loop adds to each buffer's start;
- the list's two heads, adjacent words (first used, first free), loaded and stored; the frame counter (loaded only),
  the pending-request count (loaded and stored) and a table of 0x18-byte request records indexed by that count.
An optional count check ("too many requests": a message pointer store and a deliberate write to address zero) is
kept as the target has it: before the request, after it, or both.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

R_MIPS_26, R_MIPS_HI16, R_MIPS_LO16 = 4, 5, 6
CALLS = ('osVirtualToPhysical', 'alUnlink', 'alLink', 'osPiStartDma')
AUTOMATIC = re.compile(r'^(?:D|func|jtbl|L)_[0-9A-Fa-f]{6,8}$')
SN_272 = ('sn-n64-272-0006', 'sn-n64-272-0004', 'sn-n64-272-0001')
SN_272_FLAGS = (['-G0', '-mips3', '-O2', '-mgas', '-meb', '-mhard-float'], ['-G8', '-mips2', '-O2'])


@dataclass
class Layout:
    """What the target says about the callback: the project's symbols and the constants it uses."""
    state: str          # the list's state symbol
    pad: int            # bytes before the first-used head in that symbol
    frame: str          # the frame counter
    pending: str        # the pending-request count
    records: str        # the table of 0x18-byte request records
    queue: str          # the message queue the request names
    length: int         # the buffer length and DMA size
    message: str = ''   # the debug message pointer and the text it is given (an optional check)
    text: str = ''
    limit: int = 0      # the count the check compares with
    checks: int = 0     # how many times the check appears (0, 1 or 2)
    calls: dict = field(default_factory=dict)


def _fields(word):
    return word >> 26, (word >> 21) & 31, (word >> 16) & 31, word & 0xFFFF


def _known(name_at, address):
    """(name, offset) of a symbol the project has named or at least placed, else None."""
    name, offset = name_at(address)
    return (name, offset) if name else None


WRITES_RT = {0x08, 0x09, 0x0A, 0x0B, 0x0C, 0x0D, 0x0E, 0x20, 0x21, 0x23, 0x24, 0x25}


def _accesses(words, relocs):
    """(loads, stores, addresses taken) in code order, each (offset, address, register): the word loads and stores of
    data, and `addiu` of a symbol's address. A register that holds a symbol's address (`lui`/`addiu` with a relocation)
    is followed to the loads and stores through it (`lw $s0, 8($s2)` is a read of the symbol plus 8). The delay slot of
    a plain `j` does not carry to the code after it: that code is reached from elsewhere."""
    located = {o: (k, a) for o, k, a in relocs if k in (R_MIPS_HI16, R_MIPS_LO16)}
    held, loads, stores, addresses = {}, [], [], []
    saved = None
    for at, word in enumerate(words):
        offset = at * 4
        op, rs, rt, imm = _fields(word)
        kind, address = located.get(offset, (None, None))
        if op == 0x0F and kind == R_MIPS_HI16:
            held[rt] = address
        elif op == 0x09 and kind == R_MIPS_LO16:
            held[rt] = address
            addresses.append((offset, address, rt))
        elif op in (0x23, 0x2B):
            if kind == R_MIPS_LO16:
                where = address
            elif rs in held:
                where = held[rs] + (imm - 0x10000 if imm & 0x8000 else imm)
            else:
                where = None
            if where is not None:
                (loads if op == 0x23 else stores).append((offset, where, rt))
            if op == 0x23:
                held.pop(rt, None)
        elif op == 0 and word & 0x3F not in (0x08, 0x18, 0x19, 0x1A, 0x1B):
            held.pop((word >> 11) & 31, None)
        elif op in WRITES_RT:
            held.pop(rt, None)
        if op == 2:
            saved = dict(held)  # a plain `j`: the delay slot's own writes are dropped after it
        elif saved is not None and op != 2:
            held, saved = saved, None
    return loads, stores, addresses


def recognise(words, relocs, name_at) -> Layout | None:
    """The callback's layout, or None for any other function. `words`: the target's instructions; `relocs`:
    [(offset, type, address)] as a ROM target has them; `name_at(address)`: (name, offset) in the project's symbols."""
    if not 40 <= len(words) <= 140 or not relocs:
        return None
    named = {}
    for offset, kind, address in relocs:
        if kind == R_MIPS_26:
            name, at = name_at(address)
            if at == 0:
                named[name] = address
    if not all(name in named for name in CALLS):
        return None
    if not any(_fields(w)[0] == 0x0C and _fields(w)[3] == 1 for w in words):
        return None
    loads, stores, addresses = _accesses(words, relocs)
    if not loads:
        return None
    used = loads[0][1]
    free = used + 4
    loaded = {a for _, a, _ in loads}
    stored = {a for _, a, _ in stores}
    if free not in loaded or free not in stored or used not in stored:
        return None
    others = (loaded & stored) - {used, free}
    frames = loaded - stored - {used, free}
    if len(others) != 1 or len(frames) != 1:
        return None
    pending, frame = others.pop(), frames.pop()

    def stored_from(offset, register):
        """The nearest instruction before `offset` that sets `register`: (word, relocated address or None)."""
        located = {o: a for o, k, a in relocs if k == R_MIPS_LO16}
        for at in range(offset - 4, -1, -4):
            word = words[at // 4]
            op, rs, rt, imm = _fields(word)
            if op in (0x09, 0x0D, 0x23, 0x0F, 0x0A, 0x0B, 0x0C) and rt == register:
                return word, located.get(at)
            if op == 0 and (word >> 11) & 31 == register:
                return word, None
        return None, None

    queue = size = None
    for at, word in enumerate(words):
        op, rs, rt, imm = _fields(word)
        if op == 0x2B and rs == 29 and imm == 0x18:
            queue = stored_from(at * 4, rt)[1]
        elif op == 0x2B and rs == 29 and imm == 0x14:
            source, _ = stored_from(at * 4, rt)
            if source is not None and _fields(source)[0] in (0x09, 0x0D) and _fields(source)[1] == 0:
                size = _fields(source)[3]
    if queue is None or not size or size & (size - 1) or size < 0x100:
        return None
    message = text = None
    checks = 0
    for offset, address, register in stores:
        if address not in loaded and address not in (used, free, pending):
            if message not in (None, address):
                return None
            message = address
            checks += 1
            text = stored_from(offset, register)[1] or text
    spare = {a for _, a, _ in addresses if not used - 0x40 <= a <= free} - {queue, text}
    if len(spare) != 1:
        return None
    records = spare.pop()
    limit = next((_fields(w)[3] for w in words if _fields(w)[0] == 0x0A), 0)
    if checks and (text is None or not limit or checks > 2):
        return None
    base = _known(name_at, used - 4)
    if base and base[1] == 0 and not AUTOMATIC.match(base[0]):
        state, pad = base[0], 4
    else:
        state, pad = (base_at := name_at(used))[0], base_at[1]
    names = {}
    for key, address in (('frame', frame), ('pending', pending), ('records', records), ('queue', queue),
                         ('message', message), ('text', text)):
        if address is None:
            names[key] = ''
            continue
        name, at = name_at(address)
        if at != 0:
            return None
        names[key] = name
    return Layout(state=state, pad=pad, length=size, limit=limit, checks=checks, calls=named, **names)


HEAD = '''typedef struct SampleDmaBuffer {
    struct SampleDmaBuffer *next;
    struct SampleDmaBuffer *prev;
    s32 startAddr;
    u32 lastFrame;
    char *ptr;
} SampleDmaBuffer;

typedef struct {
    char pad[@PAD@];
    SampleDmaBuffer *firstUsed;
    SampleDmaBuffer *firstFree;
} SampleDmaState;

typedef struct { char pad[0x18]; } SampleIoMesg;

extern SampleDmaState @STATE@;
extern s32 @PENDING@;
extern u32 @FRAME@;
extern char @QUEUE@[];
extern SampleIoMesg @RECORDS@[];
@CHECKDECLS@
s32 osVirtualToPhysical(void *);
void alLink(void *, void *);
void alUnlink(void *);
s32 osPiStartDma(void *, s32, s32, u32, void *, u32, void *);

'''

CHECK = '''    if (@PENDING@ >= @LIMIT@) {
        @MESSAGE@ = @TEXT@;
        *(s32 *)0 = -1;
    }
'''

BODY = '''s32 @NAME@(s32 addr, s32 len, void *state) {
    void *freeBuffer;
    s32 delta = 0;
    SampleDmaBuffer *dmaPtr;
    SampleDmaBuffer *lastDmaPtr;
    s32 addrEnd;
    s32 buffEnd;

    lastDmaPtr = 0;
    dmaPtr = @STATE@.firstUsed;
    addrEnd = addr + len;
    while (dmaPtr) {
        buffEnd = dmaPtr->startAddr + @LENGTH@;
        if (dmaPtr->startAddr > addr) {
            break;
        } else if (addrEnd <= buffEnd) {
            dmaPtr->lastFrame = @FRAME@;
            freeBuffer = dmaPtr->ptr + addr - dmaPtr->startAddr;
            return osVirtualToPhysical(freeBuffer);
        }
        lastDmaPtr = dmaPtr;
        dmaPtr = dmaPtr->next;
    }
    dmaPtr = @STATE@.firstFree;
    if (!dmaPtr) {
        return osVirtualToPhysical(@STATE@.firstUsed);
    }
    @STATE@.firstFree = dmaPtr->next;
    alUnlink(dmaPtr);
    if (lastDmaPtr) {
        alLink(dmaPtr, lastDmaPtr);
    } else if (@STATE@.firstUsed) {
        lastDmaPtr = @STATE@.firstUsed;
        @STATE@.firstUsed = dmaPtr;
        dmaPtr->next = lastDmaPtr;
        dmaPtr->prev = 0;
        lastDmaPtr->prev = dmaPtr;
    } else {
        @STATE@.firstUsed = dmaPtr;
        dmaPtr->next = 0;
        dmaPtr->prev = 0;
    }
@BEFORE@    freeBuffer = dmaPtr->ptr;
    delta = addr & 1;
    addr -= delta;
    dmaPtr->startAddr = addr;
    dmaPtr->lastFrame = @FRAME@;
    osPiStartDma(&@RECORDS@[@PENDING@++], 0, 0, addr, freeBuffer, @LENGTH@, @QUEUE@);
@AFTER@    return osVirtualToPhysical(freeBuffer) + delta;
}
'''


def _fill(text, values):
    for key, value in values.items():
        text = text.replace(f'@{key}@', value)
    return text


def sources(layout: Layout, name: str) -> list[str]:
    """The callback written with the target's symbols: one text, or when the count check appears once (its place is
    not known) a text for each place."""
    values = {'NAME': name, 'PAD': hex(layout.pad) if layout.pad else '0', 'STATE': layout.state,
              'PENDING': layout.pending, 'FRAME': layout.frame, 'QUEUE': layout.queue, 'RECORDS': layout.records,
              'LENGTH': hex(layout.length), 'LIMIT': str(layout.limit), 'MESSAGE': layout.message, 'TEXT': layout.text}
    if layout.pad == 0:
        values['PAD'] = '0'
    decls = (f'extern char *{layout.message};\nextern char {layout.text}[];\n' if layout.checks else '')
    head = _fill(HEAD, {**values, 'CHECKDECLS': decls})
    check = _fill(CHECK, values)
    places = {0: [('', '')], 1: [(check, ''), ('', check)], 2: [(check, check)]}[layout.checks]
    out = []
    for before, after in places:
        out.append(head + _fill(BODY, {**values, 'BEFORE': before, 'AFTER': after}))
    # (a zero-length pad array is not C: the state with its head first has no pad member)
    return [text.replace('    char pad[0];\n', '') for text in out]


def profiles(own) -> list[dict]:
    """Where the sample's source is judged: the function's own profile, then SN's GCC 2.7.2 builds with their usual
    flags (a game that copied the sample usually built it as it built the rest of its audio code)."""
    out = [{'toolchain': own['toolchain'], 'flags': list(own['flags'])}] if own.get('toolchain') else []
    for toolchain in SN_272:
        for flags in SN_272_FLAGS:
            item = {'toolchain': toolchain, 'flags': list(flags)}
            if item not in out:
                out.append(item)
    return out
