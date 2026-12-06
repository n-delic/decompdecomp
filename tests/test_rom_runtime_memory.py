"""Runtime bank evidence selects only an owner's consistently observed image bytes."""
import hashlib

import pytest

from decompnet.network import NetworkError
from decompnet.rom.runtime_memory import reader


def fixture():
    image = bytes(range(256))*4
    sha = hashlib.sha1(image).hexdigest()
    fn = dict(rom_offset=0x100, size=0x20, vram=0x80002000)
    body = [0x100, 0x120, 0x80002000]
    bank = [0x100, 0x180, 0x80002000]
    return image, sha, fn, dict(image_sha1=sha, contexts=[dict(body=body, bank=bank)])


def test_own_captured_bank_reads_original_bytes_without_affecting_other_owners():
    image, sha, fn, spec = fixture()
    read = reader(image, spec, fn, sha)
    assert read(0x80002060, 4) == image[0x160:0x164]
    assert read(0x80003000, 4) is None
    assert reader(image, spec, dict(fn, rom_offset=0x200), sha) is None
    assert reader(image, spec, dict(fn, size=4), sha) is None


def test_disagreement_or_missing_coverage_never_selects_one_context():
    image, sha, fn, spec = fixture()
    spec['contexts'].append(dict(body=[0x100, 0x120, 0x80002000], bank=[0x100, 0x140, 0x80002000]))
    read = reader(image, spec, fn, sha)
    with pytest.raises(NetworkError, match='do not agree'):
        read(0x80002060, 4)
    assert read(0x80002020, 4) == image[0x120:0x124]


def test_changed_image_and_invalid_mapping_are_rejected():
    image, sha, fn, spec = fixture()
    with pytest.raises(NetworkError, match='another image'):
        reader(image, spec, fn, '0'*40)
    spec['contexts'][0]['bank'][2] += 4
    with pytest.raises(NetworkError, match='invalid'):
        reader(image, spec, fn, sha)


def test_merge_only_attaches_staged_bodies_at_the_observed_mapping():
    from decompnet.rom.runtime_memory import merge_observations

    image, sha, fn, spec = fixture()
    observed = [dict(bank=(0x100, 0x180, 0x80002000))]
    accepted = [(0x100, 0x120, 0x80002000), (0x120, 0x130, 0x80002020),
                (0x130, 0x140, 0x80003000), (0x200, 0x210, 0x80002100)]
    merged = merge_observations(image, observed, accepted, existing=spec)
    assert merged['image_sha1'] == sha and len(merged['contexts']) == 2
    assert reader(image, merged, fn, sha)(0x80002060, 4) == image[0x160:0x164]
    assert reader(image, merged, dict(rom_offset=0x120, size=0x10, vram=0x80002020), sha) is not None
    with pytest.raises(NetworkError, match='another image'):
        merge_observations(image+b'x', observed, accepted, existing=spec)


def test_reimport_merge_preserves_observed_pairs_without_cross_pairing():
    from decompnet.rom.runtime_memory import merge_manifests

    image, sha, _, first = fixture()
    second = dict(image_sha1=sha, contexts=[dict(body=[0x120, 0x130, 0x80002020],
                                                bank=[0x100, 0x1c0, 0x80002000])])
    merged = merge_manifests(image, first, second)
    assert merged['contexts'] == first['contexts'] + second['contexts']
    with pytest.raises(NetworkError, match='another image'):
        merge_manifests(image+b'x', first, second)
