"""Materialize one freshly compiled, linked, exact MIPS entry for matching-only exports.

This is a build step, never a target-byte fallback. It runs the ordinary relocation
and constant-data judge on every compile, then emits the compiler's relocated code.
Other bodies and pool layout stay out of the entry's slot; original data is retained.
"""
import hashlib
import struct
from io import BytesIO

from elftools.elf.elffile import ELFFile

try:
    from decompnet.rom import match, split
    from decompnet.rom.symbols import Symbol, SymbolTable, layout_scopes
except ImportError:  # without decompdecomp, build.py only uses object_for
    match = split = Symbol = SymbolTable = None


def object_for(obj, name, code):
    """A minimal ELF32 relocatable entry, with the compiler object's ABI flags."""
    elf=ELFFile(BytesIO(obj))
    if elf.elfclass!=32 or elf['e_machine']!='EM_MIPS' or elf['e_type']!='ET_REL':
        raise ValueError('Entry extraction requires an ELF32 MIPS relocatable compiler object.')
    if not code or len(code)%4:raise ValueError('The compiled entry must contain complete instructions.')
    order='<' if elf.little_endian else '>';names=b'\0.text\0.symtab\0.strtab\0.shstrtab\0';strings=b'\0'+name.encode('ascii')+b'\0'
    data=bytearray(52);sections=[(0,0,0,0,0,0,0,0,0,0)]
    def section(label,kind,flags,payload,link=0,info=0,align=4,entsize=0):
        data.extend(bytes(-len(data)%align));at=len(data);data.extend(payload)
        sections.append((names.index(label.encode()+b'\0'),kind,flags,0,at,len(payload),link,info,align,entsize))
    section('.text',1,6,code)
    symbols=bytes(16)+struct.pack(order+'IIIBBH',1,0,len(code),0x12,0,1)
    section('.symtab',2,0,symbols,3,1,4,16);section('.strtab',3,0,strings,align=1);section('.shstrtab',3,0,names,align=1)
    data.extend(bytes(-len(data)%4));shoff=len(data)
    for s in sections:data.extend(struct.pack(order+'10I',*s))
    ident=bytearray(obj[:16]);ident[4]=1
    header=bytes(ident)+struct.pack(order+'HHIIIIIHHHHHH',1,8,1,0,0,shoff,elf['e_flags'],52,0,0,40,len(sections),4)
    data[:52]=header
    return bytes(data)


def verified_image_reader(root, manifest):
    """Read only unambiguous, explicitly mapped bytes from the verified original image."""
    image=(root/manifest['image']).read_bytes()
    if hashlib.sha1(image).hexdigest()!=manifest['sha1']:
        raise ValueError('Restore the verified game image before checking an entry.')
    ranges=[]
    for s in manifest['segments']:
        if s['kind'] != 'code':
            continue
        start, end = s['start'], s['end'] if s['end'] is not None else len(image)
        # A split can leave an empty code segment where raw data starts. It
        # contributes no readable bytes, but is not an invalid mapping.
        if start == end and 0 <= start <= len(image):
            continue
        ranges.append(dict(rom_start=start,rom_end=end,vram=s['vram']))
    ranges += manifest.get('data_mappings',[])
    for s in ranges:
        if not 0<=s['rom_start']<s['rom_end']<=len(image):
            raise ValueError('A reviewed data mapping exceeds the verified image.')
    def read(addr,n):
        hits=[s for s in ranges if s['vram']<=addr and addr+n<=s['vram']+s['rom_end']-s['rom_start']]
        offsets={s['rom_start']+addr-s['vram'] for s in hits}
        if len(offsets)>1:
            raise ValueError(f'Overlapping image mappings disagree about constant 0x{addr:08X} ({n} bytes).')
        if offsets:
            at=offsets.pop();return image[at:at+n]
        return None
    return image, read


def verify_target(image, manifest, fn, target):
    """Only the verified image, never a changed assembly file, supplies reference bytes."""
    offset=fn.get('rom')
    address=fn.get('vram')
    code=target.code
    if (not code or not isinstance(offset, int) or offset<0 or offset+len(code)>len(image)
            or image[offset:offset+len(code)]!=code):
        raise ValueError('The target assembly does not match the verified image at its recorded offset.')
    if (not isinstance(address, int) or target.vram!=address or not any(
            s['kind']=='code' and s['start']<=offset and offset+len(code)<=(s['end'] or len(image))
            and s['vram']+offset-s['start']==address for s in manifest['segments'])):
        raise ValueError('The target address does not match the verified image mapping.')


def shared_delay_target(image, manifest, fn, target):
    """Restore a shared delay slot omitted from splat's shorter assembly entry."""
    spec = fn.get('shared_delay')
    if not spec:
        return target
    size, offset, address = spec.get('size'), fn.get('rom'), fn.get('vram')
    if (type(size) is not int or size < 12 or size % 4 or type(offset) is not int or offset < 0
            or type(address) is not int or offset + size > len(image)
            or target.vram != address or target.code != image[offset:offset + size - 4]
            or not any(f.get('rom') == offset + size - 4 and f.get('vram') == address + size - 4
                       for f in manifest['functions'])
            or int.from_bytes(image[offset + size - 8:offset + size - 4],
                              'big' if manifest['big_endian'] else 'little') != 0x03e00008):
        raise ValueError('The shared delay-slot entry no longer matches the verified image and next function.')
    try:
        relocs = match.RomTarget.relocs_from_json(spec['relocs'])
    except (KeyError, TypeError, ValueError) as error:
        raise ValueError('The shared delay-slot relocation record is invalid.') from error
    return match.RomTarget(fn['name'], address, image[offset:offset + size], relocs,
                           manifest['big_endian'], manifest.get('gp') or 0)


def write(root, manifest, fn, path):
    """Rejudge the current compiled object against the verified image before extracting its entry."""
    image,read=verified_image_reader(root,manifest)
    table=SymbolTable([Symbol(n,a,0,'data') for n,a in manifest['symbols'].items()]+
                      [Symbol(d['name'],d['vram'],d.get('size',0),'data') for d in manifest.get('data',[])]+
                      [Symbol(n,a,0,'data') for n,a in manifest.get('labels',{}).items() if n not in manifest['symbols']]+
                      [Symbol(f['name'],f['vram'],0,'func') for f in manifest['functions']])
    table.scopes=layout_scopes(manifest.get('segments',[]))
    target=match.target_from_split(split.parse_function(root/fn['asm'],fn['seg'],manifest['big_endian']),table.resolve,
                                   manifest['big_endian'],manifest.get('gp') or 0)
    target=shared_delay_target(image,manifest,fn,target)
    verify_target(image,manifest,fn,target)
    name=fn.get('symbol') or fn['name']  # the C's name for it (export.py: splat's may be the automatic one)
    from decompnet.consoles import get

    console = get(manifest.get('platform'))
    linker = console.link_function if console.rust_desktop_judge else match.link
    obj = path.read_bytes()
    linked = linker(obj, name, target, table, read)
    if not linked.exact or linked.linked_code is None:
        raise ValueError('Entry extraction requires freshly verified exact code and data: '+'; '.join(linked.problems))
    if linked.missing_data_reads:
        details=', '.join(f'0x{addr:08X}–0x{addr+n:08X} ({n} bytes)' for addr,n in sorted(set(linked.missing_data_reads))[:16])
        raise ValueError(f'{name}: unverified constant reads: {details}. End addresses are exclusive. Supply reviewed data_mappings in build.json; do not guess a ROM address delta.')
    # The next independently emitted entry supplies the common delay word.
    code = linked.linked_code[:-4] if fn.get('shared_delay') else linked.linked_code
    path.write_bytes(object_for(obj,name,code))
    return linked, target
