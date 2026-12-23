from types import SimpleNamespace

import pytest

from decompnet.app import compiler_context as context
from decompnet.rom.link import LinkResult


def setup(monkeypatch):
    rows={'helper':dict(name='helper',vram=0x80001000,size=16,status='open'),
          'entry':dict(name='entry',vram=0x80001010,size=32,status='open')}
    found={'helper':(4,0,16),'entry':(4,16,32)};calls=[]
    class Sym(dict):name='entry'
    sym=Sym(st_info={'bind':'STB_GLOBAL'},st_shndx=4)
    class Elf:
        elfclass=32
        def __getitem__(self,k):return 'ET_REL'
        def get_section_by_name(self,n):return SimpleNamespace(iter_symbols=lambda:iter([sym]))
    elf=Elf()
    monkeypatch.setattr(context,'ELFFile',lambda f:elf)
    monkeypatch.setattr(context,'_function_symbols',lambda e:found)
    monkeypatch.setattr(context,'metadata_functions',lambda e:found)
    monkeypatch.setattr(context,'metadata_placeholders',lambda e:{})
    def judge(obj,name,*args):
        calls.append(name);return LinkResult(object(),True,[],{},linked_code=b'compiled')
    console = SimpleNamespace(link_function=judge)
    net=SimpleNamespace(is_rom=lambda p:True,store=SimpleNamespace(one=lambda sql,pid,name:rows.get(name)),
                        _rom_target=lambda row:row,symbols=lambda pid:object(),reader=lambda p,f:object())
    net.console = lambda _: console
    net.project_store = lambda _: net.store
    return net,{'id':1,'arch':'mips'},rows,found,calls


def test_open_private_context_is_individually_verified_without_publishing_auxiliaries(monkeypatch):
    net,p,rows,found,calls=setup(monkeypatch)
    proof=context.private_unit(net,p,rows['entry'],b'obj')
    assert proof['state']=='requires_normalization' and proof['context_functions']==['helper']
    assert calls==['helper','entry'] and rows['helper']['status']=='open'
    calls.clear()
    assert context.private_unit(net,p,rows['helper'],b'obj')['context_functions']==['entry']
    assert calls==['helper','entry']


@pytest.mark.parametrize('bad',['unknown','moved','wrong_size','gap','different_section','too_large','too_many','no_metadata','other_arch','project_mode','inexact_auxiliary','missing_linked_code'])
def test_every_layout_identity_and_body_check_remains_required(monkeypatch,bad):
    net,p,rows,found,calls=setup(monkeypatch)
    if bad=='unknown':rows.pop('helper')
    if bad=='moved':rows['helper']['vram']+=4
    if bad=='wrong_size':rows['helper']['size']+=4
    if bad=='gap':found['entry']=(4,20,32)
    if bad=='different_section':found['helper']=(5,0,16)
    if bad=='too_large':found['entry']=(4,16,20000);rows['entry']['size']=20000
    if bad=='too_many':
        for i in range(context.MAX_FUNCTIONS-1):
            found[str(i)]=(4,48+i*8,8);rows[str(i)]=dict(name=str(i),vram=0x80001030+i*8,size=8,status='open')
    if bad=='no_metadata':monkeypatch.setattr(context,'metadata_functions',lambda e:{})
    if bad=='other_arch':p['arch']='ppc'
    if bad=='project_mode':net.is_rom=lambda p:False
    if bad=='inexact_auxiliary':monkeypatch.setattr(net.console(None), 'link_function',lambda obj,name,*a:LinkResult(object(),name!='helper',[],{},linked_code=b'code'))
    if bad=='missing_linked_code':monkeypatch.setattr(net.console(None), 'link_function',lambda *a:LinkResult(object(),True,[]))
    assert context.private_unit(net,p,rows['entry'],b'obj') is None


def test_real_context_entries_can_occupy_different_known_rom_ranges(monkeypatch):
    net,p,rows,found,calls=setup(monkeypatch)
    rows['helper']['vram']=0x80002000
    proof=context.private_unit(net,p,rows['entry'],b'obj')
    assert proof['context_functions']==['helper']
    assert calls==['helper','entry']


def test_a_whole_library_file_is_one_unit_and_every_body_is_still_judged(monkeypatch):
    """An SDK scheduler built at IDO -O3 has 14 functions, statics and their empty stubs among them."""
    net,p,rows,found,calls=setup(monkeypatch)
    for i in range(12):
        found[f'f{i}']=(4,48+i*8,8);rows[f'f{i}']=dict(name=f'f{i}',vram=0x80001030+i*8,size=8,status='open')
    proof=context.private_unit(net,p,rows['entry'],b'obj')
    assert len(proof['context_functions'])==13 and len(calls)==14
    judge=net.console(None).link_function
    monkeypatch.setattr(net.console(None),'link_function',
                        lambda obj,name,*a:LinkResult(object(),name!='f11',[],{},linked_code=b'code') if name=='f11' else judge(obj,name,*a))
    assert context.private_unit(net,p,rows['entry'],b'obj') is None


def test_only_proven_discarded_inline_stubs_can_fill_compiler_context_gaps(monkeypatch):
    net,p,rows,found,calls=setup(monkeypatch)
    found['entry']=(4,24,32)
    monkeypatch.setattr(context,'metadata_placeholders',lambda e:{'discarded':(4,16,8)})
    assert context.private_unit(net,p,rows['entry'],b'obj')
    monkeypatch.setattr(context,'metadata_placeholders',lambda e:{'wrong_extent':(4,16,4)})
    assert context.private_unit(net,p,rows['entry'],b'obj') is None


def public_setup(monkeypatch):
    net,p,rows,found,calls=setup(monkeypatch)
    symbols=[SimpleNamespace(name=name) for name in found]
    class Sym(dict):
        def __init__(self,name):
            super().__init__(st_info={'bind':'STB_GLOBAL'},st_shndx=4);self.name=name
    elf=context.ELFFile(None)
    elf.get_section_by_name=lambda n:SimpleNamespace(iter_symbols=lambda:iter([Sym(s.name) for s in symbols]))
    rows['helper']['status']='matched'
    rows['helper']['vram']=0x80002000
    return net,p,rows,found,calls


def test_matched_public_context_is_rejudged_at_its_nonadjacent_rom_slot(monkeypatch):
    net,p,rows,found,calls=public_setup(monkeypatch)
    proof=context.private_unit(net,p,rows['entry'],b'obj')
    assert proof['state']=='requires_normalization'
    assert proof['context_functions']==['helper']
    assert calls==['helper','entry']
    assert rows['helper']['status']=='matched' and rows['entry']['status']=='open'


@pytest.mark.parametrize('bad',['open','unknown','inexact','overlap','wrong_size','gap','missing_code'])
def test_public_context_retains_each_identity_and_byte_gate(monkeypatch,bad):
    net,p,rows,found,calls=public_setup(monkeypatch)
    if bad=='open':rows['helper']['status']='open'
    if bad=='unknown':rows.pop('helper')
    if bad=='inexact':monkeypatch.setattr(net.console(None), 'link_function',lambda obj,name,*a:LinkResult(object(),name!='helper',[],{},linked_code=b'code'))
    if bad=='overlap':rows['helper']['vram']=rows['entry']['vram']
    if bad=='wrong_size':rows['helper']['size']+=4
    if bad=='gap':found['entry']=(4,20,32)
    if bad=='missing_code':monkeypatch.setattr(net.console(None), 'link_function',lambda *a:LinkResult(object(),True,[]))
    assert context.private_unit(net,p,rows['entry'],b'obj') is None


def test_single_source_keeps_entry_and_line_positions_but_declares_other_emitted_bodies(monkeypatch):
    from decompnet.forks import csource
    monkeypatch.setattr(context,'ELFFile',lambda _:object())
    monkeypatch.setattr(context,'_function_symbols',lambda _:{'entry':None,'helper':None,'header_helper':None})
    source='int helper(int x) { /* { */ return x+1; }\nint entry(int x) {\n return helper(x);\n}\n'
    header='static int header_helper(void) { return 3; }\n'
    isolated,private=context.single_source(source,header,'entry',b'obj')
    assert csource.get(isolated,'entry')==csource.get(source,'entry')
    assert csource.find(isolated,'helper') is None and 'int helper(int x) ;' in isolated
    assert csource.find(private,'header_helper') is None
    assert len(isolated)==len(source) and isolated.count('\n')==source.count('\n')
    assert len(private)==len(header) and private.count('\n')==header.count('\n')


def test_single_source_never_guesses_an_unknown_or_macro_generated_definition(monkeypatch):
    monkeypatch.setattr(context,'ELFFile',lambda _:object())
    monkeypatch.setattr(context,'_function_symbols',lambda _:{'entry':None,'unknown':None})
    assert context.single_source('int entry(void) { return 1; }','','entry',b'obj') is None


def test_pending_rename_keeps_independently_verified_auxiliary_address(monkeypatch):
    from decompnet.app import predecessor_context
    net,p,rows,found,calls=setup(monkeypatch)
    original=rows.pop('helper');original['name']='old_helper'
    net.store.one=lambda sql,pid,key: original if key==original['vram'] else rows.get(key)
    net._sym_override={p['id']:SimpleNamespace(resolve=lambda name: original['vram'] if name=='helper' else None)}
    assert context.private_unit(net,p,rows['entry'],b'obj')['context_functions']==['helper']
    assert calls==['helper','entry'] and original['name']=='old_helper'
    net._sym_override={}
    assert predecessor_context.named_row(net,p,'helper') is None


def test_a_caller_spelled_by_address_after_a_rename_is_that_function(monkeypatch):
    net,p,rows,found,calls=setup(monkeypatch)
    rows['_Printf']=rows.pop('entry')
    found['func_80001010']=found.pop('entry')
    stored=[dict(rows['_Printf'],name='_Printf')]
    net.store.all=lambda sql,pid,vram:[r for r in stored if r['vram']==vram]
    assert context.private_unit(net,p,rows['helper'],b'obj')['context_functions']==['func_80001010']
    assert calls==['helper','func_80001010']
    found['func_80009999']=found.pop('func_80001010')
    assert context.private_unit(net,p,rows['helper'],b'obj') is None
    assert 'not a function of this project: func_80009999' in context.unit_problem(net,p,rows['helper'],b'obj')
