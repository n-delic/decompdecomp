"""The SDK sample's audio DMA callback, recognised from its target and offered as a starting source
(consoles/n64/sdk_sample.py, app/sdk_sample_starts.py). The source under test is homemade: the callback written from what
it does, compiled here with SN's GCC 2.7.2 so the target is real machine code with real relocations."""
import pytest

from decompnet import toolchains
from decompnet.app import deep_profiles, profile_probe, sdk_sample_starts
from decompnet.consoles.n64 import sdk_sample
from decompnet.elfobj import extract_function
from decompnet.project import compiler_config

TC = 'sn-n64-272-0006'
SYMBOLS = {'audioNodeList': 0x8007B990, 'audioFrameCounter': 0x8007B9A0, 'sPendingDmaCount': 0x8007B9A4,
           'audioMsgQueue': 0x80046A00, 'D_80046A70': 0x80046A70, 'pfsErrorMsg': 0x8007B9A8,
           'gAudioDmaQueueDebugText': 0x80046B00}
CALLS = {'osVirtualToPhysical': 0x80001000, 'alUnlink': 0x80001100, 'alLink': 0x80001200, 'osPiStartDma': 0x80001300}


def layout(checks=0):
    return sdk_sample.Layout(state='audioNodeList', pad=4, frame='audioFrameCounter', pending='sPendingDmaCount',
                             records='D_80046A70', queue='audioMsgQueue', length=0x200, message='pfsErrorMsg',
                             text='gAudioDmaQueueDebugText', limit=200, checks=checks)


def name_at(address):
    table = {**SYMBOLS, **CALLS}
    for name, at in table.items():
        if at == address:
            return name, 0
    for name, at in table.items():
        if at <= address < at + 0x10:
            return name, address - at
    return f'D_{address:08X}', 0


def target(source):
    """The callback's words and relocations as a ROM target has them: every symbol at a made-up address."""
    if any(toolchains.installed(t) is None for t in (TC, 'wibo', 'psyq-obj-parser')):
        pytest.skip('needs the accepted SN64 compiler, wibo and the pinned converter')
    from decompnet.compiler import compile_source
    cfg = compiler_config(__import__('pathlib').Path('/nowhere'), {'compiler': {'toolchain': TC}})
    result = compile_source(cfg, 'typedef int s32; typedef unsigned int u32; typedef unsigned char u8;', source)
    assert result.ok, result.log
    body = extract_function(result.obj, 'func_80007FA4')
    addresses = {**SYMBOLS, **CALLS}
    relocs = [(r.offset, r.type, addresses[r.symbol] + r.addend) for r in body.relocs if r.symbol in addresses]
    words = [int.from_bytes(body.code[i:i + 4], 'big') for i in range(0, len(body.code), 4)]
    return words, relocs


@pytest.mark.parametrize('checks', [0, 1, 2])
def test_the_callback_is_recognised_and_its_symbols_read_from_the_target(checks):
    text = sdk_sample.sources(layout(checks), 'func_80007FA4')[0]
    words, relocs = target(text)
    found = sdk_sample.recognise(words, relocs, name_at)
    assert found is not None
    assert (found.state, found.pad, found.frame, found.pending, found.records, found.queue, found.length) == \
        ('audioNodeList', 4, 'audioFrameCounter', 'sPendingDmaCount', 'D_80046A70', 'audioMsgQueue', 0x200)
    assert found.checks == checks
    if checks:
        assert (found.message, found.text, found.limit) == ('pfsErrorMsg', 'gAudioDmaQueueDebugText', 200)


def test_the_written_source_is_exact_against_its_own_target():
    text = sdk_sample.sources(layout(2), 'func_80007FA4')[0]
    words, relocs = target(text)
    found = sdk_sample.recognise(words, relocs, name_at)
    again = sdk_sample.sources(found, 'func_80007FA4')
    assert again == [text]


def test_a_check_seen_once_is_offered_in_both_places():
    texts = sdk_sample.sources(layout(1), 'f')
    assert len(texts) == 2 and texts[0] != texts[1]
    assert all(t.count('*(s32 *)0 = -1;') == 1 for t in texts)


def test_another_function_is_not_the_callback():
    assert sdk_sample.recognise([0x03E00008, 0] * 30, [], name_at) is None
    assert sdk_sample.recognise([0x03E00008, 0] * 30, [(0, 4, CALLS['alLink'])], name_at) is None


def test_the_sources_are_judged_under_the_profiles_and_the_first_exact_one_is_kept(monkeypatch):
    class Search:
        limit, tested = 100, 0
        net = object()

        def check(self):
            pass

        def log(self, text):
            pass

    judged = []

    def probe(search, agent, proj, fn, source, profile, **options):
        judged.append((profile['toolchain'], profile['flags']))
        return 0 if profile['toolchain'] == 'sn-n64-272-0004' and profile['flags'][1] == '-mips2' else 40

    monkeypatch.setattr(deep_profiles, 'probe', probe)
    own = {'toolchain': 'sn-n64-272-0006', 'flags': ['-G0', '-mips3', '-O2', '-mgas', '-meb', '-mhard-float']}
    monkeypatch.setattr(sdk_sample_starts, 'plan',
                        lambda net, proj, fn, mine: [('text', p) for p in sdk_sample.profiles(mine)])
    assert sdk_sample_starts.run(Search(), None, {'id': 1}, {'name': 'f'}, own) is True
    assert judged[0] == ('sn-n64-272-0006', own['flags'])  # (the function's own profile is first)
    assert judged[-1][0] == 'sn-n64-272-0004' and len(judged) == len(set(map(repr, judged)))


def test_the_profile_probe_asks_for_the_sample_start_before_its_profiles():
    import inspect
    source = inspect.getsource(profile_probe.run)
    assert source.index('sdk_sample_starts.run') < source.index('before = finished(')


def test_the_n64_console_offers_the_start_and_other_consoles_do_not():
    from types import SimpleNamespace

    from decompnet import consoles
    text = sdk_sample.sources(layout(2), 'func_80007FA4')[0]
    words, relocs = target(text)
    fake = SimpleNamespace(code=b''.join(w.to_bytes(4, 'big') for w in words), relocs=relocs, order='big')
    own = {'toolchain': TC, 'flags': ['-G0', '-mips3', '-O2']}
    offered = consoles.get('n64').start_sources(fake, name_at, 'func_80007FA4', own)
    assert offered and all(source == text for source, _ in offered)
    assert {p['toolchain'] for _, p in offered} == {'sn-n64-272-0006', 'sn-n64-272-0004', 'sn-n64-272-0001'}
    assert consoles.get('ps1').start_sources(fake, name_at, 'f', own) == []
