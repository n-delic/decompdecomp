"""Verified neighbouring C as compiler context, never invented alignment padding.

An IDO entry can contain internal alignment directives. Compiling its real,
already-matched predecessors reproduces the placement; only the freshly judged
entry is exported, using the existing matching-only extraction path.
"""
import re
from io import BytesIO

from elftools.elf.elffile import ELFFile

from ..elfobj import _function_symbols

# Every auxiliary entry is linked and must be exact, so the cap only bounds the work: a unit starts at the file's
# 32-aligned start (predecessor_units.py), six functions back for a thread entry behind a 2,688-byte fault thread and
# eight back for the next function of another file (nine with the entry).
MAX_FUNCTIONS=16


def entries(obj):
    return _function_symbols(ELFFile(BytesIO(obj)))


_ADDRESS_NAME = re.compile(r'func_([0-9A-Fa-f]{8})')


def named_row(net, proj, name):
    row = net.project_store(proj['id']).one('SELECT * FROM functions WHERE project_id=? AND name=?', proj['id'], name)
    if row is not None:
        return row
    # A function the project has since renamed, spelled by its address as its assembly label still is: the linker
    # looks the body up by the object's own name, so the row keeps it. Only the one function starting there.
    if match := _ADDRESS_NAME.fullmatch(name):
        rows = net.project_store(proj['id']).all('SELECT * FROM functions WHERE project_id=? AND vram=? LIMIT 2',
                                                 proj['id'], int(match[1], 16))
        if len(rows) == 1:
            return dict(rows[0], name=name)
    # A rename regression judges proposed names before committing them to the database.
    # Resolve only through that trial table; ordinary unknown names remain unknown.
    trial = getattr(net, '_sym_override', {}).get(proj['id'])
    address = trial.resolve(name) if trial is not None else None
    if address is None:
        return None
    row = net.project_store(proj['id']).one('SELECT * FROM functions WHERE project_id=? AND vram=?', proj['id'], address)
    return dict(row, name=name) if row is not None else None


def verified(net, proj, fn, obj):
    """All auxiliary entries must be exact, matched, contiguous real predecessors."""
    if dict(proj).get('arch')!='mips':return None
    found=entries(obj)
    if not 2<=len(found)<=MAX_FUNCTIONS or fn['name'] not in found or not net.is_rom(proj):return None
    ordered=sorted(found,key=lambda name:found[name][1])
    if ordered[-1]!=fn['name']:return None
    section,start,size=found[fn['name']]
    if size!=fn['size'] or start>16384:return None
    base=fn['vram']-start;rows=[];end=0
    for name in ordered:
        sx,offset,length=found[name]
        if sx!=section or offset!=end:return None
        row=fn if name==fn['name'] else named_row(net, proj, name)
        if row is None or row['vram']!=base+offset or row['size']!=length:return None
        if name!=fn['name'] and row['status']!='matched':return None
        rows.append(row);end=offset+length
    for row in rows:
        result=net.console(proj).link_function(obj,row['name'],net._rom_target(row),net.symbols(proj['id']),net.reader(proj,row))
        if result.exact is not True or result.candidate is None or result.linked_code is None:return None
    return {'ready':False,'state':'requires_normalization','context_functions':ordered[:-1],
            'message':'Exact entry with independently verified predecessor context; matching-only extraction is required to avoid exporting the predecessors twice.'}


def acceptable(net, proj, fn, obj):
    from ..rom.export import _single_definition
    return _single_definition(obj,fn['name']) or bool(verified(net,proj,fn,obj))
