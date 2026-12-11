"""Linked SDK fingerprints must be bound to the complete body and image."""
import hashlib
from types import SimpleNamespace

import pytest

from decompnet.consoles.n64 import sdk_linked


@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('8081d37a7463efd172c8f0b006ee7ce4fddb12826faab65073fafe16ce990dab', 16, '__osExceptionPreamble'),
    ('ffd9b4ef7ede2edbbad8f193da4f14f841318f70e870c0e4e54b992273702a1f', 32, '__ptExceptionPreamble'),
    ('bbf04453bd2414ee9dfe1663dd5f74f625126b8d485f2995bc644b438a8f6a71', 160, '__ptException'),
    ('54687027e918662c0f4fad3b0c02369bcb54450afefab18763aeb2a130f15c15', 112, '__osDisableInt'),
    ('56d0980fd0dbff05336c1bf6863ee9d7df5b5e914ed6bfa1e67cbb51531cc0d6', 160, 'osSetIntMask'),
])
def test_known_linked_sdk_identity_is_image_and_size_bound(monkeypatch, digest, size, name):
    image = '47ae795a2b12783a13e2b8d03439ce9a39fc826c'
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), image)
    assert proof['name'] == name and not proof['from_c'] and proof['bytes'] == size
    assert sdk_linked.identify(bytes(size), '0'*40) is None
    assert sdk_linked.identify(bytes(size + 4), image) is None


@pytest.mark.parametrize('image', [
    'cf806ff2603640a748fca5026ded28802f1f4a50',
    '0f07d05f6696deb9df26481881723517833a134c',
])
@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('48aaeb35564e08822c2bdb27216388c251c5694800d6ecdfcf7e097b9a755ac0', 28, '__d_to_ll'),
    ('f8bea959cb8ea987ad5d91b842cf546fb7d18ff8fc740c2e8417d4270aad84cd', 28, '__f_to_ll'),
    ('f827e7595e739486bed493f6652a7f4f147490ddcb4bf2134eaa2711cbaa426a', 160, '__d_to_ull'),
    ('c026001547b5a50c4149ac721e28d292d23ba56d3986c458544b586143391b6c', 156, '__f_to_ull'),
    ('3ba11f1a28a9802b21e5d730228be65dacb4301cb4c994f6806afc96828168e9', 24, '__ll_to_d'),
    ('2982a1e508fc621881ff0dd7f87fbd3b7c4887c2e03cfb32508c90fe86bb5fe5', 24, '__ll_to_f'),
])
def test_linked_conversion_identity_requires_the_image_and_full_body(monkeypatch, image, digest, size, name):
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), image)
    assert proof['name'] == name and proof['from_c'] and proof['bytes'] == size
    assert sdk_linked.identify(bytes(size), '0'*40) is None
    assert sdk_linked.identify(bytes(size+4), image) is None


def test_linked_identity_rejects_a_changed_body_or_image(monkeypatch):
    code = bytes(range(28))
    digest = hashlib.sha256(code).hexdigest()
    monkeypatch.setattr(sdk_linked, '_LIBULTRA', {'a'*40: {digest: ('conversion', 28, True, 'libc/llcvt.c')}})
    assert sdk_linked.identify(code, 'a'*40)['name'] == 'conversion'
    assert sdk_linked.identify(code[:-1] + b'\xff', 'a'*40) is None
    assert sdk_linked.identify(code, 'b'*40) is None


@pytest.mark.parametrize('image', ['28629c79a40c2b06d321d062dd080c3c9630a4be',
                                  '5fa5edaba83fc7f19b6e365b50fc6e14392baabf'])
@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('cea0625215123a136bd3184b26a16c12e1824283511ffb9b222d3455d7f2a103', 316, 'LeoBootGame'),
    ('3d7fd92a4edf000a34f12ebb810f5c18524258d1b16a7dbe04f94e5312dced7b', 828, '__LeoBootGame2'),
])
def test_leo_reboot_c_is_bound_to_the_complete_body_and_analysis(monkeypatch, image, digest, size, name):
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), image)
    assert proof['name'] == name and proof['from_c'] and proof['corpus'] == '64DD Leo C library'
    assert proof['reference'] == sdk_linked._LEO_REFERENCE
    assert sdk_linked.identify(bytes(size), '0' * 40) is None
    assert sdk_linked.identify(bytes(size + 4), image) is None


@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('48aaeb35564e08822c2bdb27216388c251c5694800d6ecdfcf7e097b9a755ac0', 28, '__d_to_ll'),
    ('f8bea959cb8ea987ad5d91b842cf546fb7d18ff8fc740c2e8417d4270aad84cd', 28, '__f_to_ll'),
    ('dcff610b8bf0a19cae292358d4dc3be7813ca66df72ab3e63e365fbd2665a814', 160, '__d_to_ull'),
    ('00dc74dfb22b0b1c45e63f0c92c27b961bc5b9e4dd13d1714fefb39495e8ce0e', 156, '__f_to_ull'),
    ('3ba11f1a28a9802b21e5d730228be65dacb4301cb4c994f6806afc96828168e9', 24, '__ll_to_d'),
    ('2982a1e508fc621881ff0dd7f87fbd3b7c4887c2e03cfb32508c90fe86bb5fe5', 24, '__ll_to_f'),
])
def test_another_linked_conversion_build_is_image_and_size_bound(monkeypatch, digest, size, name):
    image = '6da1a6a2bda687d50e798d80c342948ad1738202'
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), image)
    assert proof['name'] == name and proof['from_c'] and proof['bytes'] == size
    assert sdk_linked.identify(bytes(size), '0' * 40) is None
    assert sdk_linked.identify(bytes(size + 4), image) is None


@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('c7aef2cbbfa32126c10f8cd6163fc19354ae5ac61f6b7aeb8bf5c8c773a3d290', 1268, '__umoddi3'),
    ('0725799e5dedf7255d099304853ea4690453c16a0f37ff5a9c87f2c7f16c370a', 1516, '__divdi3'),
])
def test_sn_gcc_281_libgcc_division_is_sdk_c_bound_to_its_image(monkeypatch, digest, size, name):
    """An N64 game built with SN GCC 2.8.1 left its libgcc 64-bit division helpers open as game code."""
    image = '329f4d560b0ba7da622edd9b84523e86e265fffe'
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), image)
    assert proof['name'] == name and proof['from_c'] and proof['corpus'] == sdk_linked.CORPUS
    assert size in sdk_linked.SIZES
    assert sdk_linked.identify(bytes(size), '0'*40) is None
    assert sdk_linked.identify(bytes(size + 4), image) is None


def test_reviewed_entries_split_a_verified_merged_body(monkeypatch):
    from decompnet.rom.split import AsmLine, RomFunction

    words = (0x24020001, 0x03e00008, 0, 0x24020002, 0x03e00008, 0)
    image = b''.join(word.to_bytes(4, 'big') for word in words)
    base = 0x80001000
    monkeypatch.setattr(sdk_linked, '_REVIEWED_IMAGE', hashlib.sha1(image).hexdigest())
    monkeypatch.setattr(sdk_linked, '_REVIEWED_BLOCKS', [(0, 24, hashlib.sha256(image).hexdigest())])
    monkeypatch.setattr(sdk_linked, '_REVIEWED_ENTRIES', [(0, 12), (12, 24)])
    lines = [AsmLine(i * 4, base + i * 4, word, '', '') for i, word in enumerate(words)]
    fn = RomFunction('merged', base, 0, 'code', lines, '', set())
    result = SimpleNamespace(functions=[fn])

    sdk_linked.split_reviewed_entries(result, image)
    assert [(part.rom, part.size) for part in result.functions] == [(0, 12), (12, 12)]
    result.functions[:] = [fn]
    sdk_linked.split_reviewed_entries(result, image[:-1] + b'\x01')
    assert result.functions == [fn]


_GULTRA_ROM_2_0I_IMAGE = '697c1e895fc840826fcb6a6f37411a2af6d6f47c'


@pytest.mark.parametrize(('digest', 'size', 'name'), [
    ('2a48b9dba76d8ed53ed50067cc9dcee1239c34b5fc0fe374be01b0a31263a710', 1396, '__osException'),
    ('704d06051a19db1ef97ee8625745852427385dd9249f0fa312e35646cc453029', 16, '__osExceptionPreamble'),
    ('99e1c92e7cf1cfd232fb522c66a37541e9d9b158eb8bc51dbe469bcafb89512b', 1380, '__osException'),
    ('22cb00283a6371d22f5c66c95bee0c6907e2182048fa28faecd18239db396281', 240, 'send_mesg'),
    ('37b1b2db0090e965a0bb4fb1acebc15cb2299d8215ef47c375894c493d6331eb', 264, '__osEnqueueAndYield'),
    ('25155223a339f4ca8df1be9adbd22688b0d1b77dfaf66ac651edcd5817da64ad', 380, '__osDispatchThread'),
    ('b9d4d1bc3ad8f7c05af98115b5828f6c53aaa75bdc5fd0c5339ff9c1e5b8da76', 12, '__osCleanupThread'),
    ('012c65c7bddb3281b60ae206830c42c12b75e3da9acbeaeae50a7536211d62b1', 160, 'osSetIntMask'),
])
def test_libgultra_rom_2_0i_exception_code_is_sdk_assembly_bound_to_its_image(monkeypatch, digest, size, name):
    """An N64 game's relocated exceptasm.s and setintmask.s routines were set aside only as plain assembly."""
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    proof = sdk_linked.identify(bytes(size), _GULTRA_ROM_2_0I_IMAGE)
    assert proof['name'] == name and not proof['from_c'] and proof['bytes'] == size
    assert proof['corpus'] == 'libultra handwritten assembly' and proof['reference'].endswith('.s')
    assert size in sdk_linked.SIZES
    assert sdk_linked.identify(bytes(size), '0'*40) is None
    assert sdk_linked.identify(bytes(size + 4), _GULTRA_ROM_2_0I_IMAGE) is None


def test_relocated_linked_sdk_assembly_is_classified_as_sdk_with_its_name(monkeypatch):
    """The classifier Check again and import use (known_proof) names relocated SDK assembly from the image's table,
    before the processor's asm_reason files it as the game's own assembly."""
    import json

    from decompnet import consoles
    from decompnet.app import sdk_assembly

    digest = '012c65c7bddb3281b60ae206830c42c12b75e3da9acbeaeae50a7536211d62b1'
    monkeypatch.setattr(sdk_linked.hashlib, 'sha256', lambda _: SimpleNamespace(hexdigest=lambda: digest))
    config = {'kind': 'rom', 'platform': 'n64', 'big_endian': True, 'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': []},
              'rom': {'sha1': _GULTRA_ROM_2_0I_IMAGE, 'analysis_sha1': _GULTRA_ROM_2_0I_IMAGE}}
    proj = {'config': json.dumps(config)}
    fn = {'target': bytes(160), 'size': 160, 'vram': 0x80073D40, 'rom_offset': 0x6ED40, 'name': 'func_80073D40', 'meta': '{}',
          'relocs': json.dumps([[8, 5, 0x8008C830], [12, 6, 0x8008C830]])}
    proof = sdk_assembly.known_proof(consoles.get('n64'), proj, fn)
    assert proof['name'] == 'osSetIntMask' and proof['kind'] == 'sdk' and proof['image_sha1'] == _GULTRA_ROM_2_0I_IMAGE
    meta = {}
    status, meta = sdk_assembly.classify_recovered(consoles.get('n64'), proj, fn, 'open', meta)
    assert status == 'asm' and meta['sdk_display']['name'] == 'osSetIntMask'
    config['rom']['analysis_sha1'] = '0' * 40
    assert sdk_assembly.known_proof(consoles.get('n64'), {'config': json.dumps(config)}, fn) is None
