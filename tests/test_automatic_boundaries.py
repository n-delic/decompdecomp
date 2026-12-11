"""Automatic import repair preserves bytes and declines independent or ambiguous entries."""
import struct
from dataclasses import replace
from pathlib import Path

import pytest
import rabbitizer

from decompnet import consoles
from decompnet.rom.automatic_boundaries import repair
from decompnet.rom.split import AsmLine, DataSymbol, RomFunction, Segment, function_asm

BASE=0x80001000
BODY=[0x27bdffe8,0xafbf0014,0x10000001,0,0x8fbf0014,0,0x03e00008,0x27bd0018]


@pytest.mark.parametrize('expression,offset', [
    ('%hi(entry + 0x8)', 8), ('%lo(entry-4)', -4), ('entry + 12', 12), ('entry', 0),
    ('%hi(entry + 8 + other)', 0),
])
def test_operand_symbol_offsets_protect_the_referenced_address(expression, offset):
    from decompnet.rom.automatic_boundaries import _operand_symbols

    assert list(_operand_symbols(expression, {'entry': BASE})) == [('entry', BASE + offset)]


def test_offset_reference_does_not_protect_the_base():
    from decompnet.rom.automatic_boundaries import _scan_image_and_references_python

    image, functions, _ = fixture([0, 0], cuts=(0, 8))
    functions[0].lines[0] = replace(functions[0].lines[0], operands='%hi(entry + 0x8)')
    _, references, *_ = _scan_image_and_references_python(
        functions, image, consoles.get('n64'), set(), [], set(), [], {'entry': BASE})
    assert BASE not in references
    assert references[BASE + 8] == {(0, 'code')}


def test_gateway_resolves_offset_references_like_python():
    from decompnet.rom.automatic_boundaries import _scan_image_and_references_python, _scan_image_and_references_rust

    image, functions, _ = fixture([0, 0], cuts=(0, 8))
    functions[0].lines[0] = replace(functions[0].lines[0], operands='%hi(entry + 0x8)')
    functions[0].lines[1] = replace(functions[0].lines[1], operands='%lo(entry - 4)')
    args = (functions, image, consoles.get('n64'), set(), [], set(), [], {'entry': BASE})
    expected = _scan_image_and_references_python(*args)
    actual = _scan_image_and_references_rust(*args)
    if actual is None:
        pytest.skip('automatic-boundaries gateway not installed')
    assert actual[:4] == expected[:4]
    assert actual[4].keys() == expected[4].keys()


def test_gateway_receives_normalized_offset_symbols(monkeypatch):
    import json
    from types import SimpleNamespace

    from decompnet.app import mcp_gateway
    from decompnet.rom import automatic_boundaries

    image, functions, _ = fixture([0], cuts=(0, 4))
    functions[0].lines[0] = replace(functions[0].lines[0], operands='%hi(entry + 0x8)')
    monkeypatch.setattr(mcp_gateway, 'program', lambda: Path('/gateway'))

    def run(*args, input, **kwargs):
        request = json.loads(input)
        operand = request['functions'][0]['lines'][0]['operands']
        alias = operand.removeprefix('%hi(').removesuffix(')')
        assert request['names'][alias] == BASE + 8
        return SimpleNamespace(returncode=0, stdout=json.dumps({
            'pointers': [], 'zero_entry_offsets': [], 'references': [[BASE+8, 0, 'code']],
            'direct_calls': [], 'transfer_targets': [], 'reference_bodies': [[0, 0]],
        }))

    monkeypatch.setattr(automatic_boundaries.subprocess, 'run', run)
    result = automatic_boundaries._scan_image_and_references_rust(
        functions, image, consoles.get('n64'), set(), [], set(), [], {'entry': BASE})
    assert result[1][BASE + 8] == {(0, 'code')}


def fixture(words=BODY,cuts=(0,12,32),order='big'):
    image=b''.join(w.to_bytes(4,order) for w in words)
    functions=[]
    for lo,hi in zip(cuts,cuts[1:]):
        lines=[]
        for at in range(lo,hi,4):
            ins=rabbitizer.Instruction(words[at//4],BASE+at)
            text=ins.disassemble().split(None,1)
            lines.append(AsmLine(at,BASE+at,words[at//4],ins.getOpcodeName(),text[1] if len(text)>1 else ''))
        functions.append(RomFunction(f'func_{BASE+lo:08X}',BASE+lo,lo,'code',lines,Path()))
    return image,functions,[Segment('code',0,len(image),BASE)]


@pytest.mark.parametrize('case', ['return', 'branch', 'changed', 'different_bytes', 'no_transfer'])
def test_restore_shared_original_delay_slot(case):
    from decompnet.rom.automatic_boundaries import _restore_original_delay_slots

    transfer = {'return': 0x03e00008, 'branch': 0x10400001}.get(case, 0x03e00008)
    if case == 'no_transfer':
        transfer = 0x24020001
    image, functions, _ = fixture([0x27bdffe8, transfer, 0x27bd0018], cuts=(0, 12))
    original = functions[0]
    short = replace(original, lines=original.lines[:2])
    if case == 'changed':
        short = replace(short, lines=[replace(short.lines[0], word=0), short.lines[1]])
    if case == 'different_bytes':
        image = image[:8] + bytes(4)
    result = _restore_original_delay_slots([short], {(original.rom, original.vram): original}, image, 'big')
    assert result[0].size == (12 if case in ('return', 'branch') else 8)


@pytest.mark.parametrize('case', ['store', 'escape', 'call', 'mismatch', 'store_address', 'branch_escape', 'delay',
                                  'exception'])
def test_indexed_store_reference_is_only_data_when_address_does_not_escape(case):
    from decompnet.rom.automatic_boundaries import _indexed_store_references

    # lui $at, %hi(entry); addu $at, $at, $v0; sb $v1, %lo(entry)($at)
    words = [0, 0x3c018000, 0x00220821, 0xa0232000, 0x03e00008, 0]
    if case == 'escape':
        words[4] = 0x00202025  # or $a0, $at, $zero
    elif case == 'call':
        words[4] = 0x0c000800
    elif case == 'store_address':
        words[3] = 0xac212000  # sw $at, %lo(entry)($at)
    elif case == 'branch_escape':
        words[4:] = [0x10000001, 0, 0x00202025, 0x03e00008, 0]
    elif case == 'delay':
        words[0] = 0x0c000800  # the high half could escape through the call
    elif case == 'exception':
        words[4] = 0x0000000c  # syscall can transfer register state to a handler
    image, functions, _ = fixture(words, cuts=(0, len(words)*4))
    fn = functions[0]
    fn.lines[1] = replace(fn.lines[1], operands='$at, %hi(entry)')
    fn.lines[3] = replace(fn.lines[3], operands='$v1, %lo(other)($at)' if case == 'mismatch'
                          else '$v1, %lo(entry)($at)')
    found = _indexed_store_references(fn)
    assert bool(found) == (case == 'store')
    if found:
        assert found == {4: {'entry'}, 12: {'entry'}}


@pytest.mark.parametrize('case', ['other_bank', 'escape', 'same_bank'])
def test_shared_slot_indexed_store_does_not_invent_callable_entry(case, monkeypatch):
    from decompnet.rom import automatic_boundaries

    words = [0x27bdffe8, 0xafbf0014, 0x0c000800, 0x24040001, 0x8fbf0014, 0x03e00008, 0x27bd0018,
             0, 0x3c018000, 0x00220821, 0xa0231010]
    if case == 'escape':
        words.append(0x00202025)  # the computed address can escape in $a0
    words += [0x03e00008, 0]
    image, functions, _ = fixture(words, cuts=(0, 16, 28, len(words)*4))
    head, tail, caller = functions
    if case != 'same_bank':
        caller.segment = 'caller'
        caller.vram = BASE + 0x1000
        caller.lines = [replace(line, vram=caller.vram + line.rom - caller.rom) for line in caller.lines]
    caller.lines[1] = replace(caller.lines[1], operands=f'$at, %hi({tail.name})')
    caller.lines[3] = replace(caller.lines[3], operands=f'$v1, %lo({tail.name})($at)')
    segments = ([Segment('code', 0, len(image), BASE)] if case == 'same_bank' else
                [Segment('code', 0, 28, BASE), Segment('caller', 28, len(image), caller.vram)])
    monkeypatch.setattr(automatic_boundaries, 'shared_slot_calls', lambda *args: ([], [segments[0]]))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    protected = case != 'other_bank'
    assert any(fn.rom == tail.rom for fn in result) == protected
    assert next(fn for fn in result if fn.rom == head.rom).size == (16 if protected else 28)


@pytest.mark.parametrize('case', ['valid', 'different slot', 'one sibling', 'head call', 'body call', 'computed head',
                                  'head pointer', 'explicit', 'competing mapping', 'non-code data', 'bad sibling',
                                  'limited trace'])
def test_callback_slot_recovers_a_scheduled_frame_entry_without_claiming_padding(case, monkeypatch):
    from decompnet.rom import callback_prefix

    recover = callback_prefix.recover
    if case == 'limited trace':
        read = callback_prefix.read
        monkeypatch.setattr(callback_prefix, 'read', lambda *args, **kwargs: read(*args, **kwargs) | {'limited': True})

    body = [0x27bdffe8,0xafbf0014,0,0x8fbf0014,0x03e00008,0x27bd0018]
    sibling = [0x8f8503d4, *body]
    head = [0xf85c0537,0x2925fc9e,0x8f8503d0]
    sibling_one = BASE+44
    sibling_two = BASE+72
    targets = [BASE+16,sibling_one,sibling_two]
    slots = [0xd34,0xd30 if case == 'different slot' else 0xd34,0xd34]
    if case == 'one sibling': targets[-1] = BASE+0x400
    caller = []
    for target,slot in zip(targets,slots):
        caller += [0x3c028000,0x24420000 | (target & 0xffff),0xaf820000 | slot]
    if case == 'computed head':
        caller += [0x3c028000,0x24421008,0xaf820d40]
    if case in ('head call','body call'):
        target = BASE+(8 if case == 'head call' else 20)
        caller += [0x0c000000 | ((target >> 2) & 0x3ffffff),0]
    caller += [0x03e00008,0]
    words = [0x03e00008,0,*head,*body,*sibling,*sibling,*caller]
    if case == 'bad sibling': words[18] = 0x27bdffd8
    end = len(words)*4
    image,functions,segments = fixture(words,cuts=(0,8,20,44,72,100,end))
    if case == 'head pointer': image += (BASE+8).to_bytes(4,'big')
    if case == 'competing mapping': segments.append(Segment('other',0,len(image),BASE))
    data = [DataSymbol('existing',BASE+8,8,4,'data')] if case == 'non-code data' else []
    explicit = {BASE+8} if case == 'explicit' else set()
    result = recover(functions,data,image,consoles.get('n64'),segments,explicit)
    found = [fn for fn in result if fn.vram == BASE+16]
    assert bool(found) == (case == 'valid')
    if found:
        assert found[0].size == 28
        assert any(symbol.rom == 8 and symbol.size == 8 and symbol.boundary_proven for symbol in data)
        integrated_data = []
        integrated = repair(functions, integrated_data, image, consoles.get('n64'), segments)
        assert any(fn.vram == BASE+16 and fn.size == 28 for fn in integrated)
        assert any(symbol.rom == 8 and symbol.size == 8 for symbol in integrated_data)
    else:
        assert any(fn.vram == BASE+8 and fn.size == 12 for fn in result)


@pytest.mark.parametrize('case', ['padding', 'pointer', 'interior_pointer', 'called_padding', 'not_called_next',
                                  'not_loop', 'data', 'different_delay'])
def test_unentered_transfers_after_a_called_self_loop_are_alignment(case):
    loop = 0x08000000 | ((BASE >> 2) & 0x3ffffff)
    call_loop = 0x0c000000 | ((BASE >> 2) & 0x3ffffff)
    call_next = 0x0c000000 | (((BASE+16) >> 2) & 0x3ffffff)
    words = [loop, 0, 0x56578b7e, 0x0633f6e9, *BODY, call_loop, 0, call_next, 0, 0x03e00008, 0]
    if case == 'called_padding': words[-4] = 0x0c000000 | (((BASE+8) >> 2) & 0x3ffffff)
    if case == 'not_called_next': words[-4] = 0
    if case == 'not_loop': words[0] += 1
    image, functions, segments = fixture(words, cuts=(0, 8, 16, 48, 72))
    functions[1].lines.append(functions[2].lines[0])  # the second transfer borrowed the next prologue
    if case in ('pointer', 'interior_pointer'):
        image += (BASE+(8 if case == 'pointer' else 12)).to_bytes(4, 'big')
    if case == 'different_delay':
        functions[1].lines[-1] = replace(functions[1].lines[-1], word=0)
    data = [DataSymbol('inside', BASE+8, 8, 4, 'data')] if case == 'data' else []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert any(fn.rom == 8 for fn in result) == (case != 'padding')
    assert any(fn.rom == 16 and fn.lines[0].word == BODY[0] for fn in result)


@pytest.mark.parametrize('protected', [False, True])
def test_padded_ordered_addresses_into_another_code_bank_are_data(protected):
    targets = [BASE+0x1000, BASE+0x1004, BASE+0x1004, BASE+0x1008, BASE+0x100c]
    words = [0x03e00008, 0, 0, 0, *targets, 0, 0, 0, *BODY]
    image, functions, _ = fixture(words, cuts=(0, 8, 16, 36, 48, 80))
    image += bytes(0x100-len(image)) + bytes.fromhex('24020001')*16
    segments = [Segment('code', 0, 80, BASE), Segment('other', 0x100, 0x140, BASE+0x1000)]
    data = []
    symbols = ['entry = 0x80001010; // type:func'] if protected else []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 16 for fn in result) == protected
    assert any(item.rom == 16 and item.size == 20 for item in data) != protected


@pytest.mark.parametrize('referenced', [False, True])
def test_unreferenced_nop_before_called_aligned_bank_entry_is_padding(referenced):
    base = BASE + 12
    target = base + 4
    words = [0, 0x3c01803d, 0x03e00008, 0xac24a9c0,
             0x0c000000 | ((target >> 2) & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, _ = fixture(words, cuts=(0, 4, 16, 32))
    functions = [replace(fn, vram=fn.vram+12,
                         lines=[replace(line, vram=line.vram+12) for line in fn.lines]) for fn in functions]
    if referenced:
        image += base.to_bytes(4, 'big')
    result = repair(functions, [], image, consoles.get('n64'), [Segment('code', 0, 32, base)])
    assert [fn.rom for fn in result] == ([0, 4, 16] if referenced else [4, 16])


@pytest.mark.parametrize('case',['scheduled','different argument','different callee','incoming pointer'])
def test_exception_cleanup_delay_slot_can_precede_two_alignment_words(case):
    entry = BASE+32
    target = entry+4 if case=='different callee' else entry
    call = 0x0c000000 | ((target>>2)&0x3ffffff)
    delay = 0x00002825 if case=='different argument' else 0x00002025
    words = [0x40026000,0,0,0x42000018,call,delay,0,0]+BODY
    image,functions,segments=fixture(words,cuts=(0,24,28,32,64))
    del functions[2]  # the second padding word was already trimmed by the disassembler
    if case=='incoming pointer':
        image+=(BASE+24).to_bytes(4,'big')
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(fn.rom,fn.size) for fn in result] == (
        [(0,24),(32,32)] if case=='scheduled' else [(0,24),(24,4),(32,32)])


@pytest.mark.parametrize('platform',['n64','psx','ps2','psp'])
def test_import_joins_generated_fragments_for_each_mips_console(platform):
    console=consoles.get(platform)
    image,functions,segments=fixture(order='big' if console.big_endian else 'little')
    original=b''.join(line.word.to_bytes(4,'big' if console.big_endian else 'little') for fn in functions for line in fn.lines)
    result=repair(functions,[],image,console,segments)
    assert [(f.vram,f.size) for f in result]==[(BASE,len(image))]
    assert b''.join(line.word.to_bytes(4,'big' if console.big_endian else 'little') for line in result[0].lines)==original
    assert BASE+12 in result[0].labels
    assert functions[0].size==12  # input disassembly is never mutated


def test_internal_fragment_references_become_local_labels_and_delay_overlap_is_deduplicated():
    image,functions,segments=fixture(cuts=(0,16,32))
    functions[0].lines[2]=replace(functions[0].lines[2],operands='func_80001010')
    functions[0].lines.append(functions[1].lines[0])
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert len(result)==1 and result[0].size==len(image)
    assert '.L80001010' in function_asm(result[0])


def test_balanced_interior_prologue_splits_a_merged_entry_without_losing_the_tail():
    words=BODY+BODY
    image,functions,segments=fixture(words,cuts=(0,12,44,64))
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.rom,f.size) for f in result]==[(0,32),(32,32)]
    assert [line.word for fn in result for line in fn.lines]==words


@pytest.mark.parametrize('protection',['symbol','pointer','call','branch','data','mapping','bad-bytes','gap','unclosed'])
def test_uncertain_or_independently_referenced_boundaries_are_unchanged(protection):
    image,functions,segments=fixture()
    data=[];symbols=[]
    if protection=='symbol':symbols=['entry = 0x8000100C; // type:func']
    if protection=='pointer':image+=(BASE+12).to_bytes(4,'big')
    if protection in ('call','branch'):
        word=(0x0c000000|((BASE+12)>>2)&0x3ffffff) if protection=='call' else 0x1000fffa
        # At BASE+32, the branch targets BASE+12.
        lines=[AsmLine(32,BASE+32,word,'jal' if protection=='call' else 'b','')]
        functions.append(RomFunction('caller',BASE+32,32,'other',lines,Path()))
        image+=bytes(32-len(image))+word.to_bytes(4,'big')
    if protection=='data':data=[DataSymbol('explicit_data',BASE+12,12,4,'data')]
    if protection=='mapping':segments.append(Segment('overlay',100,128,BASE))
    if protection=='bad-bytes':image=bytes(4)+image[4:]
    if protection=='gap':functions[0].lines.pop()
    if protection=='unclosed':
        words=BODY.copy();words[4]=0x08000c00
        image,functions,segments=fixture(words)
    result=repair(functions,data,image,consoles.get('n64'),segments,symbols=symbols)
    assert result==functions


def test_non_mips_projects_are_unchanged():
    image,functions,segments=fixture()
    assert repair(functions,[],image,consoles.get('gc'),segments)==functions


def test_repair_is_idempotent_and_does_not_promote_unrelated_switch_pieces():
    image,functions,segments=fixture(BODY+[0x03e00008,0],cuts=(0,12,32,40))
    functions[-1].piece=True
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert len(result)==2 and result[-1].piece
    assert repair(result,[],image,consoles.get('n64'),segments)==result


def test_the_shared_split_pipeline_runs_automatic_repair_before_returning_targets(tmp_path,monkeypatch):
    import yaml

    from decompnet.rom import mixed_code, split
    console=consoles.get('n64')
    image,functions,_=fixture()
    (tmp_path/'rom.z64').write_bytes(image)
    cfg={'name':'Synthetic','options':{'platform':'n64','compiler':'KMC','target_path':'rom.z64'},
         'segments':[{'name':'code','type':'code','start':0,'vram':BASE,'subsegments':[[0,'c','code']]},[len(image)]]}
    (tmp_path/'game.yaml').write_text(yaml.safe_dump(cfg,sort_keys=False))
    folder=tmp_path/'asm/nonmatchings/code';folder.mkdir(parents=True)
    for fn in functions:(folder/(fn.name+'.s')).write_text(function_asm(fn))
    monkeypatch.setattr(split,'_splat',lambda *args,**kwargs:'')
    monkeypatch.setattr(mixed_code,'run',lambda *args,**kwargs:'')
    monkeypatch.setattr(console,'add_code',lambda config,workdir,image,picked,log:image)
    monkeypatch.setattr(console,'find_gp',lambda *args:0)
    result=split.split_rom(tmp_path,console=console,log=lambda _:None)
    assert [(fn.vram,fn.size) for fn in result.functions]==[(BASE,len(image))]


def test_a_local_label_moved_to_a_new_body_remains_linkable_from_its_caller():
    call=0x0c000000|((BASE+32)>>2)&0x3ffffff
    image,functions,segments=fixture(BODY+BODY+[call,0,0x03e00008,0],cuts=(0,12,44,64,80))
    functions[-1].lines[0]=replace(functions[-1].lines[0],operands='.L80001020')
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.rom,f.size) for f in result]==[(0,32),(32,32),(64,16)]
    assert result[-1].lines[0].operands=='func_80001020'
    assert functions[-1].lines[0].operands=='.L80001020'


def test_frameless_bodies_after_a_known_return_are_separated_through_their_delay_slots():
    leaf=[0x8c820000,0x24420001,0xac820000,0x03e00008,0]
    words=[0x03e00008,0]+[0]*3+leaf+leaf
    image,functions,segments=fixture(words,cuts=(0,8,28,60))
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.rom,f.size) for f in result]==[(0,8),(20,20),(40,20)]
    assert image[8:20]==bytes(12)  # original alignment remains in the image, outside C targets
    assert result[1].lines[-1].word==0 and result[2].lines[-2].word==0x03e00008


@pytest.mark.parametrize('word',[0x0c000400,0x27bdffe8,0x24100001,0x40806000,0x4484a000,0xc4940000])
def test_frameless_repair_rejects_calls_frames_saved_register_writes_and_hardware(word):
    from decompnet.arch.mips_code_recovery import leaf_extent
    words=[0x8c820000,word,0xac820000,0x03e00008,0]
    image,_,_=fixture(words,cuts=(0,len(words)*4))
    assert leaf_extent(image,0,len(image),BASE) is None


@pytest.mark.parametrize('platform',['n64','psx','ps2','psp'])
def test_leaf_repair_is_shared_and_idempotent(platform):
    console=consoles.get(platform)
    words=[0x03e00008,0]+[0]*3+[0x8c820000,0x24420001,0xac820000,0x03e00008,0]
    image,functions,segments=fixture(words,cuts=(0,8,28,40),order='big' if console.big_endian else 'little')
    result=repair(functions,[],image,console,segments)
    assert [(f.rom,f.size) for f in result]==[(0,8),(20,20)]
    assert repair(result,[],image,console,segments)==result


FILL=0x331f630f  # leftover bytes an assembler wrote as 8-byte alignment (decodes as andi $ra, ...)


@pytest.mark.parametrize('case',['filler','symbol','pointer','8-aligned','no return before','no entry after'])
def test_one_alignment_word_between_a_return_and_the_next_entry_is_left_out(case):
    before=[0x8c820000,0x8c820000,0x03e00008,0] if case=='8-aligned' else [0x8c820000,0x8c820000,0x8c820000] if case=='no return before' else [0x8c820000,0x03e00008,0]
    after=[0x8c820000,0x03e00008,0,0] if case=='no entry after' else BODY
    words=before+[FILL]+after;cut=4*len(before)
    if case=='pointer':words+=[BASE+cut]
    image,functions,segments=fixture(words,cuts=(0,cut,cut+4,cut+4+4*len(after))+((len(words)*4,) if case=='pointer' else ()))
    symbols=[f'func_{BASE+cut:08X} = 0x{BASE+cut:08X};'] if case=='symbol' else ()
    result=repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    if case=='filler':
        assert [(f.rom,f.size) for f in result]==[(0,12),(16,32)]
        assert image[12:16]==FILL.to_bytes(4,'big')  # the word stays in the image, outside any function
        assert repair(result,[],image,consoles.get('n64'),segments)==result
    else:
        assert any(f.rom==cut for f in result)


@pytest.mark.parametrize('filler',[0x0ed4f03f,0x100ceedd])  # decodes as jal / beq: the next entry's first word became its delay slot
def test_alignment_filler_that_decodes_as_a_jump_is_left_out_with_its_borrowed_delay_slot(filler):
    before=[0x8c820000,0x03e00008,0];words=before+[filler]+BODY;cut=4*len(before)
    image,functions,segments=fixture(words,cuts=(0,cut,cut+4,len(words)*4))
    functions[1].lines.append(functions[2].lines[0])  # spimdisasm's 8-byte entry, overlapping the next one
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.rom,f.size) for f in result]==[(0,12),(16,32)]
    assert repair(result,[],image,consoles.get('n64'),segments)==result


def test_an_eight_byte_entry_is_kept_when_its_first_word_needs_no_delay_slot():
    before=[0x8c820000,0x03e00008,0];words=before+[FILL]+BODY;cut=4*len(before)
    image,functions,segments=fixture(words,cuts=(0,cut,cut+4,len(words)*4))
    functions[1].lines.append(functions[2].lines[0])
    assert any(f.rom==cut for f in repair(functions,[],image,consoles.get('n64'),segments))


def shared_slot(callers):
    """BODY cut at BASE+12 by calls from another segment, `callers` more of which land on its every word (a sibling
    overlay's functions), with one call to the real entry."""
    image,functions,segments=fixture()
    lines=[]
    targets=[BASE+12]+[BASE+4*(1+i%7) for i in range(callers)]
    caller=0x1000
    image+=bytes(caller-len(image))
    for i,target in enumerate([BASE]+targets):
        word=0x0c000000|(target>>2)&0x3ffffff
        lines.append(AsmLine(caller+4*i,0x80100000+4*i,word,'jal',''))
        image+=word.to_bytes(4,'big')
    functions.append(RomFunction('caller',0x80100000,caller,'main',lines,Path()))
    segments.append(Segment('main',caller,len(image),0x80100000))
    return image,functions,segments


def test_calls_into_a_shared_overlay_slot_prove_no_entry():
    """An N64 game loads five overlays at one address and main calls all of them: most calls land mid-function in
    the one image the split mapped there, and none of them proves an entry, so its fragments join."""
    image,functions,segments=shared_slot(callers=12)
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.vram,f.size) for f in result if f.segment=='code']==[(BASE,32)]


def test_a_few_outside_calls_keep_an_ordinary_overlays_entries():
    image,functions,segments=shared_slot(callers=0)
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.vram,f.size) for f in result if f.segment=='code']==[(BASE,12),(BASE+12,20)]


def test_a_zero_word_the_disassembler_left_between_pieces_joins_with_them():
    """spimdisasm ends a piece before a nop it takes for alignment, so the next piece starts 4 bytes on: an N64 game's
    overlay had a dozen such holes, each splitting its pieces into groups that could not be joined across."""
    words=BODY[:3]+[0]+BODY[4:]
    image,functions,segments=fixture(words,cuts=(0,12,32))
    functions[1]=replace(functions[1],vram=BASE+16,rom=16,lines=functions[1].lines[1:])
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.vram,f.size) for f in result]==[(BASE,32)]
    assert [line.word for line in result[0].lines]==words


def test_an_alignment_hole_stays_out_of_pieces_that_do_not_join():
    words=BODY[:3]+[0]+BODY[4:]
    words[4]=0x08000c00  # the second piece never closes: nothing joins
    image,functions,segments=fixture(words,cuts=(0,12,32))
    functions[1]=replace(functions[1],vram=BASE+16,rom=16,lines=functions[1].lines[1:])
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.vram,f.size) for f in result]==[(BASE,12),(BASE+16,16)]


def test_partition_rejects_a_function_start_inside_an_unowned_gap():
    from decompnet.rom.automatic_boundaries import _owned_partition

    _, functions, _ = fixture(BODY[:3] + [0] + BODY[4:], cuts=(0, 12, 32))
    functions[1] = replace(functions[1], vram=BASE+16, rom=16, lines=functions[1].lines[1:])
    assert _owned_partition(functions, {0, 12, 16, 32}, {(12, 16)}) == [(0, 12), (16, 32)]
    assert _owned_partition(functions, {0, 12, 20, 32}, set()) is None


def test_a_piece_whose_frame_comes_after_scheduled_loads_joins_its_tail():
    words=[0x03e00008,0,0x3c028010,0x904202a0]+BODY  # a return, then loads ahead of the next frame
    image,functions,segments=fixture(words,cuts=(0,8,24,48))
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(f.vram,f.size) for f in result]==[(BASE,8),(BASE+8,40)]


def test_called_global_initialization_before_frame_joins_its_closed_tail():
    prefix = [0x3c018001, 0xac200100] * 6
    body = [0x27bdffe8, 0xafbf0014, 0x0c000c00, 0,
            0x8fbf0014, 0x03e00008, 0x27bd0018]
    caller = [0x0c000000 | ((BASE >> 2) & 0x3ffffff), 0, 0x03e00008, 0]
    words = prefix + body + caller
    image, functions, segments = fixture(words, cuts=(0, 60, 76, 92))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [(f.rom, f.size) for f in result] == [(0, 76), (76, 16)]
    words[-4] = 0
    image, functions, segments = fixture(words, cuts=(0, 60, 76, 92))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert not any(f.rom == 0 and f.size == 76 for f in result)
    # A recursive call plus an external jump is not an independent caller.
    words[len(prefix)+2] = 0x0c000000 | ((BASE >> 2) & 0x3ffffff)
    words[-4] = 0x08000000 | ((BASE >> 2) & 0x3ffffff)
    image, functions, segments = fixture(words, cuts=(0, 60, 76, 92))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert not any(f.rom == 0 and f.size == 76 for f in result)


def test_called_load_before_frame_joins_closed_scheduled_switch():
    words = [0x8f8204b4, 0x27bdffe8, 0xafbf0014,
             0x2c430002, 0x1060000b, 0x00021880, 0x3c048000, 0x24841100,
             0x00641021, 0x8c430000, 0x00600008, 0,
             0x10000003, 0, 0, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018,
             0x0c000000 | ((BASE >> 2) & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 4, 76, 92))
    image += bytes(0x100-len(image)) + (BASE+48).to_bytes(4, 'big') + (BASE+64).to_bytes(4, 'big')
    segments.append(Segment('table', 0x100, 0x108, BASE+0x100))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [(fn.rom, fn.size) for fn in result] == [(0, 76), (76, 16)]


@pytest.mark.parametrize('independent_call', [False, True])
def test_pc_relative_halfword_table_is_data_unless_called(independent_call):
    words = [
        0x03e00821, 0x04100008, 0, 0x27e8001c, 0x0020f821,
        0x01064021, 0x01064021, 0x95080000, 0x03e00008, 0,
        0x12345678, 0x8abcdef0,
        0x03e00008, 0,
        0x0c000000 | ((BASE + (40 if independent_call else 48)) >> 2 & 0x3ffffff),
        0x0c000000 | ((BASE + 48) >> 2 & 0x3ffffff), 0x03e00008, 0,
    ]
    image, functions, segments = fixture(words, (0, 40, 48, 56, 72))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert (BASE + 40 in {fn.vram for fn in result}) == independent_call
    assert [(symbol.vram, symbol.rom, symbol.size) for symbol in data] == (
        [] if independent_call else [(BASE + 40, 40, 8)]
    )


def test_pc_relative_byte_table_is_data():
    words = [
        0x03e00821, 0x04100008, 0, 0x27ef001c, 0x0020f821,
        0x01e47821, 0x81e10000, 0, 0x03e00008, 0,
        0x12345678, 0x8abcdef0,
        0x03e00008, 0,
        0x0c000000 | ((BASE + 48) >> 2 & 0x3ffffff), 0, 0x03e00008, 0,
    ]
    image, functions, segments = fixture(words, (0, 40, 48, 56, 72))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert BASE + 40 not in {fn.vram for fn in result}
    assert [(symbol.vram, symbol.size) for symbol in data] == [(BASE + 40, 8)]


@pytest.mark.parametrize('referenced', [False, True])
def test_overlay_end_marker_is_data_only_without_entry_evidence(referenced):
    words = [0, 0, 0x09000432, 0x40822000, 0, 0, 0x2400beef] + [0] * 7 + [0x03e00008, 0]
    # Place the marker on a 16-byte VRAM boundary, with a trimmed zero gap after the tail jump.
    image, functions, segments = fixture(words, (0, 16, 24, 28, 56, 64))
    functions = [functions[i] for i in (0, 2, 4)]
    for fn in functions:
        fn.vram += 8
        fn.name = f'func_{fn.vram:08X}'
        for line in fn.lines:
            line.vram += 8
    segments[0].vram += 8
    marker = functions[1]
    symbols = [f'{marker.name} = 0x{marker.vram:08X}; // type:func'] if referenced else []
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    assert (marker.vram in {fn.vram for fn in result}) == referenced
    assert [(symbol.vram, symbol.rom, symbol.size) for symbol in data] == (
        [] if referenced else [(marker.vram, marker.rom, 4)]
    )


def test_nop_padding_emitted_in_a_separate_source_unit_is_omitted():
    image, functions, segments = fixture(words=[*BODY, 0, 0, *BODY], cuts=(0, 32, 36, 40, 72))
    functions[1].segment = 'new_source_unit'
    functions[2].segment = 'new_source_unit'
    console = consoles.get('n64')
    result = repair(functions, [], image, console, segments)
    assert [f.rom for f in result] == [0, 40]
    result = repair(functions, [], image, console, segments, symbols=[f'keep = 0x{BASE+36:08X};'])
    assert sorted(f.rom for f in result) == [0, 32, 36, 40]


def test_directly_called_leaf_recovers_return_in_the_next_fragment():
    target = BASE+12
    call = 0x0c000000 | (target>>2)&0x3ffffff
    words = [call,0,0x8c820000,0x8c82002c,0x03e00008,0]
    image,functions,segments = fixture(words,cuts=(0,12,16,24))
    result = repair(functions,[],image,consoles.get('n64'),segments)
    assert [(fn.rom,fn.size) for fn in result] == [(0,12),(12,12)]


def test_generated_source_units_do_not_interrupt_a_single_mapped_function():
    image,functions,segments = fixture()
    functions[1] = replace(functions[1],segment='generated_next_unit')
    result = repair(functions,[],image,consoles.get('n64'),segments)
    assert [(fn.segment,fn.rom,fn.size) for fn in result] == [('code',0,32)]


@pytest.mark.parametrize('pointer',[None,16,20])
def test_long_zero_padding_preserves_words_at_and_after_an_interior_pointer(pointer):
    entry = BASE+64
    words = [0x0c000000 | ((entry>>2)&0x3ffffff),0,0x03e00008,0]+[0]*12+BODY
    image,functions,segments = fixture(words,cuts=(0,16,20,24,64,96))
    functions.pop(3)
    if pointer:
        image += (BASE+pointer).to_bytes(4,'big')
    result = repair(functions,[],image,consoles.get('n64'),segments)
    assert any(fn.rom==16 for fn in result) == (pointer==16)
    assert any(fn.rom==20 for fn in result) == (pointer is not None)


@pytest.mark.parametrize('called',[False,True])
def test_single_zero_after_a_closed_back_edge_requires_a_called_next_entry(called):
    entry = BASE+16
    caller = 0x0c000000 | ((entry>>2)&0x3ffffff) if called else 0
    words = [0x8c820000,0x1000fffe,0,0,0x8c820000,0x03e00008,0,caller,0,0x03e00008,0]
    image,functions,segments = fixture(words,cuts=(0,12,16,28,44))
    result = repair(functions,[],image,consoles.get('n64'),segments)
    assert any(fn.rom <= 12 < fn.rom+fn.size for fn in result) != called


@pytest.mark.parametrize('case',['valid','base_clobber','explicit_entry','external_case'])
def test_segment_prefix_with_saved_register_switch_is_recovered_as_data(case):
    # The dispatch uses a table base initialized before a call in a preserved register.
    start = BASE+20
    first, default = start+44,start+52
    prefix = [0x54455354,0,0,first,default if case!='external_case' else BASE+0x300]
    call = 0x0c000000 | (((BASE+0x200)>>2)&0x3ffffff)
    code = [0x3c158000,0x26b5100c,call,0 if case!='base_clobber' else 0x24150000,
            0x2c620002,0x10400007,0x00031080,0x00551021,0x8c420000,0x00400008,0,
            0x03e00008,0,0x03e00008,0]
    image,functions,segments = fixture(prefix+code,cuts=(0,20,80))
    functions[1].lines[0] = replace(functions[1].lines[0],
                                      operands=f'$s5, %hi({functions[0].name} + 12)')
    symbols=[f'entry = 0x{BASE:08X}; // type:func'] if case=='explicit_entry' else ()
    data=[]
    result=repair(functions,data,image,consoles.get('n64'),segments,symbols=symbols)
    if case=='valid':
        assert [(fn.rom,fn.size) for fn in result]==[(20,60)]
        assert [(row.rom,row.size,row.kind) for row in data]==[(0,12,'data'),(12,8,'jtbl')]
    else:
        assert result==functions
        assert not data


@pytest.mark.parametrize('case',['valid','entry','bad_prefix','bad_target'])
def test_constant_prefix_before_validated_switch_is_data(case):
    start = BASE+24
    prefix = [0x30000001 if case=='bad_prefix' else 0x30000000,0,0,0,
              start+44, BASE+0x300 if case=='bad_target' else start+52]
    call = 0x0c000000 | (((BASE+0x200)>>2)&0x3ffffff)
    code = [0x3c158000,0x26b51010,call,0,0x2c620002,0x10400007,0x00031080,
            0x00551021,0x8c420000,0x00400008,0,0x03e00008,0,0x03e00008,0]
    image,functions,segments = fixture(prefix+code,cuts=(0,24,84))
    symbols = [f'entry = 0x{BASE:08X}; // type:func'] if case=='entry' else ()
    data=[]
    result=repair(functions,data,image,consoles.get('n64'),segments,symbols=symbols)
    if case=='valid':
        assert [(fn.rom,fn.size) for fn in result]==[(24,60)]
        assert [(row.rom,row.size,row.kind) for row in data]==[(0,16,'data'),(16,8,'jtbl')]
    else:
        assert result==functions


@pytest.mark.parametrize('scoped', [False, True])
def test_switch_data_recovery_does_not_read_another_slot_occupant(scoped):
    from decompnet.rom.automatic_boundaries import recover_segment_switch_data

    start = BASE+24
    prefix = [0x30000000, 0, 0, 0, start+44, start+52]
    call = 0x0c000000 | (((BASE+0x200) >> 2) & 0x3ffffff)
    code = [0x3c158000, 0x26b51010, call, 0, 0x2c620002, 0x10400007, 0x00031080,
            0x00551021, 0x8c420000, 0x00400008, 0, 0x03e00008, 0, 0x03e00008, 0]
    image, functions, _ = fixture(prefix+code, cuts=(0, 24, 84))
    image += bytes(0x100)
    bank = Segment('bank', 0, 84, BASE, 'slot')
    other = Segment('other', 0x100, 0x154, BASE, 'slot' if scoped else '')
    segments = [bank, other]
    tables = [dict(rom_start=s.rom_start, rom_end=s.rom_end, vram=s.vram) for s in segments]
    data = []
    result = recover_segment_switch_data(functions, data, image, 'big', tables, set(), {},
                                         lambda *_: None, segments=segments)
    if scoped:
        assert [(fn.rom, fn.size) for fn in result] == [(24, 60)]
        assert [(row.rom, row.size, row.kind) for row in data] == [(0, 16, 'data'), (16, 8, 'jtbl')]
    else:
        assert result == functions and not data


@pytest.mark.parametrize('protected',[False,True])
def test_alignment_word_decoding_as_conditional_link_does_not_cut_a_leaf(protected):
    words=[0x8c820000,0x03e00008,0,0x04330002,0x24840001,0x24820001,0x03e00008,0]
    image,functions,segments=fixture(words,cuts=(0,12,24,32))
    symbols=[f'entry = 0x{BASE+12:08X}; // type:func'] if protected else ()
    result=repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    if protected:
        assert result==functions
    else:
        assert [(fn.rom,fn.size) for fn in result]==[(0,12),(16,16)]
        assert repair(result,[],image,consoles.get('n64'),segments)==result


@pytest.mark.parametrize('case',['filler','explicit','code_follows','no_float_table'])
def test_terminal_alignment_before_unmapped_float_data(case):
    words=[0x8c820000,0x03e00008,0,0x530d0a0d]
    image,functions,segments=fixture(words,cuts=(0,12,16))
    import struct
    image += struct.pack('>8f',1,2,3,4,5,6,7,8) if case!='no_float_table' else bytes(32)
    symbols=[f'entry = 0x{BASE+12:08X}; // type:func'] if case=='explicit' else ()
    if case=='code_follows':
        segments.append(Segment('other',16,48,BASE+64))
    result=repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    assert any(fn.rom==12 for fn in result)==(case!='filler')


@pytest.mark.parametrize('case', ['single', 'three', 'entry', 'interior_entry', 'pointer', 'branch',
                                  'mapped_data', 'overlap_vram', 'same_names', 'not_filenames', 'no_return'])
def test_terminal_alignment_before_filename_table(case):
    count = 3 if case in ('three', 'interior_entry', 'pointer', 'branch') else 1
    previous = [0x24020001] * (6-count) + [0x03e00008, 0]
    filler = [0x24040001, 0xafa20024, 0x8e440010][:count]
    if case == 'no_return':
        previous[-2] = 0x24030001
    split = len(previous)*4
    if case == 'branch':
        previous[0] = 0x08000000 | (((BASE+split+4) >> 2) & 0x03ffffff)
    image, functions, segments = fixture(previous+filler, cuts=(0, split, split+count*4))
    table = b'first.STB\0\0\0second.STB\0' if case != 'same_names' else b'first.STB\0\0\0first.STB\0'
    if case == 'not_filenames':
        table = b'\xff' * len(table)
    image += table + bytes(64)
    if case == 'pointer':
        image += (BASE+split+4).to_bytes(4, 'big')
    if case == 'mapped_data':
        segments.append(Segment('other', len(previous+filler)*4, len(previous+filler)*4+16, BASE+0x100))
    if case == 'overlap_vram':
        segments.append(Segment('other', len(image)-16, len(image), BASE+split))
    symbol = BASE+split+(4 if case == 'interior_entry' else 0)
    symbols = [f'entry = 0x{symbol:08X};'] if case in ('entry', 'interior_entry') else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == split for fn in result) == (case not in ('single', 'three'))


@pytest.mark.parametrize('case',['terminal table','slot outside code','explicit entry','missing table','mapped remainder'])
def test_terminal_call_fragment_cannot_borrow_the_first_memory_range_limit(case):
    words = [0x8c820000,0x03e00008,0,0x0d000000,0x7fffffff]
    image,functions,segments = fixture(words,cuts=(0,12,20))
    rest = [0,0x803fffff,3,0x9fffffff,0,0xa03fffff,3]
    if case=='missing table':
        rest[-1] = 4
    image += b''.join(word.to_bytes(4,'big') for word in rest)
    if case=='slot outside code':
        segments[0] = replace(segments[0],rom_end=16)
    if case=='mapped remainder':
        segments.append(Segment('other',20,48,BASE+64))
    symbols = [f'entry = 0x{BASE+12:08X}; // type:func'] if case=='explicit entry' else ()
    result = repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    assert any(fn.rom==12 for fn in result)==(case not in ('terminal table','slot outside code'))


def test_terminal_fp_branch_filler_can_borrow_a_word_from_the_float_table():
    import struct

    entry=[0x8c820000,0x03e00008,0]
    values=struct.pack('>8f',1,2,3,4,5,6,7,8)
    words=entry+[0x45000004]+[word for word, in struct.iter_unpack('>I',values)]
    image,functions,segments=fixture(words,cuts=(0,12,20,48))
    functions.pop()
    segments[0].rom_end=16
    assert [(fn.rom,fn.size) for fn in repair(functions,[],image,consoles.get('n64'),segments)]==[(0,12)]


@pytest.mark.parametrize('case',['load','nonzero','address_escape','branch'])
def test_word_access_to_zero_between_return_and_entry_is_recovered_as_data(case):
    # A plain LUI/LW pair references the retained zero word, never executes it.
    words=[0x8c820000,0x03e00008,0,0x100 if case=='nonzero' else 0]+BODY
    words += [0x3c028000,0x8c42100c if case!='address_escape' else 0x2442100c,
              0x1000fff4 if case=='branch' else 0x03e00008,0]
    image,functions,segments=fixture(words,cuts=(0,12,16,48,64))
    ref=functions[1].name
    caller=functions[-1]
    caller.lines[:2]=[replace(caller.lines[0],operands=f'$v0, %hi({ref})'),
                     replace(caller.lines[1],operands=f'$v0, %lo({ref})($v0)')]
    data=[]
    result=repair(functions,data,image,consoles.get('n64'),segments)
    if case in ('load','nonzero'):
        assert [(row.vram,row.rom,row.size) for row in data]==[(BASE+12,12,4)]
        assert all(fn.rom!=12 for fn in result)
    else:
        assert not data and any(fn.rom==12 for fn in result)


def test_raw_return_before_assembler_filler_needs_a_direct_call_to_the_next_entry():
    entry=BASE+16
    call=0x0c000000|((entry>>2)&0x3ffffff)
    for called in (False,True):
        words=[0x8c820000,0x03e00008,0,FILL]+BODY+[call if called else 0,0,0x03e00008,0]
        image,functions,segments=fixture(words,cuts=(0,12,16,48,64))
        functions.pop(0)
        result=repair(functions,[],image,consoles.get('n64'),segments)
        assert any(fn.rom==12 for fn in result) != called


@pytest.mark.parametrize('case',['closed','protected','exception_return'])
def test_called_closed_assembly_body_joins_generated_fragments(case):
    words=[0x20820001,0x10800003,0x42000018 if case=='exception_return' else 0,0x03e00008,0,0x03e00008,0,
           0x0c000000|((BASE>>2)&0x3ffffff),0,0x03e00008,0]
    image,functions,segments=fixture(words,cuts=(0,12,20,28,44))
    symbols=[f'entry = 0x{BASE+12:08X}; // type:func'] if case=='protected' else ()
    result=repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    assert [(fn.rom,fn.size) for fn in result]==(
        [(0,28),(28,16)] if case=='closed' else [(0,12),(12,8),(20,8),(28,16)])


def test_conditional_filler_cannot_create_an_entry_inside_a_called_leaf():
    entry=BASE+16
    call=0x0c000000|((entry>>2)&0x3ffffff)
    words=[0x8c820000,0x03e00008,0,0x14850002,0x24820001,0x24420001,0x03e00008,0,
           call,0,0x03e00008,0]
    image,functions,segments=fixture(words,cuts=(0,12,16,20,32,48))
    result=repair(functions,[],image,consoles.get('n64'),segments)
    assert [(fn.rom,fn.size) for fn in result]==[(0,12),(16,16),(32,16)]


@pytest.mark.parametrize('writer',[False,True])
def test_zero_address_passed_to_a_direct_setter_is_data(writer):
    setter=BASE+48
    call=0x0c000000|((setter>>2)&0x3ffffff)
    words=[0x8c820000,0x03e00008,0,0]+BODY
    words.extend([0x03e00008,0xac850000 if writer else 0x8c850000,
                  0x3c048000,call,0x2484100c,0x03e00008,0])
    image,functions,segments=fixture(words,cuts=(0,12,16,48,56,76))
    reference=functions[1].name
    caller=functions[-1]
    caller.lines[0]=replace(caller.lines[0],operands=f'$a0, %hi({reference})')
    caller.lines[2]=replace(caller.lines[2],operands=f'$a0, $a0, %lo({reference})')
    data=[]
    result=repair(functions,data,image,consoles.get('n64'),segments)
    assert any(fn.rom==12 for fn in result) != writer
    assert [(row.vram,row.rom,row.size) for row in data]==([(BASE+12,12,4)] if writer else [])


@pytest.mark.parametrize('protect', [False, True])
@pytest.mark.parametrize('fill', [0x00040000, 0x04000000])
def test_multiword_alignment_between_a_return_and_an_aligned_frame(protect, fill):
    words = [0x03e00008, 0, fill, 0x00000021] + BODY
    image, functions, segments = fixture(words, cuts=(0,8,16,len(words)*4))
    symbols = [f'entry = 0x{BASE+12:08X};'] if protect else ()
    excluded = []
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols, excluded=excluded)
    assert [fn.rom for fn in result] == ([0,8,16] if protect else [0,16])
    assert excluded == ([] if protect else [(8, BASE+8, 8)])


@pytest.mark.parametrize('previous,removed', [('adjacent', True), ('mapping', False), ('scope', False),
                                              ('gap', False)])
def test_alignment_after_return_in_a_previous_linear_segment(previous, removed):
    from decompnet.rom.automatic_boundaries import multiword_alignment

    words = [0x03e00008, 0, 0x00040000, 0x00000021] + BODY
    image, functions, _ = fixture(words, cuts=(0, 8, 16, len(words)*4))
    first = Segment('previous', 0, 4 if previous == 'gap' else 8,
                    BASE+0x1000 if previous == 'mapping' else BASE,
                    'other' if previous == 'scope' else 'slot')
    segments = [first, Segment('next', 8, len(image), BASE+8, 'slot')]
    gaps = multiword_alignment(functions, image, 'big', lambda fn: (0 if fn.rom < 8 else 1, ''),
                               set(), {}, set(), [], segments, consoles.get('n64'))
    assert ((8, BASE+8) in gaps) == removed


@pytest.mark.parametrize('call_count,different_mapping,removed', [(2, False, True), (1, False, False), (2, True, False)])
def test_long_prologue_alignment_requires_two_calls_in_same_mapping(call_count, different_mapping, removed):
    from decompnet.rom.automatic_boundaries import multiword_alignment

    target = BASE + 16
    call = 0x0c000000 | ((target >> 2) & 0x3ffffff)
    body = [0x24020001] * 7 + BODY
    caller = [call, 0] * call_count + [0x03e00008, 0]
    words = [0x03e00008, 0, 0x00040000, 0x00000021] + body + caller
    end = 16 + len(body) * 4
    image, functions, segments = fixture(words, cuts=(0, 8, 16, end, len(words) * 4))
    if different_mapping:
        functions[-1] = replace(functions[-1], vram=functions[-1].vram + 0x1000)
    gaps = multiword_alignment(functions, image, 'big', lambda fn: (0, ''), set(), {}, set(), [],
                               segments, consoles.get('n64'))
    assert ((8, BASE + 8) in gaps) == removed


@pytest.mark.parametrize('reference,removed', [('sibling', True), ('other', False), ('same', False),
                                               ('sibling_pointer', False)])
def test_alignment_ignores_only_references_owned_by_a_sibling_bank(reference, removed):
    from decompnet.rom.automatic_boundaries import multiword_alignment

    words = [0x03e00008, 0, 0x00040000, 0x00000021] + BODY
    image, functions, _ = fixture(words, cuts=(0, 8, 16, len(words)*4))
    end = len(image)
    segments = [Segment('bank', 0, end, BASE, 'slot'),
                Segment('sibling', end, 2*end, BASE, 'slot' if reference.startswith('sibling') else 'other')]
    source = 0 if reference == 'same' else end
    branch = (0x10000000 | ((BASE+12-(BASE+4))//4)).to_bytes(4, 'big')
    sibling = (bytes(4) if reference == 'sibling_pointer' else branch) + image[4:]
    gaps = multiword_alignment(functions, image+sibling, 'big', lambda fn: (0, ''), set(),
                               {BASE+12: {(source, 'branch')}}, set(), [], segments, consoles.get('n64'))
    assert ((8, BASE+8) in gaps) == removed


@pytest.mark.parametrize('independent', [False, True])
def test_audio_payload_pointer_does_not_protect_alignment(independent):
    import struct

    from decompassets.n64 import bolt

    words = [0x03e00008, 0, 0x24087fff, 0x256b0001]+BODY
    image, functions, segments = fixture(words, cuts=(0,8,16,len(words)*4))
    address = (BASE+8).to_bytes(4, 'big')
    sample = address+bytes(28)
    bank = b''.join(struct.pack('>BBHII', 2, 4, 22050, len(sample), 0)+sample for _ in range(3))
    header = b'BOLT'+bytes((1, 2, 3, 0, 4, 5, 100, 1))+bytes(4)
    archive = (header+bolt.ENTRY.pack(8, 0, 0, 1, len(bank), 32, 0)
               +bolt.ENTRY.pack(8, 0, 0, 25, len(bank), 48, 1)+bank)
    image += archive+(address if independent else b'')
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert any(fn.rom == 8 for fn in result) == independent


@pytest.mark.parametrize('protect', ['none', 'literal', 'branch', 'internal_branch', 'materialized'])
def test_closed_self_loop_tail_keeps_independent_entries(protect):
    from collections import defaultdict

    from decompnet.rom.automatic_boundaries import _closed_loop_tails

    loop = 0x08000000 | ((BASE+4) >> 2 & 0x3ffffff)
    words = [0x27bdffe8, loop, 0, 0x0c000000 | ((BASE+20) >> 2 & 0x3ffffff), *BODY,
             0x03e00008, 0]
    if protect == 'materialized':
        words += [0x3c088000, 0x2508100c]
    image, functions, _ = fixture(words, cuts=(0,16,48,len(words)*4))
    if protect == 'literal':
        image += (BASE+12).to_bytes(4, 'big')
    references = defaultdict(set, {BASE: {(48, 'code')}})
    if protect == 'branch':
        references[BASE+12].add((48, 'code'))
    if protect == 'internal_branch':
        references[BASE+12].add((4, 'code'))
    result, removed = _closed_loop_tails(functions,image,'big',consoles.get('n64'),lambda _: (0,''),
                                         set(),references,{BASE+16},[])
    assert result[0].size == (12 if protect == 'none' else 16)
    assert removed == ({12} if protect == 'none' else set())


def test_closed_self_loop_tail_follows_swallowed_callback():
    from collections import defaultdict

    from decompnet.rom.automatic_boundaries import _closed_loop_tails

    jump = lambda address: 0x08000000 | ((address >> 2) & 0x3ffffff)  # noqa: E731
    words = [0x27bdffe8, jump(BASE+4), 0, 0x27bdffe8, jump(BASE+16), 0,
             0x0c000000 | ((BASE+36) >> 2 & 0x3ffffff), 0, *BODY,
             0x3c088000, 0x2508100c, 0x03e00008, 0]
    image, functions, _ = fixture(words,cuts=(0,32,64,len(words)*4))
    refs = defaultdict(set, {BASE: {(64, 'code')}})
    result, removed = _closed_loop_tails(functions,image,'big',consoles.get('n64'),lambda _: (0,''),
                                         set(),refs,{BASE+32},[])
    assert result[0].size == 24 and removed == {24,28}
    # An independent entry into the discarded words prevents the repair.
    refs[BASE+24].add((64,'code'))
    result, removed = _closed_loop_tails(functions,image,'big',consoles.get('n64'),lambda _: (0,''),
                                         set(),refs,{BASE+32},[])
    assert result[0].size == 32 and not removed


@pytest.mark.parametrize('protect', [False, True])
def test_long_alignment_before_a_directly_called_entry(protect):
    call = 0x0c000000 | ((BASE+32) >> 2) & 0x3ffffff
    words = [0x8c820000, 0x03e00008, 0, 0,
             0xa0a60004, 0x24e7ffff, 0x04e1fffd, 0x24a5fffe,
             *BODY, call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0,16,32,32+len(BODY)*4,len(words)*4))
    symbols = [f'entry = 0x{BASE+16:08X};'] if protect else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 16 for fn in result) == protect
    assert any(fn.rom == 32 for fn in result)


@pytest.mark.parametrize('called', [False, True])
def test_alignment_call_folded_into_the_next_frame(called):
    apparent_call = 0x0c000000 | (BASE >> 2)&0x3ffffff
    words = [0x03e00008, 0, apparent_call, 0] + BODY
    image, functions, segments = fixture(words, cuts=(0,8,len(words)*4))
    symbols = [f'entry = 0x{BASE+8:08X};'] if called else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert [fn.rom for fn in result] == [0,8 if called else 16]


@pytest.mark.parametrize('entered', [False, True])
def test_backward_branch_filler_before_a_called_aligned_leaf(entered):
    call = 0x0c000000 | (BASE+16 >> 2)&0x3ffffff
    words = [0x8c820000, 0x03e00008, 0, 0x1440fffc, 0x8c820000, 0x03e00008, 0, call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0,12,16,28,44))
    symbols = [f'entry = 0x{BASE+12:08X};'] if entered else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 12 for fn in result) == entered


def test_three_alignment_words_after_a_closed_back_edge():
    call = 0x0c000000 | (BASE+32 >> 2)&0x3ffffff
    words = [0x8c820000, 0x24420001, 0xac820000, 0x1000fffc, 0, 0, 0, 0,
             0x8c820000, 0x03e00008, 0, call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0,20,24,28,32,44,60))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [fn.rom for fn in result] == [0,32,44]


def test_long_zero_prefix_before_disassembled_inline_data():
    words = [0x8c820000,0x03e00008,0]+[0]*17+[0x11111111]
    image, functions, segments = fixture(words,cuts=(0,12,16,len(words)*4))
    functions.pop()
    inline_data = {(80,BASE+80)}
    result = repair(functions,[],image,consoles.get('n64'),segments,inline_data=inline_data)
    assert [fn.rom for fn in result] == [0]
    assert [fn.rom for fn in repair(functions,[],image,consoles.get('n64'),segments)] == [0,12]


@pytest.mark.parametrize('case', ['padding', 'named', 'next_mapping'])
def test_unreachable_alignment_at_code_mapping_end(case):
    words = [0x8C820000, 0x03E00008, 0, 0x8E050074]
    image, functions, segments = fixture(words, cuts=(0, 12, 16))
    image += bytes(64)
    symbols = [f'entry = 0x{BASE+12:08X};'] if case == 'named' else ()
    if case == 'next_mapping':
        segments.append(Segment('other', 16, 80, BASE+64))
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert [fn.rom for fn in result] == ([0] if case == 'padding' else [0, 12])


def test_alignment_between_return_and_closed_frameless_entry():
    words = [0x03E00008, 0, 0x80FF80FF, 0x80FF80FF, 0x8C820000, 0x03E00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 8, 16, 28))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [(fn.rom, fn.size) for fn in result] == [(0, 8), (16, 12)]


@pytest.mark.parametrize('protected', [False, True])
def test_alignment_exposed_by_recovering_the_preceding_body(protected):
    words = BODY[:-2]+[0x8C820000, 0x03E00008, 0x27BD0018]+[0x8C820000, 0x80FF80FF, 0]+BODY
    image, functions, segments = fixture(words, cuts=(0, 12, 48, 80))
    symbols = [f'entry = 0x{BASE+36:08X};'] if protected else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom <= 36 < fn.rom+fn.size for fn in result) == protected


def test_terminal_alignment_before_float_fields_and_addresses():
    import struct

    words = [0x8C820000, 0x03E00008, 0, 0x8E050074]
    image, functions, segments = fixture(words, cuts=(0, 12, 16))
    image += struct.pack('>4f4I', 1, 50, -50, 0, BASE, BASE+4, BASE+8, BASE+4)
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [fn.rom for fn in result] == [0]


@pytest.mark.parametrize('case', ['delay', 'named', 'entry'])
def test_alignment_call_before_a_validated_frame_only_targets_a_delay_slot(case):
    target = BASE+48 if case == 'entry' else BASE+60
    call = 0x0C000000 | ((target >> 2) & 0x3FFFFFF)
    words = [0x8C820000, 0x03E00008, 0, call]+BODY+BODY
    image, functions, segments = fixture(words, cuts=(0, 12, 48, 80))
    symbols = [f'entry = 0x{BASE+12:08X};'] if case == 'named' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert [fn.rom for fn in result] == [0, 16 if case == 'delay' else 12, 48]


@pytest.mark.parametrize('case', ['data', 'named', 'bad_size'])
def test_address_record_after_closed_assembly_preserves_only_reachable_bodies(case):
    target = BASE+92
    call = 0x0C000000 | ((target >> 2) & 0x3FFFFFF)
    assembly = [0x20840001, 0, 0x03E00008, 0]
    record = [call, 0, 0x03E00008, 0, 44 if case == 'bad_size' else 48, *[BASE+0x400]*7]
    leaf = [0x8C820000, 0x24420001, 0x03E00008, 0]
    words = assembly+record+leaf+BODY
    image, functions, segments = fixture(words, cuts=(0, 80, 112))
    symbols = [f'entry = 0x{BASE+16:08X};'] if case == 'named' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    expected = [(0, 16), (64, 16), (80, 32)] if case == 'data' else [(0, 80), (80, 32)]
    assert [(fn.rom, fn.size) for fn in result] == expected


def test_folded_call_to_stack_restore_before_an_aligned_frame():
    target = BASE+48+20
    call = 0x0C000000 | ((target >> 2) & 0x3FFFFFF)
    words = [0x03E00008, 0, 0, call]+BODY+BODY
    words[17] = 0x8FBF0014
    image, functions, segments = fixture(words, cuts=(0, 8, 12, 48, 80))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [fn.rom for fn in result] == [0, 16, 48]


@pytest.mark.parametrize('entered', [False, True])
def test_folded_call_after_return_and_before_closed_leaf(entered):
    target = BASE+44
    call = 0x0C000000 | ((target >> 2) & 0x3FFFFFF)
    leaf = [0x8C820000, 0x03E00008, 0]
    words = [*leaf, 0, 0x03E00008, 0, 0xA2030071, call, *leaf, 0x8FB00010, 0x03E00008, 0x27BD0018]
    image, functions, segments = fixture(words, cuts=(0, 32, 44, 56))
    symbols = [f'entry = 0x{BASE+28:08X};'] if entered else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom <= 28 < fn.rom+fn.size for fn in result) == entered


def test_zero_alignment_can_run_to_end_of_mapping():
    words = [0x8C820000, 0x03E00008, 0, 0, 0, 0]
    image, functions, _ = fixture(words, cuts=(0, 12, 16, 24))
    result = repair(functions[:2], [], image+bytes(16), consoles.get('n64'), [Segment('code', 0, 24, BASE)])
    assert [fn.rom for fn in result] == [0]


@pytest.mark.parametrize('named',[False,True])
def test_called_frame_after_repeated_double_at_the_start_of_a_mapping(named):
    call = 0x0c000000 | ((BASE+32)>>2)&0x3ffffff
    words = [call,0,0x400921fb,0x54442d18,0x400921fb,0x54442d18,0,0,*BODY]
    image,all_functions,_ = fixture(words,cuts=(0,8,20,28,32,64))
    functions = [all_functions[i] for i in (0,2,4)]
    segments = [Segment('entry',0,20,BASE),Segment('code',20,64,BASE+20)]
    symbols = [f'entry_mid = 0x{BASE+20:08X};'] if named else []
    result = repair(functions,[],image,consoles.get('n64'),segments,symbols=symbols)
    assert (20 in {fn.rom for fn in result}) == named


def test_external_entries_only_reads_targets_within_adjacent_bodies():
    from types import SimpleNamespace

    from decompnet.rom.automatic_boundaries import _external_entries

    class References(dict):
        def __getitem__(self, address):
            assert 100 <= address < 132
            return super().__getitem__(address)

    first = SimpleNamespace(vram=100, rom=1000)
    last = SimpleNamespace(vram=116, rom=1016, size=16)
    references = References({96: {(0, '')}, 104: {(1008, '')}, 108: {(0, '')},
                             112: {(1028, ''), (1012, '')}, 132: {(0, '')}})
    assert _external_entries(first, last, [92, 100, 124, 132], sorted(references), references) == {100, 108, 124}


@pytest.mark.parametrize('named', [False, True])
def test_called_frame_directly_after_repeated_double(named):
    call = 0x0c000000 | ((BASE+32)>>2)&0x3ffffff
    words = [call, 0, 0, 0, 0x400921fb, 0x54442d18, 0x400921fb, 0x54442d18, *BODY]
    image, all_functions, _ = fixture(words, cuts=(0, 16, 28, 32, 64))
    functions = [all_functions[i] for i in (0, 2, 3)]
    segments = [Segment('entry', 0, 28, BASE), Segment('code', 28, 64, BASE+28)]
    symbols = [f'entry_mid = 0x{BASE+28:08X};'] if named else []
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert (28 in {fn.rom for fn in result}) == named
    # The same call can come from boot assembly outside the function list.
    from decompnet.rom.automatic_boundaries import leading_repeated_double
    assert leading_repeated_double(functions[1], functions[2], image, 'big', segments, set())
    changed = bytearray(image)
    changed[:4] = bytes(4)
    assert not leading_repeated_double(functions[1], functions[2], changed, 'big', segments, set())


def test_independent_assembly_tail_is_retained_inside_a_closed_leaf():
    from decompnet.rom.split import function_from_text

    words = [0x24820001,0x24a50002,0x00c02021,0,0x00451021,0xac820000,0x03e00008,0]
    image,functions,segments = fixture(words,cuts=(0,16,32))
    console = consoles.get('n64')
    data = []
    result = repair(functions,data,image,console,segments,
                    symbols=[f'{functions[1].name} = 0x{BASE+16:08X};'])
    body, = result
    asm = function_asm(body)
    assert body.size == 32 and console.function_status(body) == 'asm'
    assert function_from_text(body.name,asm,body.segment).entry_aliases == {BASE+16:functions[1].name}
    alias, = data
    assert (alias.name,alias.vram,alias.kind) == (functions[1].name,BASE+16,'func')
    # A separately named entry deeper in the tail requires its own review.
    assert len(repair(functions,[],image,console,segments,symbols=[
        f'tail = 0x{BASE+16:08X};\nthird = 0x{BASE+20:08X};',
    ])) == 2


@pytest.mark.parametrize('shared', [True, False])
def test_branch_in_a_sibling_overlay_does_not_split_another_overlay(shared):
    image, functions, segments = fixture()
    address = BASE + 12
    word = 0x0c000000 | ((address >> 2) & 0x3ffffff)
    other = RomFunction('sibling', BASE, 32, 'sibling', [AsmLine(32, BASE, word, 'jal', '')], Path())
    segments[0] = replace(segments[0], exclusive_ram_id='bank_slot')
    segments.append(Segment('sibling', 32, 48, BASE, 'bank_slot' if shared else ''))
    image += word.to_bytes(4, 'big') + bytes(12)
    result = repair(functions + [other], [], image, consoles.get('n64'), segments)
    assert [(fn.rom, fn.size) for fn in result if fn.rom < 32] == ([(0, 32)] if shared else [(0, 12), (12, 20)])


def test_five_scheduled_entry_instructions_are_kept_with_their_frame():
    lead = [0x308e00ff, 0x24050050, 0x01c50019, 0x3c028005, 0x24428198]
    image, functions, segments = fixture(lead + BODY, cuts=(0, 32, 52))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert [(fn.rom, fn.size) for fn in result] == [(0, 52)]


@pytest.mark.parametrize('protected', [False, True])
def test_branch_from_wide_padding_does_not_split_the_preceding_frame(protected):
    calls = [0x0c000000 | ((address >> 2) & 0x3ffffff) for address in (BASE, BASE+64)]
    body = [*BODY[:-2], 0, *BODY[-2:]]
    fill = [0, 0, 0, 0, 0x1440fffa, 0, 0]
    words = [*body, *fill, *BODY, calls[0], 0, calls[1], 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0,16,64,96,len(words)*4))
    symbols = [f'entry = 0x{BASE+52:08X};'] if protected else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert [(fn.rom, fn.size) for fn in result[:2]] == ([(0,16),(16,48)] if protected else [(0,36),(64,32)])


@pytest.mark.parametrize('protect', [False, True])
def test_zero_reservation_corroborates_alignment_after_a_return(protect):
    call = 0x0c000000 | (((BASE+128)>>2)&0x3ffffff)
    words = [*BODY, 0x24040002, 0x00851821, 0xac830030, 0x24460008,
             *([0]*20), *BODY, call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0,32,48,128,160,len(words)*4))
    symbols = [f'entry = 0x{BASE+40:08X};'] if protect else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 32 for fn in result) == protect
    assert any(fn.rom == 128 for fn in result)
    if not protect:
        assert not any(32 <= fn.rom < 128 for fn in result)


@pytest.mark.parametrize('case', ['worker', 'wrong restore', 'no incoming reference'])
def test_closed_worker_keeps_its_compiler_epilogue(case):
    entry = BASE+16
    call = 0x0c000000 | ((entry>>2)&0x03ffffff) if case != 'no incoming reference' else 0
    back = 0x08000000 | (((entry+12)>>2)&0x03ffffff)
    restore = 0x8fb00010 if case != 'wrong restore' else 0x8fb10010
    words = [call, 0, 0x03e00008, 0, 0x27bdffe8, 0xafbf0014, 0xafb00010, 0x26100001,
             back, 0, restore, 0x8fbf0014, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(words, cuts=(0,16,32,56))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    actual = [(fn.rom, fn.size) for fn in result]
    assert ((16,40) in actual) == (case == 'worker')


@pytest.mark.parametrize('protected', [False, True])
def test_long_zero_alignment_before_called_cache_leaf(protected):
    entry = BASE + 112
    call = 0x0c000000 | ((entry >> 2) & 0x3ffffff)
    tail = [0x10800003, 0, 0xbd190000, 0, 0x03e00008, 0]
    words = [*BODY, *([0]*20), *tail, call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 32, 36, 112, 136, len(words)*4))
    symbols = [f'entered = 0x{BASE+32:08X};'] if protected else []
    result = repair([functions[i] for i in (0,1,3,4)], [], image, consoles.get('n64'), segments, symbols=symbols)
    assert (32 in {fn.rom for fn in result}) == protected


@pytest.mark.parametrize('case', ['closed', 'named_padding', 'pointer_padding', 'uncalled', 'unclosed'])
def test_long_zero_alignment_before_closed_called_system_leaf(case):
    entry = BASE + 64
    call = 0x0c000000 | ((entry >> 2) & 0x3ffffff)
    # A coprocessor register read is real code but isn't an assembly-only leaf.
    leaf = [0x40024800, 0x03e00008, 0]
    if case == 'unclosed':
        leaf[1] = 0x03200008  # unresolved indirect jump
    caller = [call if case != 'uncalled' else 0x24020001, 0, 0x03e00008, 0]
    words = [*BODY, *([0] * 8), *leaf, *caller]
    if case == 'pointer_padding':
        words.extend([BASE + 32])
    image, functions, segments = fixture(words, cuts=(0, 32, 36, 64, 76, len(words)*4))
    symbols = [f'entered = 0x{BASE+32:08X};'] if case == 'named_padding' else []
    result = repair([functions[i] for i in (0, 1, 3, 4)], [], image, consoles.get('n64'), segments,
                    symbols=symbols)
    assert (32 in {fn.rom for fn in result}) == (case != 'closed')
    assert any(fn.rom == 64 for fn in result)


@pytest.mark.parametrize('case', ['pointer', 'pointer_into_padding', 'named_padding', 'unclosed', 'no_pointer'])
def test_long_zero_alignment_before_pointer_named_closed_function(case):
    entry = BASE + 64
    body = list(BODY)
    if case == 'unclosed':
        body[-2] = 0x03200008  # unresolved indirect jump
    words = [*BODY, *([0] * 8), *body]
    image, functions, segments = fixture(words, cuts=(0, 32, 36, 64, len(words)*4))
    if case != 'no_pointer':
        image += entry.to_bytes(4, 'big')
    if case == 'pointer_into_padding':
        image += (BASE + 32).to_bytes(4, 'big')
    symbols = [f'padding_entry = 0x{BASE+32:08X};'] if case == 'named_padding' else []
    result = repair([functions[i] for i in (0, 1, 3)], [], image, consoles.get('n64'), segments,
                    symbols=symbols)
    assert (32 in {fn.rom for fn in result}) == (case != 'pointer')
    assert any(fn.rom == 64 for fn in result)


@pytest.mark.parametrize('case', ['callback', 'entry_in_padding', 'no_reference', 'unclosed'])
def test_long_zero_alignment_before_materialized_closed_function(case):
    entry = BASE + 64
    body = list(BODY)
    if case == 'unclosed':
        body[-2] = 0x03200008
    words = [*BODY, *([0] * 8), *body, 0x3c058000, 0x24a51040, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 32, 36, 64, 96, len(words)*4))
    caller = functions[4]
    if case != 'no_reference':
        caller.lines[0] = replace(caller.lines[0], operands=f'$a1, %hi(func_{entry:08X})')
        caller.lines[1] = replace(caller.lines[1], operands=f'$a1, $a1, %lo(func_{entry:08X})')
    if case == 'entry_in_padding':
        image += (BASE + 32).to_bytes(4, 'big')
    result = repair([functions[i] for i in (0, 1, 3, 4)], [], image, consoles.get('n64'), segments)
    assert (32 in {fn.rom for fn in result}) == (case != 'callback')
    assert any(fn.rom == 64 for fn in result)


@pytest.mark.parametrize('case', ['sdk', 'unverified', 'interior_entry', 'interior_pointer', 'no_reference', 'wrong_target'])
def test_verified_sdk_trampoline_splits_from_handler_and_preserves_alignment(case, monkeypatch):
    entry = BASE+64
    target = entry+16+(4 if case == 'wrong_target' else 0)
    preamble = [0x3c1a0000 | ((target+0x8000) >> 16 & 0xffff), 0x275a0000 | (target & 0xffff),
                0x03400008, 0]
    words = [*BODY, *([0]*8), *preamble, *BODY, 0x3c058000, 0x24a51040, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 32, 36, 64, 112, len(words)*4))
    if case == 'interior_pointer':
        image += (entry+8).to_bytes(4, 'big')
    caller = functions[4]
    if case != 'no_reference':
        caller.lines[0] = replace(caller.lines[0], operands=f'$a1, %hi(func_{entry:08X})')
        caller.lines[1] = replace(caller.lines[1], operands=f'$a1, $a1, %lo(func_{entry:08X})')
    expected = b''.join(w.to_bytes(4, 'big') for w in preamble)
    console = consoles.get('n64')
    monkeypatch.setattr(console, 'sdk_assembly_identity', lambda code, **_: (
        {'linked_exact': True, 'separable_prefix': True} if code == expected and case != 'unverified' else None))
    symbols = [f'interior = 0x{entry+4:08X};'] if case == 'interior_entry' else []
    data = []
    result = repair([functions[i] for i in (0, 1, 3, 4)], data, image, console, segments, symbols=symbols)
    spans = {(fn.rom, fn.size) for fn in result}
    if case == 'sdk':
        assert (64, 16) in spans and (80, 32) in spans and not any(fn.rom == 32 for fn in result)
        assert any(symbol.name == f'D_{entry+16:08X}' and symbol.rom == 80 for symbol in data)
    else:
        assert (64, 16) not in spans


@pytest.mark.parametrize('case', ['directory', 'damaged directory', 'named entry'])
def test_terminal_scalar_alignment_before_halfword_data(case):
    data = [0, 0, 0x8000, 0x8000, 0x4000, 0x4000, 0, 27, 0xff800000, 0, 0, 0, *range(1,9)]
    if case == 'damaged directory':
        data[-1] += 4
    image, functions, _ = fixture([0, *BODY, 0x2d6b1919, *data], cuts=(4, 36, 40))
    segments = [Segment('code', 4, 40, BASE+12)]
    functions = [replace(fn, vram=fn.vram+8, lines=[replace(line,vram=line.vram+8) for line in fn.lines])
                 for fn in functions]
    symbols = [f'entered = 0x{BASE+44:08X};'] if case == 'named entry' else []
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert (36 in {fn.rom for fn in result}) == (case != 'directory')


@pytest.mark.parametrize('word,opcode', [(0, 36), (0xbf800000, 49)])
def test_typed_memory_access_preserves_data_after_closed_function(word, opcode):
    words = [*BODY, word, *([word] if word else []), 0x3c088000,
             opcode << 26 | 8 << 21 | 3 << 16 | 0x1020, 0x03e00008, 0]
    end = 40 if word else 36
    image, functions, segments = fixture(words, cuts=(0, 32, end, len(words)*4))
    carrier = functions[1]
    caller = functions[2]
    caller.lines[0] = replace(caller.lines[0], operands=f'$t0, %hi({carrier.name})')
    caller.lines[1] = replace(caller.lines[1], operands=f'$t1, %lo({carrier.name})($t0)')
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert carrier.name not in {fn.name for fn in result}
    assert [(d.rom, d.size) for d in data] == [(32, end-32)]


@pytest.mark.parametrize('valid', [True, False])
def test_terminal_all_ones_marker_before_display_modes(valid):
    from decompnet.rom.automatic_boundaries import terminal_display_modes

    words = [0, 0, *BODY, 0xffffffff, 0]
    image, functions, segments = fixture(words, cuts=(8, 40, 44))
    heights = [480,480,240,240,240,720] if valid else [480,480,240,240,240,900]
    for height in heights:
        image += (640 << 16 | height).to_bytes(4, 'big') + (511 << 16).to_bytes(4, 'big')
    assert terminal_display_modes(functions[-1], functions[0], image, 'big', segments) == valid


def test_default_color_pointer_assigned_to_initialized_record():
    from decompnet.rom.automatic_boundaries import default_color_word

    data_at = BASE+12
    init = [0x3c028000, 0x2442100c, 0xa600000c, 0xae000008,
            0xa6000014, 0xa6000016, 0xae020004]
    words = [0x24820001, 0x03e00008, 0, 0xff, *BODY, *init]
    image, functions, _ = fixture(words, cuts=(0, 12, 16, 48, len(words)*4))
    previous, data, following, _ = functions
    references = {data_at: {(48, 'code'), (52, 'code')}}
    assert default_color_word(data, previous, following, image, 'big', references, {following.vram})
    assert not default_color_word(data, previous, following, image, 'big', references, set())


@pytest.mark.parametrize('case',['table','branch','explicit','unknown'])
def test_function_pointer_array_is_data_when_no_control_flow_enters(case):
    words=BODY*4
    pointers=[BASE,BASE+32,BASE+64,BASE+96]
    if case=='unknown':
        pointers[-1]=0x8000abcd
    words += pointers
    if case=='branch':
        words[0]=0x10000000|(((BASE+128-(BASE+4))//4)&0xffff)
    image,functions,segments=fixture(words,cuts=(0,32,64,96,128,144))
    data=[]
    symbols=[f'entry = 0x{BASE+128:08X}; // type:func'] if case=='explicit' else ()
    result=repair(functions,data,image,consoles.get('n64'),segments,symbols=symbols)
    if case=='table':
        assert [(row.rom,row.size) for row in data]==[(128,16)]
        assert all(fn.rom!=128 for fn in result)
    else:
        assert any(fn.rom==128 for fn in result)

@pytest.mark.parametrize('case', ['shared', 'tail_not_called', 'interior_entry', 'data', 'changed_bytes'])
def test_called_single_instruction_entry_shares_closed_leaf(case):
    # Two callers use different entries into the same frameless computation.
    words = [0x24844000, 0x00041040, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 4, 16))
    caller_words = [0x0c000000 | (BASE >> 2 & 0x3ffffff), 0,
                    0x0c000000 | ((BASE+4 if case != 'tail_not_called' else BASE) >> 2 & 0x3ffffff), 0,
                    0x03e00008, 0]
    extra, callers, _ = fixture(caller_words, cuts=(0, 24))
    callers[0] = replace(callers[0], rom=16, vram=BASE+16,
                         lines=[replace(line, rom=line.rom+16, vram=line.vram+16) for line in callers[0].lines])
    image += extra
    functions += callers
    segments = [Segment('code', 0, len(image), BASE)]
    data = []
    symbols = ['inside = 0x80001008; // type:func'] if case == 'interior_entry' else []
    if case == 'data':
        data.append(DataSymbol('table', BASE+8, 8, 4, 'data'))
    if case == 'changed_bytes':
        functions[0].lines[0] = replace(functions[0].lines[0], word=0x24844001)
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    if case == 'shared':
        assert result[0].size == 16
        assert result[0].entry_aliases == {BASE+4: functions[1].name}
        assert any(d.vram == BASE+4 and d.kind == 'func' for d in data)
    elif case == 'tail_not_called':
        assert result[0].size == 16 and not result[0].entry_aliases
    else:
        assert [f.size for f in result[:2]] == [4, 12]


def test_shared_called_leaf_allows_its_own_internal_branches():
    words = [0x24844000, 0x10800001, 0, 0x00041040, 0x03e00008, 0]
    image, functions, _ = fixture(words, cuts=(0, 4, 24))
    callers = [0x0c000000 | (BASE >> 2 & 0x3ffffff), 0,
               0x0c000000 | ((BASE+4) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    extra, others, _ = fixture(callers, cuts=(0, 24))
    others[0] = replace(others[0], rom=24, vram=BASE+24,
                        lines=[replace(line, rom=line.rom+24, vram=line.vram+24) for line in others[0].lines])
    image += extra
    result = repair(functions + others, [], image, consoles.get('n64'), [Segment('code', 0, len(image), BASE)])
    assert result[0].size == 24
    assert result[0].entry_aliases == {BASE+4: functions[1].name}


@pytest.mark.parametrize('protect', [None, 'symbol', 'not_called'])
def test_duplicate_return_delay_word_before_called_entry_is_padding(protect):
    delay = 0xac82003c
    before = [0x8c820000, 0x8c830004, 0x03e00008, delay]
    after = [0x3c0b4780, 0x03e00008, 0]
    words = before + [delay] + after
    called = BASE+20 if protect != 'not_called' else BASE
    words += [0x0c000000 | ((called >> 2) & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 16, 20, 32, 48))
    symbols = [f'entry = 0x{BASE+16:08X};'] if protect == 'symbol' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 16 for fn in result) == (protect is not None)
    assert image[16:20] == words[4].to_bytes(4, 'big')


@pytest.mark.parametrize('case', ['called', 'merged', 'not_called', 'non_nop', 'incomplete', 'foreign'])
def test_called_return_delay_nop_keeps_its_entry_symbol(case):
    first = [0x27bdffe8, 0xafbf0014, 0x8fbf0014, 0x27bd0018, 0x03e00008]
    next_body = [0x27bdffe8, 0xafbf0014, 0x24020001, 0x8fbf0014, 0x03e00008,
                 0 if case == 'incomplete' else 0x27bd0018]
    destination = BASE+20 if case != 'not_called' else BASE
    call = 0x0c000000 | ((destination >> 2) & 0x3ffffff)
    call_next = 0x0c000000 | (((BASE if case == 'merged' else BASE+24) >> 2) & 0x3ffffff)
    words = first + [0x24020001 if case == 'non_nop' else 0] + next_body + [call, 0, call_next, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 20, 24, 48, 72))
    if case == 'foreign':
        segments = [Segment('code', 0, 48, BASE), Segment('caller', 48, 72, BASE+48)]
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    if case in ('called', 'merged'):
        head = next(fn for fn in result if fn.rom == 0)
        assert head.size == 24 and head.lines[-1].word == 0
        assert not any(fn.rom == 20 for fn in result)
        assert any(fn.rom == 24 for fn in result)
        assert any(s.rom == 20 and s.vram == BASE+20 and s.kind == 'func' for s in data)
    else:
        assert not any(s.rom == 20 and s.kind == 'func' for s in data)


@pytest.mark.parametrize('protect', [None, 'symbol', 'frame_mismatch', 'transfer'])
def test_unentered_framed_continuation_can_join(protect):
    words = [0x27bdffe0, 0xafbf001c, 0x08000410 if protect == 'transfer' else 0x24840001,
             0x24020001,
             0x8fbf001c, 0x03e00008, 0x27bd0018 if protect == 'frame_mismatch' else 0x27bd0020]
    image, functions, segments = fixture(words, cuts=(0, 12, 28))
    symbols = [f'other_entry = 0x{BASE+12:08X};'] if protect == 'symbol' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    if protect is None:
        assert [(fn.rom, fn.size) for fn in result] == [(0, 28)]
    else:
        assert any(fn.rom == 12 for fn in result)


def test_continuation_join_is_kept_without_other_repairs():
    words = [0x27bdffd0, 0xafbf002c, 0x03a0f021, 0x00431021,
             0x87c3001c, 0x03c0e821, 0x8fbf002c, 0x03e00008, 0x27bd0030]
    image, functions, segments = fixture(words, cuts=(0, 16, 36))
    logs = []
    result = repair(functions, [], image, consoles.get('n64'), segments, log=logs.append)
    assert [(fn.rom, fn.size) for fn in result] == [(0, 36)]
    assert any('Joined 1 unentered framed continuations' in line for line in logs)


@pytest.mark.parametrize('case', ['valid', 'named', 'stack_load', 'transfer', 'frame_mismatch'])
def test_float_load_scheduled_before_frame_can_join_unentered_continuation(case):
    first = 0xc7a80000 if case == 'stack_load' else 0xc4e80000  # lwc1 from $sp or $a3
    tail = 0x08000410 if case == 'transfer' else 0xe7a60004
    restore = 0x27bd0020 if case == 'frame_mismatch' else 0x27bd0028
    words = [first, 0x27bdffd8, 0xf7b80020, tail, 0x46001007, 0xd7b80020, 0x03e00008, restore]
    image, functions, segments = fixture(words, cuts=(0, 16, 32))
    symbols = [f'other_entry = 0x{BASE+16:08X};'] if case == 'named' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    if case == 'valid':
        assert [(fn.rom, fn.size) for fn in result] == [(0, 32)]
        assert b''.join(line.word.to_bytes(4, 'big') for line in result[0].lines) == image
    else:
        assert any(fn.rom == 16 for fn in result)


@pytest.mark.parametrize('case', ['alignment', 'called_tail', 'called_alignment', 'named_tail'])
def test_removed_call_like_alignment_does_not_protect_a_later_continuation(case):
    def call(offset):
        return 0x0c000000 | (((BASE + offset) >> 2) & 0x3ffffff)

    previous = [0x27bdffe0, 0xafbf001c, 0x8fbf001c, 0x03e00008, 0x27bd0020]
    filler = [call(52)]
    other = [0x8fa20010, 0x03e00008, 0]
    head = [0xc4e80000, 0x27bdffd8, 0xf7b80020, 0xe7a60004]
    tail = [0x46001007, 0xd7b80020, 0x03e00008, 0x27bd0028]
    driver = [call(24), 0, call(36), 0]
    if case == 'called_tail':
        driver += [call(52), 0]
    elif case == 'called_alignment':
        driver += [call(20), 0]
    driver += [0x03e00008, 0]
    words = previous + filler + other + head + tail + driver
    image, functions, segments = fixture(words, cuts=(0, 20, 24, 36, 52, 68, len(words)*4))
    symbols = [f'other_entry = 0x{BASE+52:08X};'] if case == 'named_tail' else ()
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    if case == 'alignment':
        assert next(fn for fn in result if fn.rom == 36).size == 32
        assert not any(fn.rom == 52 for fn in result)
    else:
        assert any(fn.rom == 52 for fn in result)


@pytest.mark.parametrize('case', ['valid', 'named', 'nonzero_padding', 'not_called', 'bad_constant'])
def test_leading_constant_before_called_frame_is_left_in_image(case):
    call = 0x0c000000 | (((BASE+32 if case != 'not_called' else BASE+64)>>2)&0x3ffffff)
    words = [0,0,0x4197d784,0,0x30000000,0,0,0,*BODY,call,0,0x03e00008,0]
    if case == 'nonzero_padding': words[6] = 1
    if case == 'bad_constant': words[2] = 0x7ff00000
    image, functions, _ = fixture(words, cuts=(16,20,32,64,80))
    functions.pop(1)
    symbols = [f'entry = 0x{BASE+16:08X};'] if case == 'named' else []
    result = repair(functions, [], image, consoles.get('n64'), [Segment('code',16,len(image),BASE+16)], symbols=symbols)
    assert (16 in {fn.rom for fn in result}) == (case != 'valid')
    assert image[16:20] == bytes.fromhex('30000000')


@pytest.mark.parametrize('case', ['valid', 'named', 'nonsmooth', 'mapped_table'])
def test_terminal_branch_shaped_word_before_smooth_halfword_table(case):
    values = [-2705,-2987,-3105,-3195,-3270,-3337,-3398,-3453,-3505,-3553,-3599,-3643,
              -3685,-3725,-3763,-3800,-3836,-3871,-3905,-3938,-3970,-4001,-4032,-4061,
              -4090,-4120,-4148,-4176,-4204,-4231,-4257,-4283]
    if case == 'nonsmooth': values[7] = 100
    pairs = [((a&0xffff)<<16)|(b&0xffff) for a,b in zip(values[::2],values[1::2])]
    words = [0,0,0,*BODY,0x563f2462,*pairs]
    image, functions, _ = fixture(words, cuts=(12,44,52))
    segments = [Segment('code',12,48,BASE+12)]
    if case == 'mapped_table': segments.append(Segment('other',48,len(image),BASE+0x1000))
    symbols = [f'entry = 0x{BASE+44:08X};'] if case == 'named' else []
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols)
    assert (44 in {fn.rom for fn in result}) == (case != 'valid')
    assert image[44:48] == bytes.fromhex('563f2462')


@pytest.mark.parametrize('indirect', [False, True])
def test_leading_string_references_are_kept_as_data_unless_called_indirectly(indirect):
    call = 0x0c000000 | (((BASE+32)>>2)&0x3ffffff)
    words = [0,0,0x4197d784,0,0x30000000,0,0,0,*BODY,0x3c128000,0x26521010,
             0x0240f809 if indirect else call,0,0x03e00008,0]
    image, functions, _ = fixture(words, cuts=(16,20,32,64,88))
    functions.pop(1)
    caller = functions[-1]
    caller.lines[0] = replace(caller.lines[0], operands=f'$s2, %hi({functions[0].name})')
    caller.lines[1] = replace(caller.lines[1], operands=f'$s2, $s2, %lo({functions[0].name})')
    data = []
    result = repair(functions, data, image, consoles.get('n64'), [Segment('code',16,len(image),BASE+16)])
    assert (16 in {fn.rom for fn in result}) == indirect
    assert [(d.rom,d.size) for d in data] == ([] if indirect else [(16,4)])


@pytest.mark.parametrize('case', ['valid', 'interior', 'stack', 'one_store', 'unknown_store', 'unclosed', 'data'])
def test_global_initializer_falls_through_to_a_closed_frame(case):
    # The original bytes execute two global stores before entering a framed tail.
    prefix = [0x3c088000, 0x24090001, 0xad090000, 0xad090004]
    if case == 'stack':prefix[3] = 0xafa90004
    if case == 'one_store':prefix[3] = 0
    if case == 'unknown_store':prefix[3] = 0xad490004  # the temporary base has no known address
    tail = list(BODY)
    if case == 'unclosed':tail[-1] = 0
    image, functions, segments = fixture(prefix+tail, cuts=(0, 16, 48))
    symbols = [f'interior = 0x{BASE+4:08X};'] if case == 'interior' else ()
    data = [DataSymbol('overlap', BASE+8, 8, 4, 'data')] if case == 'data' else []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    if case == 'valid':
        assert [(fn.rom, fn.size) for fn in result] == [(0, 48)]
        assert result[0].entry_aliases == {BASE+16: f'func_{BASE+16:08X}'}
    else:
        assert any(fn.rom == 16 for fn in result)


@pytest.mark.parametrize('case', ['valid', 'interior', 'saved_float', 'store', 'unclosed', 'data'])
def test_float_setup_falls_through_to_a_closed_frame(case):
    prefix = [0x3c013e22, 0x3421f984, 0x44810000, 0, 0x46006302,
              0x3c018001, 0xd4202000, 0x46006321, 0x46206302]
    if case == 'saved_float': prefix[2] = 0x4481a000
    if case == 'store': prefix[3] = 0xaca40000
    tail = list(BODY)
    if case == 'unclosed': tail[-1] = 0
    image, functions, segments = fixture(prefix+tail, cuts=(0, 36, 68))
    symbols = [f'interior = 0x{BASE+4:08X};'] if case == 'interior' else ()
    data = [DataSymbol('overlap', BASE+8, 8, 4, 'data')] if case == 'data' else []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    if case == 'valid':
        assert [(fn.rom, fn.size) for fn in result] == [(0, 68)]
        assert result[0].entry_aliases == {BASE+36: f'func_{BASE+36:08X}'}
    else:
        assert any(fn.rom == 36 for fn in result)


@pytest.mark.parametrize('case', ['moves', 'not_moves', 'interior', 'head_interior', 'data'])
def test_called_argument_shuffle_preserves_shared_leaf_entry(case):
    from decompnet.rom.automatic_boundaries import shared_called_leaf

    words = [0x00a03025, 0x00802825, 0x00a61021, 0x03e00008, 0]
    if case == 'not_moves':
        words[0] = 0xaca60000
    image, functions, segments = fixture(words, cuts=(0, 8, 20))
    data = [DataSymbol('table', BASE+12, 12, 4, 'data')] if case == 'data' else []
    entered = {BASE+12} if case == 'interior' else {BASE+4} if case == 'head_interior' else set()
    assert shared_called_leaf(*functions[:2], image, consoles.get('n64'), 'big', segments, entered, data) == (case == 'moves')


def test_shared_called_fpu_entry_does_not_need_a_compiler_prologue():
    from decompnet.rom.automatic_boundaries import shared_called_leaf

    words = [0x00a03025, 0x00802825, 0x44865000, 0x3c083f80, 0x44888000,
             0xc4a40000, 0x460a8283, 0xe4840000, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 8, 40))
    assert shared_called_leaf(*functions, image, consoles.get('n64'), 'big', segments, set(), [])


def test_uncalled_argument_shuffle_keeps_called_tail_entry():
    words = [0x00a03025, 0x00802825, 0x00a61021, 0x03e00008, 0,
             0x0c000000 | ((BASE+8) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 8, 20, 36))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert result[0].size == 20
    assert result[0].entry_aliases == {BASE+8: functions[1].name}


@pytest.mark.parametrize('prefix, joined', [(0x24844000, True), (0x24854000, False), (0xac840000, False)])
def test_one_word_argument_adjustment_preserves_called_leaf(prefix, joined):
    words = [prefix, 0x00041040, 0x03e00008, 0,
             0x0c000000 | ((BASE+4) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 4, 16, 32))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert (result[0].size == 16) == joined
    if joined:
        assert result[0].entry_aliases == {BASE+4: functions[1].name}


@pytest.mark.parametrize('case', ['valid', 'wrong_return', 'changed_ra', 'external_interior', 'data'])
def test_shared_assembly_return_wrapper_preserves_entries(case):
    from decompnet.rom.automatic_boundaries import shared_return_wrapper

    words = [0x03e0c825, 0x3c1f8000, 0x27ff101c, 0xc4840000,
             0x46042002, 0x03e00008, 0, 0x03200008, 0x46000004]
    if case == 'wrong_return':
        words[2] += 4
    if case == 'changed_ra':
        words[3] = 0x27ff0004
    image, functions, segments = fixture(words, cuts=(0, 12, 28, 36))
    entered = {BASE+16} if case == 'external_interior' else set()
    data = [DataSymbol('data', BASE+16, 16, 4, 'data')] if case == 'data' else []
    assert shared_return_wrapper(*functions, image, consoles.get('n64'), 'big', segments, entered, data) == (case == 'valid')


def test_shared_assembly_return_wrapper_joins_all_three_parts():
    words = [0x03e0c825, 0x3c1f8000, 0x27ff101c, 0xc4840000,
             0x46042002, 0x03e00008, 0, 0x03200008, 0x46000004,
             0x0c000000 | (BASE >> 2 & 0x3ffffff), 0,
             0x0c000000 | ((BASE+12) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 12, 28, 36, 60))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert result[0].size == 36
    assert result[0].entry_aliases == {BASE+12: functions[1].name, BASE+28: functions[2].name}
    assert {d.vram for d in data} >= {BASE+12, BASE+28}


@pytest.mark.parametrize('case', ['jump', 'no_jump', 'internal_jump', 'delay_jump', 'overlap'])
def test_called_assembly_loop_ends_before_independently_jumped_entry(case):
    loop = [0x912c0000, 0x256bffff, 0x1d60fffd, 0x25290001, 0x03e00008, 0]
    continuation = [0x240b0003, 0x0c000000 | ((BASE+16) >> 2 & 0x3ffffff), 0,
                    0x03e00008, 0]
    source = [0x0c000000 | ((BASE+16) >> 2 & 0x3ffffff), 0,
              0x08000000 | ((BASE+40) >> 2 & 0x3ffffff), 0]
    if case == 'no_jump':
        source[2] = 0
    if case == 'internal_jump':
        source[2] = 0
        continuation[0] = 0x08000000 | ((BASE+40) >> 2 & 0x3ffffff)
    if case == 'delay_jump':
        source[1] = 0x10000001
    image, functions, segments = fixture(source+loop+continuation, cuts=(0, 16, 60))
    if case == 'overlap':
        segments.append(Segment('ambiguous', 0, len(image), BASE))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    assert any(fn.vram == BASE+40 for fn in result) == (case == 'jump')


@pytest.mark.parametrize('case', ['valid', 'no_back_edge', 'bad_target', 'external', 'data'])
def test_backward_loop_preserves_the_callable_entry(case):
    from decompnet.rom.automatic_boundaries import backward_loop_entry

    words = [0x51000004, 0x00001025, 0x90880000, 0x5100fffc, 0, 0x03e00008, 0]
    if case == 'no_back_edge':
        words[3] = 0x51000001
    if case == 'bad_target':
        words[0] = 0x5100ffff
    image, functions, segments = fixture(words, cuts=(0, 8, 28))
    entered = {BASE+12} if case == 'external' else set()
    data = [DataSymbol('table', BASE+12, 12, 4, 'data')] if case == 'data' else []
    assert backward_loop_entry(*functions, image, consoles.get('n64'), 'big', segments, entered, data) == (case == 'valid')


def test_backward_loop_repair_keeps_the_real_entry():
    words = [0x51000004, 0x00001025, 0x90880000, 0x5100fffc, 0, 0x03e00008, 0,
             0x0c000000 | ((BASE+8) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 8, 28, 44))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert result[0].size == 28
    assert result[0].entry_aliases == {BASE+8: functions[1].name}
    assert any(d.vram == BASE+8 and d.kind == 'func' for d in data)


@pytest.mark.parametrize('case', ['valid', 'unmatched_store', 'bad_tail', 'external', 'data'])
def test_cache_fallthrough_preserves_the_called_tail(case):
    from decompnet.rom.automatic_boundaries import cache_fallthrough

    words = [0x3c088000, 0x8d050100, 0x24a5ffc0, 0xad050100, 0x00402825,
             0xbcad0000, 0xbcad0010, 0x24840004, 0x03e00008, 0]
    if case == 'unmatched_store':
        words[3] = 0xad050104
    if case == 'bad_tail':
        words[6] = 0
    image, functions, segments = fixture(words, cuts=(0, 20, 40))
    entered = {BASE+4} if case == 'external' else set()
    data = [DataSymbol('data', BASE+24, 24, 4, 'data')] if case == 'data' else []
    assert cache_fallthrough(*functions, image, consoles.get('n64'), 'big', segments, entered, data) == (case == 'valid')


def test_cache_fallthrough_repair_keeps_the_tail_symbol():
    words = [0x3c088000, 0x8d050100, 0x24a5ffc0, 0xad050100, 0x00402825,
             0xbcad0000, 0xbcad0010, 0x24840004, 0x03e00008, 0,
             0x0c000000 | ((BASE+20) >> 2 & 0x3ffffff), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 20, 40, 56))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert result[0].size == 40
    assert result[0].entry_aliases == {BASE+20: functions[1].name}
    assert any(d.vram == BASE+20 and d.kind == 'func' for d in data)


@pytest.mark.parametrize('kind', ['assembly', 'shape', 'linked'])
def test_cache_fallthrough_does_not_absorb_identified_sdk_tail(monkeypatch, kind):
    from decompnet.rom.automatic_boundaries import cache_fallthrough

    words = [0x3c088000, 0x8d050100, 0x24a5ffc0, 0xad050100, 0x00402825,
             0xbcad0000, 0xbcad0010, 0x24840004, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 20, 40))
    console = consoles.get('n64')
    monkeypatch.setattr(console, f'sdk_{kind}_identity', lambda *args, **kwargs: {'name': 'sdk'})
    monkeypatch.setattr(console, f'sdk_{kind}_sizes', (0, 100) if kind == 'shape' else (20,))
    assert not cache_fallthrough(*functions, image, console, 'big', segments, set(), [])


@pytest.mark.parametrize('case', ['loaded', 'missing_double', 'missing_float', 'entry', 'pointer', 'clobbered'])
def test_segment_start_inside_loaded_floating_constants_is_data(case):
    # The double starts in the preceding data segment; its second word and a
    # separately loaded float were mistaken for a function at the code start.
    address = BASE + 4
    hi = 0x3c010000 | ((BASE + 0x8000) >> 16)
    double = 0xd4200000 | (BASE & 0xffff)
    single = 0xc4200000 | ((BASE + 8) & 0xffff)
    words = [0x3f1a36e2, 0xeb1c432d, 0x38d1b717, 0, *BODY,
             hi, double, hi, single, 0x03e00008, 0]
    if case == 'missing_double': words[13] = 0
    if case == 'missing_float': words[15] = 0
    if case == 'clobbered': words[13] = 0x24010000
    image, functions, _ = fixture(words, cuts=(0, 4, 12, 16, 48, 72))
    functions = [functions[1], *functions[3:]]
    segments = [Segment('code', 4, len(image), address)]
    if case == 'pointer': image += address.to_bytes(4, 'big')
    symbols = [f'entry = 0x{address:08X}; // type:func'] if case == 'entry' else []
    data = [DataSymbol('constant', BASE, 0, 4, 'data')]
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 4 for fn in result) == (case != 'loaded')
    assert any(item.rom == 4 and item.size == 8 for item in data) == (case == 'loaded')


@pytest.mark.parametrize('case', ['record', 'no_load', 'no_stack_address', 'call', 'pointer', 'open_predecessor'])
def test_closed_overlay_terminal_loaded_pointer_record_is_data(case):
    address = BASE + 12
    upper = ((address + 0x8000) >> 16) & 0xffff
    inside = address + 4
    words = [0x03e00008, 0, 0, 0x800a1000, 4,
             0x3c010000 | upper, 0x8c220000 | (address & 0xffff),
             0x3c030000 | ((inside + 0x8000) >> 16), 0x24630000 | (inside & 0xffff),
             0xafa30004, 0x03e00008, 0]
    if case == 'no_load': words[6] = 0
    if case == 'no_stack_address': words[9] = 0
    if case == 'call': words[10] = 0x0c000000 | ((address >> 2) & 0x3ffffff)
    if case == 'open_predecessor': words[0] = 0
    image, functions, _ = fixture(words, cuts=(0, 8, 12, 20, 48))
    functions = [functions[0], functions[2], functions[3]]
    # The assembly reader annotates both halves of a typed symbolic access.
    functions[2].lines[0] = replace(functions[2].lines[0], operands=f'$at, %hi({functions[1].name})')
    functions[2].lines[1] = replace(functions[2].lines[1], operands=f'$v0, %lo({functions[1].name})($at)')
    segments = [Segment('overlay', 0, 20, BASE), Segment('caller', 20, 48, BASE + 20)]
    if case == 'pointer': image += address.to_bytes(4, 'big')
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert any(fn.rom == 12 for fn in result) == (case != 'record')
    assert any(item.rom == 12 and item.size == 8 for item in data) == (case == 'record')


@pytest.mark.parametrize('case', ['stale', 'table_source', 'pointer', 'interior_pointer', 'incoming', 'changed',
                                  'uncalled_next', 'uncalled_source', 'open_source', 'different_relocation'])
def test_stale_code_copy_between_return_and_called_frame(case):
    from collections import defaultdict

    from decompnet.rom.automatic_boundaries import stale_code_copies

    prior = [0x27bdffe8] + [0x24840001+i for i in range(13)] + [0x03e00008, 0x27bd0018]
    copy = prior[3:11]
    if case == 'changed': copy[0] = 0x24850001
    if case == 'open_source': prior[-2] = 0
    if case == 'different_relocation': copy[0] = 0x24840099
    words = prior + copy + BODY + BODY
    image, functions, segments = fixture(words, cuts=(0, 64, 96, 128, 160))
    ghost = functions[1]
    if case in ('pointer', 'interior_pointer'):
        image += (ghost.vram+(4 if case == 'interior_pointer' else 0)).to_bytes(4, 'big')
    references = defaultdict(set)
    for target in (functions[0].vram, functions[2].vram):
        references[target].add((len(image), 'code'))
        image += (0x0c000000 | (target >> 2 & 0x3ffffff)).to_bytes(4, 'big')
    if case == 'incoming': references[ghost.vram+4].add((0, 'code'))
    calls = {functions[0].vram, functions[2].vram}
    if case == 'uncalled_next': calls.remove(functions[2].vram)
    if case in ('uncalled_source', 'table_source'): calls.remove(functions[0].vram)
    if case == 'table_source':
        image += b''.join(functions[i].vram.to_bytes(4, 'big') for i in (0, 2, 3))
    def owner(fn): return (0, '')
    found = stale_code_copies(functions, image, 'big', consoles.get('n64'), segments, owner, set(),
                              references, calls, [])
    assert ((ghost.rom, ghost.vram) in found) == (case in ('stale', 'table_source'))


def test_complete_duplicate_function_is_not_a_stale_fragment():
    from collections import defaultdict

    from decompnet.rom.automatic_boundaries import stale_code_copies

    wrapper = [0x3c058005, 0x8ca52458, 0x27bdffe8, 0xafbf0010, 0x0c001d7f,
               0, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(wrapper + wrapper + BODY, cuts=(0, 36, 72, 104))
    references = defaultdict(set)
    for target in (functions[0].vram, functions[2].vram):
        references[target].add((len(image), 'code'))
        image += (0x0c000000 | (target >> 2 & 0x3ffffff)).to_bytes(4, 'big')
    calls = {functions[0].vram, functions[2].vram}
    found = stale_code_copies(functions, image, 'big', consoles.get('n64'), segments,
                              lambda fn: (0, ''), set(), references, calls, [])
    assert (functions[1].rom, functions[1].vram) not in found


def test_stale_copy_requires_identical_instructions():
    from decompnet.rom.automatic_boundaries import _same_stale_instructions

    old = [0xafbf0034, 0x0c014000, 0xafb00030, 0x24040005, 0x27a50010, 0x0c016a90,
           0x00003021, 0x27a40010, 0x3c068008, 0x24c67358, 0x0c013eb0, 0x27a5002c]
    new = [0xafbf0034, 0x0c0140e0, 0xafb00030, 0x24040005, 0x27a50010, 0x0c016b70,
           0x00003021, 0x27a40010, 0x3c068008, 0x24c676d8, 0x0c013f90, 0x27a5002c]
    image = b''.join(word.to_bytes(4, 'big') for word in old+new)
    assert not _same_stale_instructions(image, 0, len(old)*4, len(old)*4, 'big')
    image = b''.join(word.to_bytes(4, 'big') for word in old+old)
    assert _same_stale_instructions(image, 0, len(old)*4, len(old)*4, 'big')
    new[9] += 4
    image = b''.join(word.to_bytes(4, 'big') for word in old+new)
    assert not _same_stale_instructions(image, 0, len(old)*4, len(old)*4, 'big')


def test_stale_copy_does_not_equate_distinct_callees():
    from decompnet.rom.automatic_boundaries import _same_stale_instructions

    first = [0x3c028006, 0x8c420120, 0x27bdffe8, 0x10400003, 0xafbf0010,
             0x0c000500, 0, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    second = first.copy()
    second[5] = 0x0c000506
    image = b''.join(word.to_bytes(4,'big') for word in first+second)
    assert not _same_stale_instructions(image, 0, len(first)*4, len(first)*4, 'big')


@pytest.mark.parametrize('case', ['delayed', 'branch_before_frame', 'different_register', 'open_next',
                                  'incoming', 'pointer', 'uncalled_next'])
def test_stale_copy_before_called_delayed_frame(case):
    from collections import defaultdict

    from decompnet.rom.automatic_boundaries import stale_code_copies

    prior = [0x27bdffe8] + [0x24840001+i for i in range(13)] + [0x03e00008, 0x27bd0018]
    next_body = [0x3c0e8008, 0x8dce2ccc, *BODY]
    if case == 'branch_before_frame': next_body[1] = 0x10000001
    if case == 'different_register': next_body[1] = 0x8dcf2ccc
    if case == 'open_next': next_body[-2] = 0
    image, functions, segments = fixture(prior + prior[3:11] + next_body + BODY,
                                          cuts=(0, 64, 96, 136, 168))
    ghost = functions[1]
    references = defaultdict(set)
    for target in (functions[0].vram, functions[2].vram):
        references[target].add((len(image), 'code'))
        image += (0x0c000000 | (target >> 2 & 0x3ffffff)).to_bytes(4, 'big')
    if case == 'incoming': references[ghost.vram+4].add((0, 'code'))
    if case == 'pointer': image += ghost.vram.to_bytes(4, 'big')
    calls = {functions[0].vram, functions[2].vram}
    if case == 'uncalled_next': calls.remove(functions[2].vram)
    found = stale_code_copies(functions, image, 'big', consoles.get('n64'), segments,
                              lambda fn: (0, ''), set(), references, calls, [])
    assert ((ghost.rom, ghost.vram) in found) == (case == 'delayed')


def test_stale_copy_exposed_by_closing_previous_function():
    prior = [0x27bdffe8] + [0x24840001+i for i in range(13)] + [0x03e00008, 0x27bd0018]
    next_body = [0x3c0e8008, 0x8dce2ccc, *BODY]
    call = lambda address: 0x0c000000 | ((address >> 2) & 0x3ffffff)
    words = prior + prior[3:11] + next_body + BODY + [call(BASE), 0, call(BASE+96), 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 96, 136, 168, 192))
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert any(fn.vram == BASE and fn.size == 64 for fn in result)
    assert not any(fn.vram == BASE+64 for fn in result)
    assert any(fn.vram == BASE+96 for fn in result)
    assert any(item.vram == BASE+64 and item.size == 32 and item.boundary_proven for item in data)


def test_code_table_names_only_contiguous_distinct_starts_outside_code():
    from decompnet.rom.automatic_boundaries import _code_table_entries

    image, functions, segments = fixture(BODY*3, cuts=(0, 32, 64, 96))
    entries = [fn.vram for fn in functions]
    packed = b''.join(value.to_bytes(4, 'big') for value in entries)
    assert _code_table_entries(functions, image + packed, 'big', segments) == set(entries)
    assert not _code_table_entries(functions, image + packed[:8], 'big', segments)
    assert not _code_table_entries(functions, image + packed[:4]*3, 'big', segments)
    assert not _code_table_entries(functions, image + packed, 'big', [Segment('all', 0, len(image)+12, BASE)])


@pytest.mark.parametrize('case', ['invalid delay', 'valid delay', 'independent caller'])
def test_undefined_branch_in_link_delay_does_not_cut_another_body(case):
    # A conditional link with another branch in its delay slot cannot establish a defined call target.
    target = BASE+28
    bad_link = 0x04f10000 | (((target-(BASE+4))//4) & 0xffff)
    words = [bad_link, 0x1000ffff if case != 'valid delay' else 0, 0x1000ffff, 0, *BODY]
    if case == 'independent caller':
        words += [0x0c000000 | ((target >> 2) & 0x3ffffff),0,0x03e00008,0]
    image, functions, segments = fixture(words, cuts=(0,12,16,28,48,len(words)*4) if len(words)*4>48 else (0,12,16,28,48))
    result = repair(functions, [], image, consoles.get('n64'), segments)
    head = next(fn for fn in result if fn.rom == 16)
    assert head.size == (32 if case == 'invalid delay' else 12)


@pytest.mark.parametrize('case', ['valid', 'wrong_slot', 'missing_restore', 'entered_gap', 'entered_tail', 'gap_data', 'terminal_jump', 'terminal_break', 'tail_jump', 'out_of_frame'])
def test_saved_stack_body_retains_independently_entered_restore(case):
    from decompnet.rom.automatic_boundaries import saved_stack_shared_tail

    registers = (16, 17, 18, 19, 20, 31)
    stores = [0xaf000000 | (29 << 21) | (reg << 16) | (i*4) for i, reg in enumerate(registers)]
    loads = [0x8c000000 | (29 << 21) | (reg << 16) | (i*4) for i, reg in enumerate(registers)]
    head = [0x27bdffc0, *stores, 0x3c018001, 0xac3d0100, 0x0320f809, 0]
    tail = [0x3c028001, 0x8c420104 if case == 'wrong_slot' else 0x8c420100,
            0, 0x0040e821, *loads, 0x03e00008, 0x27bd0040]
    if case == 'missing_restore':tail[4] ^= 4
    if case == 'terminal_jump':head[-2] = 0x08000400
    if case == 'terminal_break':head[-1] = 0x0000000d
    if case == 'tail_jump':tail[5] = 0x08000400
    if case == 'out_of_frame':
        head[1] = (head[1] & ~0xffff) | 0x40
        tail[4] = (tail[4] & ~0xffff) | 0x40
    gap = [1 if case == 'gap_data' else 0]
    cuts = (0, len(head)*4, (len(head)+1)*4, (len(head)+1+len(tail))*4)
    image, functions, segments = fixture(head+gap+tail, cuts=cuts)
    first, _, last = functions
    entered = {last.vram}
    if case == 'entered_gap':entered.add(first.vram+first.size)
    if case == 'entered_tail':entered.add(last.vram+4)
    assert saved_stack_shared_tail(first, last, image, 'big', segments, entered, []) == (case == 'valid')


@pytest.mark.parametrize('case', ['valid', 'pointer', 'branch', 'extra_copy', 'changed', 'gap_data', 'uncalled', 'unclosed'])
def test_distant_identical_fragment_requires_closed_called_donor(monkeypatch, case):
    from decompnet.rom import automatic_boundaries, split

    image = bytearray(0x3000)
    prefix = bytes.fromhex('03e00008 00000000')
    fragment = b''.join((0x24020001+i).to_bytes(4, 'big') for i in range(8))
    frame = bytes.fromhex('27bdffe0 afbf001c 8fbf001c 03e00008 27bd0020')
    donor_prefix = bytes.fromhex('27bdffe0 afbf001c')
    donor_suffix = bytes.fromhex('8fbf001c 03e00008 27bd0020')
    image[:8] = prefix
    image[16:48] = fragment
    image[48:68] = frame
    donor_at = 0x1000
    donor = donor_prefix + fragment + donor_suffix
    image[donor_at:donor_at+len(donor)] = donor
    image[0x800:0x804] = (0x0c000000 | (((BASE+48)>>2)&0x3ffffff)).to_bytes(4, 'big')
    image[0x804:0x808] = (0x0c000000 | (((BASE+0x1000)>>2)&0x3ffffff)).to_bytes(4, 'big')
    if case == 'pointer':image[0x810:0x814] = (BASE+16).to_bytes(4, 'big')
    if case == 'extra_copy':image[0x2000:0x2020] = fragment
    if case == 'changed':image[donor_at+8] ^= 1
    if case == 'gap_data':image[8] = 1
    first = split.function_from_bytes('first', bytes(image[:8]), 0, BASE, 'a')
    part = split.function_from_bytes('part', bytes(image[16:48]), 16, BASE+16, 'a')
    following = split.function_from_bytes('following', bytes(image[48:68]), 48, BASE+48, 'a')
    body = split.function_from_bytes('donor', bytes(image[donor_at:donor_at+len(donor)]), donor_at, BASE+donor_at, 'b')
    segments = [Segment('a', 0, 68, BASE), Segment('b', donor_at, donor_at+len(donor), BASE+donor_at)]
    owner = lambda fn: (0 if fn.segment == 'a' else 1, '')
    calls = {following.vram, body.vram} if case != 'uncalled' else {following.vram}
    refs = {following.vram: {(0x800, 'caller')}, body.vram: {(0x804, 'caller')}}
    if case == 'branch':refs[part.vram] = {(0x700, 'other')}
    monkeypatch.setattr(automatic_boundaries, 'called_extent',
                        lambda image, start, *a, **k: 0 if case == 'unclosed' else following.size if start == 48 else body.size)
    result = automatic_boundaries.distant_stale_fragments([first, part, following, body], bytes(image), 'big',
                                                         consoles.get('n64'), segments, owner, set(), refs, calls, [])
    assert result == ({(part.rom, part.vram)} if case == 'valid' else set())


@pytest.mark.parametrize('case', ['table', 'entry', 'single_filename', 'mapped_tail'])
def test_terminal_filename_table_can_start_inside_false_function(case):
    previous = [0x24020001]*3 + [0x03e00008, 0]
    prefix = b'data/court/court.bin\0\0\0\0rb\0\0\0\0\0\0data/target/target.tx\0'
    if case == 'single_filename':
        prefix = b'data/court/court.bin\0\0\0\0rb\0' + bytes(64)
    filler = [0x00031843, int.from_bytes(prefix[:4], 'big'), int.from_bytes(prefix[4:8], 'big')]
    split = len(previous)*4
    image, functions, segments = fixture(previous+filler, cuts=(0, split, split+12))
    image += prefix[8:] + bytes(64)
    if case == 'mapped_tail':
        segments.append(Segment('other', split+12, split+28, BASE+0x1000))
    symbols = [f'entry = 0x{BASE+split:08X}; // type:func'] if case == 'entry' else ()
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == split for fn in result) == (case != 'table')
    assert any(item.rom == split and item.boundary_proven for item in data) == (case == 'table')


@pytest.mark.parametrize('case', ['valid', 'entry_reference', 'pointer', 'explicit', 'unreferenced_body',
                                  'unclosed_body', 'overlapping_mapping', 'named', 'data_overlap'])
def test_unentered_call_before_independently_entered_prologue(case):
    from decompnet.rom.automatic_boundaries import _unentered_call_before_prologue

    # The JAL is beyond a return, while its delay word starts an independently
    # referenced body. Its bytes remain data and the body begins at that word.
    words = [0x03e00008, 0x27bd0018, 0x0c000500, *BODY]
    image, functions, segments = fixture(words, cuts=(0, 8, len(words)*4))
    entry = BASE+8
    references = {entry+4: {(0x1000, 'other')}}
    explicit, pointers, data = set(), set(), []
    if case == 'entry_reference': references[entry] = {(0x1000, 'other')}
    if case == 'pointer': pointers.add(entry)
    if case == 'explicit': explicit.add(entry)
    if case == 'unreferenced_body': references.clear()
    if case == 'unclosed_body':
        functions[-1].lines[-2] = replace(functions[-1].lines[-2], word=0)
        image = image[:-8]+bytes(4)+image[-4:]
    if case == 'overlapping_mapping': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'named': functions[-1].name = 'real_name'
    if case == 'data_overlap': data.append(DataSymbol('existing', entry, 8, 4, 'data'))
    result, removed = _unentered_call_before_prologue(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''), explicit, pointers, references)
    if case == 'valid':
        assert removed == {8}
        assert result[-1].vram == entry+4 and result[-1].lines == functions[-1].lines[1:]
        assert len(data) == 1 and data[0].boundary_proven and data[0].rom == 8
    else:
        assert not removed
        assert result == functions


@pytest.mark.parametrize('target_delta', [0, 4])
def test_unentered_call_detects_raw_address_materialization(target_delta):
    from decompnet.rom.automatic_boundaries import _unentered_call_before_prologue

    prefix = BASE+16
    words = [0x3c048000, 0x24841010+target_delta, 0x03e00008, 0x27bd0018,
             0x0c000500, *BODY]
    image, functions, segments = fixture(words, cuts=(0, 16, len(words)*4))
    result, removed = _unentered_call_before_prologue(
        functions, [], image, consoles.get('n64'), segments, lambda _: (0, ''), set(), set(), {})
    assert bool(removed) == (target_delta == 4)
    assert result[-1].vram == prefix+(4 if target_delta == 4 else 0)


@pytest.mark.parametrize('case', ['valid', 'prefix_ref', 'prefix_pointer', 'no_body_ref', 'unbounded',
                                  'returned', 'overlap', 'explicit', 'other_name'])
def test_unentered_transfers_before_referenced_nonreturning_body(case):
    from decompnet.rom.automatic_boundaries import _unentered_thread_prefixes

    # An independently referenced thread starts after a dead branch and call.
    start = BASE+8
    entry = start+12
    loop = 0x08000000 | (((entry+4) >> 2) & 0x3ffffff)
    words = [0x03e00008, 0x24420001, 0x14430003, 0, 0x0c000500,
             0x27bdffe8, loop, 0]
    if case == 'unbounded': words[-2] = 0x08000000 | (((entry+0x100) >> 2) & 0x3ffffff)
    if case == 'returned': words[-2] = 0x03e00008
    image, functions, segments = fixture(words, cuts=(0, 8, len(words)*4))
    refs, pointers, explicit, data = {entry: {(0x1000, 'other')}}, set(), set(), []
    if case == 'prefix_ref': refs[start+4] = {(0x1000, 'other')}
    if case == 'prefix_pointer': pointers.add(start+8)
    if case == 'no_body_ref': refs.clear()
    if case == 'overlap': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'explicit': explicit.add(start+4)
    if case == 'other_name': functions[-1].name = 'named_thread'
    result, removed = _unentered_thread_prefixes(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''), explicit, pointers, refs)
    if case == 'valid':
        assert removed == {8} and result[-1].vram == entry
        assert data[0].rom == 8 and data[0].size == 12 and data[0].boundary_proven
    else:
        assert not removed and result == functions


@pytest.mark.parametrize('protect', [False, True])
def test_unentered_transfers_split_from_splat_combined_body(protect):
    from decompnet.rom.automatic_boundaries import _unentered_thread_prefixes

    entry = BASE+20
    loop = 0x08000000 | (((entry+4) >> 2) & 0x3ffffff)
    words = [0x03e00008, 0x24420001, 0x14430003, 0, 0x0c000500,
             0x27bdffe8, loop, 0]
    image, functions, segments = fixture(words, cuts=(0, len(words)*4))
    data = []
    refs = {entry: {(0x1000, 'other')}}
    if protect:
        refs[BASE+12] = {(0x1000, 'other')}
    result, removed = _unentered_thread_prefixes(functions, data, image, consoles.get('n64'), segments,
        lambda _: (0, ''), set(), set(), refs)
    if protect:
        assert not removed and result == functions and not data
    else:
        assert removed == {8}
        assert [(f.vram, f.size) for f in result] == [(BASE, 8), (entry, 12)]
        assert data[0].rom == 8 and data[0].size == 12


@pytest.mark.parametrize('case', ['valid', 'entered', 'pointer', 'explicit', 'no_caller', 'no_invalid_delay',
                                  'unclosed_before', 'unclosed_after', 'overlap', 'data_overlap'])
def test_unentered_invalid_delay_between_closed_functions(case):
    from decompnet.rom.automatic_boundaries import _unentered_invalid_delay_fragments

    # Include an external JAL after the following function to prove its entry.
    words = [0x27bdffe8, 0x03e00008, 0x27bd0018,
             0x8603009e, 0x8642009e, 0x54620003, 0x03e00008, 0,
             0x24020001, 0x03e00008, 0,
             0x0c000408, 0]
    if case == 'no_invalid_delay': words[6] = 0
    if case == 'unclosed_before': words[1] = 0
    if case == 'unclosed_after': words[9] = 0
    image, functions, segments = fixture(words, cuts=(0, 12, 32, 44, 52))
    prefix, following = BASE+12, BASE+32
    refs, pointers, explicit, data = {following: {(44, 'code')}}, set(), set(), []
    if case == 'entered': refs[prefix+4] = {(44, 'code')}
    if case == 'pointer': pointers.add(prefix+8)
    if case == 'explicit': explicit.add(prefix)
    if case == 'no_caller': refs.clear()
    if case == 'overlap': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'data_overlap': data.append(DataSymbol('existing', prefix, 12, 4, 'data'))
    result, removed = _unentered_invalid_delay_fragments(functions, data, image, consoles.get('n64'), segments,
        lambda _: (0, ''), explicit, pointers, refs, {following})
    if case == 'valid':
        assert removed == {12} and [fn.vram for fn in result] == [BASE, following, BASE+44]
        assert data[0].rom == 12 and data[0].size == 20 and data[0].boundary_proven
    else:
        assert not removed and result == functions


@pytest.mark.parametrize('protect', [False, True])
def test_long_invalid_delay_fragment_does_not_supply_a_false_call(protect):
    from decompnet.rom.automatic_boundaries import _unentered_invalid_delay_fragments

    fragment = [0x8603009e, 0x8642009e, 0x54621000, 0x03e00008, 0x0c000500, 0,
                0x00e02ce6, 0x0c000600, 0x8603009e, 0x8642009e, 0x8603009e, 0x8642009e]
    following = BASE + 12 + len(fragment) * 4
    caller = following + 12
    words = ([0x27bdffe8, 0x03e00008, 0x27bd0018] + fragment
             + [0x24020001, 0x03e00008, 0, 0x0c000000 | ((following >> 2) & 0x3ffffff), 0])
    image, functions, segments = fixture(words, cuts=(0, 12, following-BASE, caller-BASE, len(words)*4))
    references = {following: {(caller-BASE, 'code')}}
    if protect:
        references[BASE+12+28] = {(caller-BASE, 'code')}
    data = []
    result, removed = _unentered_invalid_delay_fragments(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''),
        set(), set(), references, {following})
    if protect:
        assert result == functions and not removed and not data
    else:
        assert removed == {12}
        assert data[0].rom == 12 and data[0].size == 48 and data[0].boundary_proven


@pytest.mark.parametrize('case', ['table', 'entered_fragment', 'entered_gap', 'nonzero_gap'])
def test_invalid_delay_fragment_after_short_zero_gap(case):
    from decompnet.rom.automatic_boundaries import _unentered_invalid_delay_fragments

    following = BASE + 52
    call = 0x0c000000 | ((following >> 2) & 0x3ffffff)
    words = ([0x27bdffe8, 0x03e00008, 0x27bd0018, 0, 0]
             + [0x00000300, 0x05000500] + [0x07000700] * 6
             + [0x24020001, 0x03e00008, 0, call, 0])
    if case == 'nonzero_gap':
        words[3] = 1
    image, functions, segments = fixture(words, cuts=(0, 12, 20, 52, 64, 72))
    functions.pop(1)  # splat leaves the short zero run outside its functions
    references = {following: {(64, 'code')}}
    pointers = {BASE + 24} if case == 'entered_fragment' else {BASE + 12} if case == 'entered_gap' else set()
    data = []
    result, removed = _unentered_invalid_delay_fragments(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''),
        set(), pointers, references, {following})
    if case == 'table':
        assert removed == {20} and data[0].rom == 20 and data[0].size == 32
        assert [fn.rom for fn in result] == [0, 52, 64]
    else:
        assert not removed and result == functions and not data


@pytest.mark.parametrize('case', ['table', 'entered_table', 'entered_gap', 'uncalled', 'changed_word', 'unclosed'])
def test_invalid_fragment_borrowing_a_called_entry_word(case):
    from decompnet.rom.automatic_boundaries import _unentered_invalid_delay_fragments

    following = BASE + 52
    call = 0x0c000000 | ((following >> 2) & 0x3ffffff)
    words = ([0x27bdffe8, 0x27bd0018, 0x03e00008, 0, 0]
             + [0x00000300, 0x05000500] + [0x07000700] * 6
             + [0x24020001, 0x03e00008, 0, call, 0])
    if case == 'unclosed':
        words[14] = 0x03200008  # successor ends in an unresolved indirect jump
    image, functions, segments = fixture(words, cuts=(0, 16, 20, 52, 56, 64, 72))
    functions.pop(1)
    candidate, head = functions[1:3]
    borrowed = head.lines[0]
    if case == 'changed_word':
        borrowed = replace(borrowed, word=borrowed.word ^ 1)
    functions[1] = replace(candidate, lines=candidate.lines+[borrowed])
    references = {following: {(64, 'code')}}
    pointers = {BASE + 24} if case == 'entered_table' else {BASE + 16} if case == 'entered_gap' else set()
    data = []
    result, removed = _unentered_invalid_delay_fragments(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''),
        set(), pointers, references, set() if case == 'uncalled' else {following})
    if case == 'table':
        assert removed == {20} and data[0].rom == 20 and data[0].size == 32
        assert [fn.rom for fn in result] == [0, 52, 56, 64]
        assert result[1].lines[0].word == words[13]
    else:
        assert not removed and result == functions and not data


@pytest.mark.parametrize('case', ['valid', 'source_ref', 'source_pointer', 'tail_ref', 'tail_pointer',
                                  'uncalled_next', 'unclosed_next', 'unclosed_frame', 'loop_exit',
                                  'overlap', 'named_tail', 'data_overlap', 'tail_data_overlap', 'shared_delay',
                                  'head_alias', 'head_label'])
def test_unentered_call_to_closed_loop_preserves_following_frame(case):
    from decompnet.rom.automatic_boundaries import _unentered_call_to_closed_loop

    following = BASE+20
    head = following+len(BODY)*4
    tail = head+24
    call_tail = 0x0c000000 | ((tail >> 2) & 0x3ffffff)
    loop_jump = 0x08000000 | (((head+20) >> 2) & 0x3ffffff)
    words = [0x27bdffe8, 0x03e00008, 0x27bd0018, call_tail, 0xac620000,
             *BODY, 0x03e00008, 0x27bd0018, 0x3c02800e, 0x8c42869c, 0x27bdffe0, 0x0c000500,
             0, loop_jump, 0, *BODY]
    if case == 'unclosed_next': words[5+len(BODY)-2] = 0
    if case == 'unclosed_frame': words[-2] = 0
    if case == 'loop_exit': words[(tail-BASE)//4+1] = 0x08000500
    image, functions, segments = fixture(words, cuts=(0, 20, 52, 76, len(words)*4))
    refs, pointers, explicit, data = {following: {(0x1000, 'other')}, tail: {(12, 'code')}}, set(), set(), []
    if case == 'source_ref': refs[BASE+16] = {(0x1000, 'other')}
    if case == 'source_pointer': pointers.add(BASE+12)
    if case == 'tail_ref': refs[tail].add((0x1000, 'other'))
    if case == 'tail_pointer': pointers.add(tail+4)
    if case == 'uncalled_next': refs.pop(following)
    if case == 'overlap': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'named_tail': functions[-1].name = 'real_entry'
    if case == 'data_overlap': data.append(DataSymbol('existing', BASE+12, 12, 4, 'data'))
    if case == 'tail_data_overlap': data.append(DataSymbol('tail_data', tail, tail-BASE, 4, 'data'))
    if case == 'shared_delay': functions[-2].lines.append(functions[-1].lines[0])
    if case == 'head_alias': functions[-2].entry_aliases[tail] = 'independent_entry'
    if case == 'head_label': functions[-2].labels.add(tail)
    result, removed = _unentered_call_to_closed_loop(functions, data, image, consoles.get('n64'), segments,
        lambda _: (0, ''), explicit, pointers, refs, {following})
    if case in ('valid', 'shared_delay'):
        assert removed == {12}
        assert [(f.vram, f.size) for f in result] == [(BASE, 12), (following, 32), (head, 8),
            (head+8, 28), (tail+12, 32)]
        assert data[0].rom == 12 and data[0].size == 8 and data[0].boundary_proven
    else:
        assert not removed and result == functions


@pytest.mark.parametrize('case', ['valid', 'shared_delay', 'prefix_ref', 'prefix_pointer', 'tail_ref',
                                  'tail_pointer', 'unknown_word', 'decoded_pointer', 'overlap', 'unclosed_frame',
                                  'one_caller', 'tail_alias', 'head_label', 'prefix_data', 'encoded_nonpointer', 'cancelled'])
def test_unentered_call_before_frame_preserves_possible_entries(case, monkeypatch):
    from decompnet.rom.automatic_boundaries import _unentered_call_before_frame

    # A caller lies after both functions; its two calls prove the framed head.
    head = BASE+52
    tail = head+12
    call_tail = 0x0c000000 | ((tail >> 2) & 0x3ffffff)
    call_head = 0x0c000000 | ((head >> 2) & 0x3ffffff)
    words = [0x27bdffe8, 0x03e00008, 0x27bd0018, 0x8e0409f4, call_tail, *BODY,
             0x27bdffe8, 0xafbf0014, 0x0c000500,
             0, 0x8fbf0014, 0, 0x03e00008, 0x27bd0018,
             call_head, 0, call_head, 0, 0x03e00008, 0]
    if case == 'unclosed_frame': words[5+len(BODY)-2] = 0
    if case == 'one_caller': words[-4] = 0
    image, functions, segments = fixture(words, cuts=(0, 52, 64, 84, len(words)*4))
    refs, explicit, pointers, data = {tail: {(16, 'code')}}, set(), set(), []
    if case == 'prefix_ref': refs[BASE+12] = {(1000, 'other')}
    if case == 'prefix_pointer': pointers.add(BASE+16)
    if case == 'tail_ref': refs[tail+4] = {(1000, 'other')}
    if case == 'tail_pointer': pointers.add(tail+4)
    if case == 'overlap': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'tail_alias': functions[2].entry_aliases[tail+4] = 'independent_entry'
    if case == 'head_label': functions[1].labels.add(tail)
    if case == 'prefix_data': data.append(DataSymbol('existing', BASE+12, 12, 4, 'data'))
    if case == 'shared_delay': functions[1].lines.append(functions[2].lines[0])
    if case in ('unknown_word', 'decoded_pointer', 'encoded_nonpointer'):
        offset = len(image)
        image += (tail+4).to_bytes(4, 'big')
        if case in ('decoded_pointer', 'encoded_nonpointer'):
            decoded = (tail+4).to_bytes(4, 'big') if case == 'decoded_pointer' else bytes(4)
            monkeypatch.setattr(type(consoles.get('n64')), 'import_encoded_payload',
                                lambda self, image, at, **kwargs: (offset, offset+4, decoded))
    if case == 'cancelled':
        def cancel():
            raise InterruptedError()
        with pytest.raises(InterruptedError):
            _unentered_call_before_frame(functions, data, image, consoles.get('n64'), segments,
                lambda _: (0, ''), explicit, pointers, refs, check=cancel)
        return
    result, removed = _unentered_call_before_frame(functions, data, image, consoles.get('n64'), segments,
        lambda _: (0, ''), explicit, pointers, refs)
    if case in ('valid', 'shared_delay', 'encoded_nonpointer'):
        assert removed == {12}
        assert [(f.vram, f.size) for f in result] == [(BASE, 12), (BASE+20, 32), (head, 32), (BASE+84, 24)]
        assert data[0].rom == 12 and data[0].size == 8 and data[0].boundary_proven
    else:
        assert not removed and result == functions


@pytest.mark.parametrize('case', ['valid', 'external_ref', 'external_branch', 'pointer', 'explicit', 'alias',
                                  'overlap', 'data_overlap', 'scalar', 'no_overlay', 'raw_pointer', 'parsed_source'])
def test_coprocessor_overlay_fragment_keeps_possible_cpu_entries(case, monkeypatch):
    from decompnet.rom.automatic_boundaries import _coprocessor_overlay_fragments

    image, functions, segments = fixture([0, 0, 0, 0, 0xe9f91879, 0xe9fa0a67, 0, 0], cuts=(0, 16, 24, 32))
    target = BASE+16
    refs, explicit, pointers, data = {target: {(4, 'rsp')}}, set(), set(), []
    overlay = [(0, 32, 16, 32)] if case != 'no_overlay' else []
    monkeypatch.setattr(type(consoles.get('n64')), 'import_coprocessor_overlays', lambda self, image: overlay)
    if case == 'external_ref': refs[target].add((28, 'cpu'))
    if case == 'external_branch':
        words = list(struct.unpack('>8I', image));words[7] = 0x08000000 | ((target >> 2) & 0x3ffffff)
        image, functions, segments = fixture(words, cuts=(0, 16, 24, 32))
    if case == 'pointer': pointers.add(target+4)
    if case == 'explicit': explicit.add(target)
    if case == 'alias': functions[1].entry_aliases[target] = 'independent_entry'
    if case == 'overlap': segments.append(Segment('overlay', 0, len(image), BASE))
    if case == 'data_overlap': data.append(DataSymbol('existing', target, 16, 4, 'data'))
    if case == 'scalar':
        words = list(struct.unpack('>8I', image));words[5] = 0x24020001
        image, functions, segments = fixture(words, cuts=(0, 16, 24, 32))
    if case == 'raw_pointer': image += target.to_bytes(4, 'big')
    if case != 'parsed_source':
        functions = functions[1:]  # The verified RSP source is not parsed CPU code.
    result, removed = _coprocessor_overlay_fragments(functions, data, image, consoles.get('n64'), segments,
        lambda _: (0, ''), explicit, pointers, refs)
    if case == 'valid':
        assert removed == {16} and len(result) == 1
        assert data[0].rom == 16 and data[0].size == 8 and data[0].boundary_proven
    else:
        assert not removed and result == functions

@pytest.mark.parametrize('protection', ['none', 'named', 'pointer'])
def test_paired_metadata_fragment_is_data_unless_its_entry_is_protected(protection):
    name = b'.123fake'
    record = (b'\x96\x66\x00\x00\x00\x20' + bytes(5) + bytes([len(name)]) + name
              + b'\x04.eos' + bytes(4) + b'\x96\x0d\x00\x09\x00\x04' + bytes(5)
              + bytes([len(name)]) + name + b'\x03end')
    image, functions, segments = fixture([0x24020001, 0x03e00008, 0, 0x96660000], cuts=(0,12,16))
    image = image[:12] + record
    if protection == 'pointer':
        image += (BASE+12).to_bytes(4, 'big')
    data = []
    symbols = [f'entry = 0x{BASE+12:08X}; // type:func'] if protection == 'named' else []
    result = repair(functions, data, image, consoles.get('n64'), segments, symbols=symbols)
    assert any(fn.rom == 12 for fn in result) == (protection != 'none')
    assert any(item.rom == 12 and item.boundary_proven for item in data) == (protection == 'none')


def _boot_string_fixture():
    text = b'Example Studio, Incorporated' + b' '*4
    assert len(text) == 32
    call = 0x0c000000 | (((BASE+64) >> 2) & 0x3ffffff)
    words = [0x3c1d803f, 0x37bdfff0, call, 0, 0x0001008d, 0]
    words += [int.from_bytes(text[i:i+4], 'big') for i in range(0, len(text), 4)]
    words += [0, 0] + BODY
    image, functions, segments = fixture(words, cuts=(0, 20, 48, 56, 64, len(words)*4))
    data = [DataSymbol('boot_text', BASE+20, 20, 28, 'data')]
    return image, [functions[0], functions[2], functions[4]], segments, data


def test_boot_data_string_suffix_is_recovered_without_changing_bytes():
    image, functions, segments, data = _boot_string_fixture()
    original = image[:]
    result = repair(functions, data, image, consoles.get('n64'), segments)
    assert all(fn.rom != 48 for fn in result)
    assert any(row.rom == 48 and row.size == 8 and row.boundary_proven for row in data)
    assert image == original


@pytest.mark.parametrize('case', ['explicit', 'incoming', 'different_call', 'missing_data', 'broken_text',
                                  'nonzero_gap', 'overlapping_bank', 'alias'])
def test_boot_string_suffix_preserves_independent_or_ambiguous_entries(case):
    from decompnet.rom.automatic_boundaries import boot_string_suffix

    image, functions, segments, data = _boot_string_fixture()
    fn, following = functions[1:]
    entered = set()
    if case == 'explicit':
        entered.add(fn.vram)
    elif case == 'incoming':
        entered.add(fn.vram+4)
    elif case == 'different_call':
        image = image[:8]+(0x0c000000 | (((BASE+80) >> 2) & 0x3ffffff)).to_bytes(4, 'big')+image[12:]
    elif case == 'missing_data':
        data = []
    elif case == 'broken_text':
        image = image[:32]+b'\x00'+image[33:]
    elif case == 'nonzero_gap':
        image = image[:56]+b'\x01'+image[57:]
    elif case == 'overlapping_bank':
        segments.append(Segment('other', 0x100, 0x140, BASE+48))
    elif case == 'alias':
        fn.entry_aliases[fn.vram+4] = 'another_entry'
    assert not boot_string_suffix(fn, following, image, 'big', segments, data, entered)


@pytest.mark.parametrize('big', [True, False])
def test_called_scheduled_prefix_joins_unentered_frame_but_preserves_an_entry(big):
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 56, 84),
                                         order='big' if big else 'little')
    console = consoles.get('n64' if big else 'ps')
    result = repair(functions, [], image, console, segments, log=lambda *_: None)
    by_start = {fn.vram: fn for fn in result}
    assert by_start[BASE+32].size == (len(lead)+len(body))*4
    assert BASE+56 not in by_start
    result = repair(functions, [], image, console, segments,
                    symbols=[f'entry = 0x{BASE+56:08X}; // type:func'], log=lambda *_: None)
    assert {BASE+32, BASE+56} <= {fn.vram for fn in result}


@pytest.mark.parametrize('independent', [False, True])
def test_long_scheduled_prefix_requires_unentered_frame(independent):
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x24840001] * 14
    body = [0x27bdffe8, 0xafbf0010, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    if independent:
        caller[3] = 0x0c000000 | ((BASE+88) >> 2 & 0x3ffffff)
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 88, 108))
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    by_start = {fn.vram: fn for fn in result}
    if independent:
        assert BASE+88 in by_start
    else:
        assert by_start[BASE+32].size == (len(lead)+len(body))*4
        assert BASE+88 not in by_start


@pytest.mark.parametrize('independent', [False, True])
def test_called_single_word_prefix_before_a_delayed_frame(independent):
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    if independent:
        caller[3] = 0x0c000000 | ((BASE+36) >> 2 & 0x3ffffff)
    lead = [0x3c038004]
    body = [0x8c625fa8, 0x27bdffd8, 0xafbf0024, 0x8fbf0024, 0x03e00008, 0x27bd0028]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 36, 60))
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    by_start = {fn.vram: fn for fn in result}
    if independent:
        assert BASE+36 in by_start
    else:
        assert by_start[BASE+32].size == (len(lead)+len(body))*4
        assert BASE+36 not in by_start


@pytest.mark.parametrize('case', ['padding', 'named_padding', 'entered_tail'])
def test_called_delayed_frame_ignores_only_unentered_return_padding(case):
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018]
    filler = [0x18800004]  # A branch-shaped alignment word after the completed return.
    lead = [0x3c038004]
    body = [0x8c625fa8, 0x27bdffd8, 0xafbf0024, 0x8fbf0024, 0x03e00008, 0x27bd0028]
    if case == 'entered_tail':
        caller[1] = 0x0c000000 | ((BASE+36) >> 2 & 0x3ffffff)
    image, functions, segments = fixture(caller+filler+lead+body, cuts=(0, 32, 36, 60))
    symbols = [f'entry = 0x{BASE+28:08X}; // type:func'] if case == 'named_padding' else []
    result = repair(functions, [], image, consoles.get('n64'), segments, symbols=symbols, log=lambda *_: None)
    by_start = {fn.vram: fn for fn in result}
    if case == 'padding':
        assert by_start[BASE+32].size == 28
        assert BASE+36 not in by_start
    else:
        assert BASE+36 in by_start


def test_called_scheduled_prefix_in_one_overlapping_bank_remains_scoped():
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 56, 84))
    length = len(image)
    image += bytes(length)
    segments.append(Segment('other_bank', length, 2*length, BASE))
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    by_start = {fn.vram: fn for fn in result}
    assert by_start[BASE+32].size == (len(lead)+len(body))*4
    assert BASE+56 not in by_start


def test_scheduled_prefix_needs_an_external_same_bank_call():
    caller = [0x27bdffe8, 0xafbf0014, 0, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
            0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 56, 84))
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    assert {BASE+32, BASE+56} <= {fn.vram for fn in result}


def test_other_bank_call_does_not_justify_scheduled_prefix_join():
    caller = [0x27bdffe8, 0xafbf0014, 0, 0, 0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 56, 84))
    other_caller = list(caller)
    other_caller[2] = 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff)
    other_image, other_functions, _ = fixture(other_caller, cuts=(0, 32))
    offset = len(image)
    other = other_functions[0]
    other = replace(other, rom=offset, segment='other_bank',
                    lines=[replace(line, rom=line.rom+offset) for line in other.lines])
    image += other_image
    segments.append(Segment('other_bank', offset, len(image), BASE))
    result = repair(functions+[other], [], image, consoles.get('n64'), segments, log=lambda *_: None)
    own = {fn.vram for fn in result if fn.rom < offset}
    assert {BASE+32, BASE+56} <= own


def test_called_scheduled_prefix_keeps_a_separately_called_frame():
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+40) >> 2 & 0x3ffffff), 0,
              0x0c000000 | ((BASE+64) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 40, 64, 92))
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    assert {BASE+40, BASE+64} <= {fn.vram for fn in result}


def test_other_occupants_branch_does_not_create_an_entry_in_this_bank():
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, segments = fixture(caller+lead+body, cuts=(0, 32, 56, 84))
    other_caller = list(caller)
    other_caller[2] = 0x1000000b  # This bank branches to its own BASE+56.
    other_image, other_functions, _ = fixture(other_caller, cuts=(0, 32))
    offset = len(image)
    other = replace(other_functions[0], rom=offset, segment='other_bank',
                    lines=[replace(line, rom=line.rom+offset) for line in other_functions[0].lines])
    image += other_image+bytes(52)
    segments[0].exclusive_ram_id = 'overlays'
    segments.append(Segment('other_bank', offset, len(image), BASE, 'overlays'))
    result = repair(functions+[other], [], image, consoles.get('n64'), segments, log=lambda *_: None)
    own = [fn for fn in result if fn.rom < offset]
    assert next(fn for fn in own if fn.vram == BASE+32).size == (len(lead)+len(body))*4
    assert BASE+56 not in {fn.vram for fn in own}


def test_scheduled_prefix_accepts_caller_in_another_piece_of_the_same_bank():
    caller = [0x27bdffe8, 0xafbf0014, 0x0c000000 | ((BASE+32) >> 2 & 0x3ffffff), 0,
              0x8fbf0014, 0x03e00008, 0x27bd0018, 0]
    lead = [0x3c048001, 0x84842000, 0x3c022aaa, 0x3442aaab, 0x24840003, 0x00820018]
    body = [0x27bdffe8, 0xafbf0010, 0x00041043, 0x00002810, 0x8fbf0010, 0x03e00008, 0x27bd0018]
    image, functions, _ = fixture(caller+lead+body, cuts=(0, 32, 56, 84))
    segments = [Segment('caller', 0, 32, BASE, 'overlays'),
                Segment('body', 32, 84, BASE+32, 'overlays')]
    result = repair(functions, [], image, consoles.get('n64'), segments, log=lambda *_: None)
    assert next(fn for fn in result if fn.vram == BASE+32).size == (len(lead)+len(body))*4
    assert BASE+56 not in {fn.vram for fn in result}


@pytest.mark.parametrize('case', ['unentered_1word', 'unentered_4words', 'unentered_leaf', 'entered_prefix', 'uncalled_frame'])
def test_unentered_prefix_before_called_framed_function_is_trimmed(case):
    leaf = [0x8c820000, 0x24420001, 0xac820000, 0x03e00008, 0]
    body = leaf if case == 'unentered_leaf' else BODY
    prefix = [0x3c05801c] if case == 'unentered_1word' else [0xc88d1c00, 0xc9ec1800, 0xc8eb1800, 0xc96c1c00]
    pre_ret = [0x24020001, 0x24030002, 0x03e00008, 0] if case == 'unentered_leaf' else []
    base_off = len(pre_ret) * 4
    entry_off = base_off + len(prefix) * 4
    call_target = BASE + base_off if case == 'entered_prefix' else BASE + entry_off
    call_word = 0 if case == 'uncalled_frame' else (0x0c000000 | ((call_target >> 2) & 0x3ffffff))
    caller = [call_word, 0, 0x03e00008, 0]
    words = pre_ret + prefix + body + caller
    body_end = (len(pre_ret) + len(prefix) + len(body)) * 4
    cuts = (0, base_off, body_end, len(words) * 4) if pre_ret else (0, body_end, len(words) * 4)
    image, functions, segments = fixture(words, cuts=cuts)
    data = []
    result = repair(functions, data, image, consoles.get('n64'), segments, log=lambda *_: None)
    idx = 1 if pre_ret else 0
    if case in ('unentered_1word', 'unentered_4words', 'unentered_leaf'):
        assert (result[idx].rom, result[idx].size) == (entry_off, len(body) * 4)
        assert [(d.rom, d.size) for d in data] == [(base_off, len(prefix) * 4)]
    else:
        assert (result[idx].rom, result[idx].size) == (base_off, body_end - base_off)
        assert not data


@pytest.mark.parametrize('case', ['valid', 'branch_called', 'tail_called', 'bad_frame', 'pointer', 'overlap'])
def test_unentered_branch_delay_word_does_not_split_a_called_frame(case):
    # The post-return branch borrows the first word of a separately called frame.
    entry = BASE + 12
    branch = 0x18e00002
    call_entry = 0x0c000000 | ((entry >> 2) & 0x3ffffff)
    extra_target = BASE + (8 if case == 'branch_called' else 16 if case == 'tail_called' else 12)
    call_extra = 0x0c000000 | ((extra_target >> 2) & 0x3ffffff)
    words = [0x03e00008, 0, branch, 0x27bdffe8, 0xafbf0014, 0x24020001,
             0x8fbf0014, 0x03e00008, 0x27bd0010 if case == 'bad_frame' else 0x27bd0018,
             call_entry, 0, call_extra, 0, 0x03e00008, 0]
    if case == 'pointer':
        words += [BASE + 8]
    image, functions, segments = fixture(words, cuts=(0, 8, 12, 16, 36, 60))
    # Splat emits the branch's delay word in both the ghost and the real entry.
    functions[1].lines.append(functions[2].lines[0])
    if case == 'overlap':
        segments.append(Segment('overlap', 0, len(image), BASE))
    from collections import defaultdict

    from decompnet.arch.mips_references import references as raw_references
    from decompnet.rom.automatic_boundaries import _unentered_branch_before_called_entry

    refs = defaultdict(set)
    for target, source, _ in raw_references(image, 0, len(image), BASE):
        refs[target].add((source, 'code'))
    data = []
    result, changed = _unentered_branch_before_called_entry(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''), set(),
        {BASE + 8} if case == 'pointer' else set(), refs, {entry, extra_target})
    called = next(fn for fn in result if fn.rom == 12)
    if case == 'valid':
        assert called.size == 24 and changed == {8}
        assert not any(fn.rom in (8, 16) for fn in result)
        assert any(item.rom == 8 and item.size == 4 and item.kind == 'data' for item in data)
    else:
        assert called.size == 4 and not changed


@pytest.mark.parametrize('case', ['valid', 'entry_called', 'pointer', 'bad_frame', 'previous_falls_through', 'overlap'])
def test_unentered_lui_after_return_stays_data_before_called_frame(case):
    from collections import defaultdict

    from decompnet.arch.mips_references import references as raw_references
    from decompnet.rom.automatic_boundaries import _unentered_lui_before_called_frame

    target = BASE + (8 if case == 'entry_called' else 12)
    call = 0x0c000000 | ((target >> 2) & 0x3ffffff)
    words = [0x24020001 if case == 'previous_falls_through' else 0x03e00008, 0,
             0x3c038013, 0x27bdffe8, 0xafbf0014, 0x24020001,
             0x8fbf0014, 0x03e00008, 0x27bd0010 if case == 'bad_frame' else 0x27bd0018,
             call, 0, 0x03e00008, 0]
    image, functions, segments = fixture(words, cuts=(0, 8, 12, 36, 52))
    if case == 'overlap':
        segments.append(Segment('overlap', 0, len(image), BASE))
    refs = defaultdict(set)
    for destination, source, _ in raw_references(image, 0, len(image), BASE):
        refs[destination].add((source, 'code'))
    data = []
    result, removed = _unentered_lui_before_called_frame(
        functions, data, image, consoles.get('n64'), segments, lambda _: (0, ''), set(),
        {BASE + 8} if case == 'pointer' else set(), refs, {BASE + 12, target})
    if case == 'valid':
        assert removed == {8} and not any(fn.rom == 8 for fn in result)
        assert any(item.rom == 8 and item.size == 4 and item.kind == 'data' for item in data)
        assert any(fn.rom == 12 and fn.size == 24 for fn in result)
    else:
        assert not removed


@pytest.mark.parametrize('case', ['padding', 'gap_call', 'gap_pointer', 'head_pointer', 'nonzero',
                                  'unclosed', 'data', 'overlay', 'not_called', 'unparsed_call', 'unparsed_address'])
def test_two_unentered_zero_words_at_the_start_of_a_code_mapping(case):
    target = BASE+16
    call = 0x0c000000 | ((target >> 2) & 0x03ffffff)
    leaf = [0xafa50004, 0xafa60008, 0xafa7000c, 0x240a0001, 0xa48a0030,
            0xa4850032, 0xa4860034, 0xa4870036, 0x87ab0012, 0x03e00008, 0xa48b0038]
    if case == 'unclosed':
        leaf[-2] = 0x24020001
    words = [call if case != 'not_called' else 0x24020001, 0, 0, 0, *leaf]
    if case == 'gap_call':
        words[1] = 0x0c000000 | (((BASE+12) >> 2) & 0x03ffffff)
    if case == 'nonzero':
        words[3] = 0x24020001
    if case == 'gap_pointer':
        words.extend([BASE+12])
    if case == 'head_pointer':
        words.extend([BASE+8])
    if case == 'unparsed_call':
        words.extend([0x0c000000 | (((BASE+12) >> 2) & 0x03ffffff), 0])
    if case == 'unparsed_address':
        words.extend([0x3c088000, 0x3508100c])
    image, parts, _ = fixture(words, cuts=(0, 8, 12, 16, 16+len(leaf)*4))
    functions = [replace(parts[0], segment='caller'), parts[1], parts[3]]
    segments = [Segment('caller', 0, 8, BASE), Segment('code', 8, 16+len(leaf)*4, BASE+8)]
    if case == 'overlay':
        segments.append(Segment('overlay', 8, 16+len(leaf)*4, BASE+8))
    if case in ('unparsed_call', 'unparsed_address'):
        start = 16+len(leaf)*4
        segments.append(Segment('unparsed', start, start+8, BASE+start))
    data = [DataSymbol('gap', BASE+12, 12, 4, 'data')] if case == 'data' else []
    result = repair(functions, data, image, consoles.get('n64'), segments, log=lambda _: None)
    assert (BASE+8 in {fn.vram for fn in result}) is (case != 'padding')
    assert BASE+16 in {fn.vram for fn in result}


@pytest.mark.parametrize('case', ['copied', 'pointer', 'interior_branch', 'same_delay', 'different_copy', 'uncalled_next'])
def test_import_keeps_copied_prefix_out_of_the_next_function(case):
    # The copied words end at a branch-likely. Completing its delay slot from
    # the ROM borrowed the first instruction of an independently called entry.
    from decompnet.rom.automatic_boundaries import overlapping_stale_prefixes

    prefix = [0x14400003, 0x28a20401, 0x08000428, 0x24a5f800, 0x50400001]
    donor = [0x27bdffe8, *prefix, 0x24050400, 0x03e00008, 0x27bd0018]
    ghost = prefix.copy()
    if case == 'different_copy':
        ghost[1] ^= 1
    if case == 'same_delay':
        donor[6] = BODY[0]
    call = lambda offset: 0x0c000000 | ((BASE + offset) >> 2 & 0x3ffffff)
    caller = [call(0), 0, call(88), 0, 0x03e00008, 0]
    image, functions, _ = fixture(donor + BODY + ghost + BODY + caller, cuts=(0, 36, 68, 88, 120, 144))
    fragment, after = functions[2:4]
    functions[2] = replace(fragment, lines=fragment.lines + after.lines[:1])
    segments = [Segment('first', 0, 68, BASE), Segment('second', 68, 144, BASE+68)]
    references = {BASE: {(120, 'second')}, after.vram: {(128, 'second')}}
    if case == 'interior_branch':
        references[fragment.vram+4] = {(124, 'second')}
    if case == 'pointer':
        image += (fragment.vram+4).to_bytes(4, 'big')
    calls = {BASE, after.vram} if case != 'uncalled_next' else {BASE}
    console = consoles.get('n64')
    result = overlapping_stale_prefixes(functions, image, 'big', console, segments,
                                        lambda fn: (int(fn.rom >= 68), ''), set(), references, calls, [])
    assert result == ({(fragment.rom, fragment.vram)} if case == 'copied' else set())
    if case == 'copied':
        data = []
        imported = repair(functions, data, image, console, segments)
        assert all(fn.rom != fragment.rom for fn in imported)
        assert any(fn.rom == after.rom and fn.lines == after.lines for fn in imported)
        assert [(item.rom, item.size) for item in data if item.boundary_proven] == [(fragment.rom, 20)]
