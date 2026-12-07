"""Recover a bounded function decoded in place by an audited runtime loader."""

import hashlib
import struct
from pathlib import Path

from ...arch.mips_code_recovery import called_extent

# The complete loader establishes the address-derived key, byte operations,
# loop bound, cache synchronization and subsequent direct call. A digest keeps
# the game's code private and declines another loader until it is audited.
_LOADER = '57f4b6932dbbed564b93afd25be9b4490ddde45b1bccd1a6f97595ecd93fc90b'
# This build also decodes an adjacent, separately called cache-control body.
_LOADER_WITH_DATA = 'cea0625215123a136bd3184b26a16c12e1824283511ffb9b222d3455d7f2a103'
_SECOND_STAGE = 'b6c1cab206cfca9d60d5a0f9e61c07c5ba5c32e10d67b0ac6855647b597b4528'
_LOADER_SIZE = 0x13c
_MAX_SIZE = 0x10000


def _find(image, ranges):
    """Return the unique verified function, loader location and variant."""
    from ... import consoles

    matches = set()
    for lo, hi, vram in ranges:
        if not 0 <= lo < hi <= len(image):
            continue
        at = image.find(b'\x3c\x07', lo, hi)
        while at >= 0:
            if (at % 4 == 0 and at + _LOADER_SIZE <= hi
                    and (digest := hashlib.sha256(image[at:at + _LOADER_SIZE]).hexdigest()) in (_LOADER, _LOADER_WITH_DATA)):
                first, second = struct.unpack_from('>II', image, at)
                bound = struct.unpack_from('>I', image, at + 0x58)[0]
                call = struct.unpack_from('>I', image, at + 0x124)[0]
                if first >> 16 == 0x3c07 and second >> 16 == 0x24e7 and bound >> 16 == 0x2ca1 and call >> 26 == 3:
                    imm = second & 0xffff
                    address = ((first & 0xffff) << 16) + (imm - 0x10000 if imm & 0x8000 else imm)
                    size = bound & 0xffff
                    offset = lo + address - vram
                    called = ((vram + at - lo + 0x128) & 0xf0000000) | ((call & 0x3ffffff) << 2)
                    if (address == called and address % 4 == 0 and 16 <= size <= _MAX_SIZE and size % 4 == 0
                            and lo <= offset < hi and offset + size <= len(image) and offset >= at + _LOADER_SIZE
                            and not any(offset < other < offset + size for other, _, _ in ranges)):
                        decoded = transform(image[offset:offset + size], address)
                        console = consoles.get('n64')
                        extent = called_extent(decoded, 0, len(decoded), address,
                                               cpu=console.cpu_variant, asm_check=console.asm_reason)
                        if extent and extent >= 16:
                            matches.add(((offset, size, address, extent), at, digest == _LOADER_WITH_DATA))
            at = image.find(b'\x3c\x07', at + 4, hi)
    return next(iter(matches)) if len(matches) == 1 else None


def find(image, ranges):
    """Return the one verified (ROM offset, size, runtime address, code size), or None."""
    result = _find(image, ranges)
    return result[0] if result else None


def _second_stage(image, ranges, hit, loader):
    """Verify the separately decoded and called cache-control transfer."""
    offset, size, address, _ = hit
    first, second = struct.unpack_from('>II', image, loader + 0x8c)
    bound = struct.unpack_from('>I', image, loader + 0xa0)[0]
    if first >> 16 != 0x3c06 or second >> 16 != 0x24c6 or bound != 0x24040050:
        return None
    imm = second & 0xffff
    target = ((first & 0xffff) << 16) + (imm - 0x10000 if imm & 0x8000 else imm)
    start, end = offset + size, offset + size + 0x50
    if (target != address + size or end > len(image)
            or any(start < other < end for other, _, _ in ranges)):
        return None
    decoded = transform(image[start:end], address)
    if hashlib.sha256(decoded).hexdigest() != _SECOND_STAGE:
        return None
    first_body = transform(image[offset:offset + size], address)
    calls = (int.from_bytes(first_body[i:i + 4], 'big') for i in range(0, len(first_body), 4))
    if not any(word >> 26 == 3 and ((address & 0xf0000000) | ((word & 0x3ffffff) << 2)) == target
               for word in calls):
        return None
    return start, end, decoded


def transform(data, address):
    """Apply the loader's byte arithmetic to a complete word-aligned range."""
    if len(data) % 4:
        raise ValueError('The encrypted code length must be word aligned.')
    key = sum(address.to_bytes(4, 'big')) & 0xff
    decoded = bytearray(data)
    for at in range(0, len(decoded), 4):
        decoded[at + 2] = (decoded[at + 2] - key) & 0xff
        decoded[at + 3] = (decoded[at + 3] + key) & 0xff
    return bytes(decoded)


def analysis(image, ranges):
    """Decode the verified code, keeping every other cartridge byte."""
    if not (result := _find(image, ranges)):
        return None
    hit, loader, has_second_stage = result
    offset, size, address, _ = hit
    first = transform(image[offset:offset + size], address)
    if has_second_stage:
        if not (second := _second_stage(image, ranges, hit, loader)):
            return None
        start, end, decoded = second
        return image[:offset] + first + image[offset + size:start] + decoded + image[end:]
    return image[:offset] + first + image[offset + size:]


def verify_analysis(original, decoded, ranges):
    """Recompute the decoded image from the original before accepting a rebuild."""
    if len(original) != len(decoded):
        return False
    if analysis(original, ranges) == decoded:
        return True
    # Existing projects may contain only the first stage. Keep their exports
    # verifiable; their next reimport can recover the additional called body.
    if not (hit := find(original, ranges)):
        return False
    offset, size, address, _ = hit
    legacy = original[:offset] + transform(original[offset:offset + size], address) + original[offset + size:]
    return decoded == legacy


def observation_image(path, decoded, ranges):
    """Run the original cartridge when analysis code has already been decoded."""
    path = Path(path)
    marker = '.runtime-decoded'
    if not path.stem.endswith(marker):
        return path
    original = path.with_name(path.stem[:-len(marker)] + path.suffix)
    try:
        cartridge = original.read_bytes()
    except OSError:
        return None
    return original if verify_analysis(cartridge, decoded, ranges) else None


def add(config, workdir, image, log=print):
    """Use a private decoded image when the existing code/data seam is unambiguous."""
    import yaml

    from ...rom import split

    original = (workdir / image).read_bytes()
    ranges = split.code_ranges(config)
    if not (result := _find(original, ranges)):
        return image
    hit, loader, has_second_stage = result
    offset, size, address, extent = hit
    second = _second_stage(original, ranges, hit, loader) if has_second_stage else None
    if has_second_stage and second is None:
        return image
    cfg = yaml.safe_load(config.read_text(encoding='utf-8'))
    mappings = split.segments_from_config_data(cfg)
    seams = []
    for segment in cfg.get('segments', []):
        if not isinstance(segment, dict) or segment.get('type') != 'code':
            continue
        end = second[1] if second else offset + size
        mapping = next((item for item in mappings if item.rom_start == segment.get('start')
                        and item.rom_start <= offset < end <= item.rom_end
                        and item.vram + offset - item.rom_start == address), None)
        if mapping is None:
            continue
        subs = segment.get('subsegments') or []
        for i, sub in enumerate(subs):
            if not isinstance(sub, list) or len(sub) < 2 or sub[1] != 'data':
                continue
            if offset < sub[0] < offset + extent:
                following = next((item[0] for item in subs[i + 1:]
                                  if isinstance(item, list) and item and isinstance(item[0], int)), len(original))
                if following >= end:
                    seams.append((subs, i, sub, following))
    if len(seams) != 1:
        return image  # another section or mapping needs independent review
    subs, index, seam, following = seams[0]
    seam[0] = offset + extent
    if second:
        start, end, _ = second
        subs.insert(index + 1, [start, 'c', f'runtime_decoded_{start:08X}'])
        if end < following:
            subs.insert(index + 2, [end, 'data'])
    decoded = analysis(original, ranges)
    if decoded is None:
        return image
    name = f'{Path(image).stem}.runtime-decoded{Path(image).suffix}'
    (workdir / name).write_bytes(decoded)
    cfg.setdefault('options', {})['target_path'] = name
    cfg['sha1'] = hashlib.sha1(decoded).hexdigest()
    config.write_text(yaml.safe_dump(cfg, sort_keys=False), encoding='utf-8')
    log('Recovered a bounded runtime-decoded function for analysis; the original cartridge is retained.')
    return name
