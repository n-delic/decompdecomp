"""Owner-specific original-image bytes witnessed in runtime bank captures."""

from ..network import NetworkError


def reader(image, spec, function, image_sha1):
    """Read only bytes whose mapping agrees in every captured context for this body.

    These maps describe sampled executions, not all possible game states. A
    conflicting or incomplete set of observations cannot choose a byte value.
    They never introduce bytes from a different analysis image.
    """
    if not isinstance(spec, dict) or spec.get('image_sha1') != image_sha1 or not isinstance(spec.get('contexts'), list):
        raise NetworkError('Runtime memory evidence belongs to another image or is invalid. Scan the code again.')
    entries = []
    for item in spec['contexts']:
        if not isinstance(item, dict):
            raise NetworkError('Runtime memory evidence is invalid. Scan the code again.')
        body, bank = item.get('body'), item.get('bank')
        if (not isinstance(body, (list, tuple)) or not isinstance(bank, (list, tuple))
                or len(body) != 3 or len(bank) != 3 or any(type(x) is not int for x in (*body, *bank))):
            raise NetworkError('Runtime memory evidence is invalid. Scan the code again.')
        lo, hi, vram = bank
        if (not 0 <= lo < hi <= len(image) or not 0 <= vram <= 0xffffffff-(hi-lo)
                or any(x % 4 for x in (lo, hi, vram))
                or not lo <= body[0] < body[1] <= hi or body[2]-body[0] != vram-lo):
            raise NetworkError('Runtime memory evidence is invalid. Scan the code again.')
        entries.append((tuple(body), (lo, hi, vram)))
    try:
        key = (function['rom_offset'], function['rom_offset'] + function['size'], function['vram'])
    except (KeyError, IndexError, TypeError):
        return None
    banks = [bank for body, bank in entries if body == key]
    if not banks:
        return None

    def read(address, size):
        values = []
        for lo, hi, vram in banks:
            offset = lo + address-vram
            values.append(bytes(image[offset:offset+size]) if size >= 0 and lo <= offset <= hi-size else None)
        present = {value for value in values if value is not None}
        if not present:
            return None
        if len(present) != 1 or any(value is None for value in values):
            raise NetworkError(f'Cannot verify bytes at 0x{address:X}: captured runtime banks do not agree. '
                               'Review the overlay mappings.')
        return present.pop()
    return read


def merge_observations(image, observations, accepted, existing=None):
    """Bind staged functions to their observed banks without storing game bytes.

    Only bodies already accepted by the staged split qualify. A captured bank
    can also cover newly established callees at the same ROM-to-RAM mapping.
    """
    import hashlib

    sha = hashlib.sha1(image).hexdigest()
    accepted = {tuple(body) for body in accepted}
    contexts = []
    if existing is not None:
        # Validate the whole manifest even if none of its owners is selected.
        reader(image, existing, {}, sha)
        contexts.extend(existing['contexts'])
    for observation in observations:
        bank = observation.get('bank')
        if not isinstance(bank, (list, tuple)) or len(bank) != 3 or any(type(x) is not int for x in bank):
            raise NetworkError('Runtime memory evidence is invalid. Scan the code again.')
        lo, hi, address = bank
        if (not 0 <= lo < hi <= len(image) or not 0 <= address <= 0xffffffff-(hi-lo)
                or any(x % 4 for x in bank)):
            raise NetworkError('Runtime memory evidence is invalid. Scan the code again.')
        for body in accepted:
            if (len(body) == 3 and all(type(x) is int for x in body) and lo <= body[0] < body[1] <= hi
                    and body[2]-body[0] == address-lo):
                contexts.append(dict(body=list(body), bank=list(bank)))
    unique = {(tuple(row['body']), tuple(row['bank'])) for row in contexts}
    return dict(image_sha1=sha, contexts=[dict(body=list(body), bank=list(bank)) for body, bank in sorted(unique)])


def merge_manifests(image, *manifests):
    """Preserve the exact witnessed body/bank pairs when a game is reimported."""
    import hashlib

    sha = hashlib.sha1(image).hexdigest()
    entries = set()
    for manifest in manifests:
        if manifest is None:
            continue
        reader(image, manifest, {}, sha)
        entries.update((tuple(row['body']), tuple(row['bank'])) for row in manifest['contexts'])
    return dict(image_sha1=sha, contexts=[dict(body=list(body), bank=list(bank)) for body, bank in sorted(entries)])
