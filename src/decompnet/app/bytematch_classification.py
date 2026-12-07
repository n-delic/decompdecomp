"""Evidence for classifying entries in a byte-verified ROM export."""
import hashlib
import json

from .. import consoles
from ..rom import split
from .source_assembly import verified


def sdk_entries(store, proj, net=None):
    """Map the original SDK entry and extent to the digest of its linked bytes."""
    rows = store.all(
        "SELECT * FROM functions WHERE project_id=? AND status IN ('asm', 'matched') AND rom_offset IS NOT NULL", proj['id'],
    )
    if not rows:
        return {}
    hints = {}
    if net is not None:
        from .sdk_identity import identify

        hints = identify(net, proj, {}, include_asm=True, builtin=True)
    entries = {}
    for row in rows:
        body = bytes(row['target'] or b'')
        if not body or len(body) != row['size']:
            continue
        digest = hashlib.sha256(body).hexdigest()
        proof = json.loads(row['meta'] or '{}').get('verified_assembly') or {}
        # The app also binds proofs to compiler settings and local archive paths.
        # The export only needs the SDK identity of the *same linked bytes*.
        if proof.get('kind') == 'sdk' and (verified(proj, row) or (
            proof.get('verified') is True and proof.get('target_sha256') == digest
        )):
            entries[row['vram'], row['rom_offset'], row['size']] = digest
        elif hints.get(row['id'], {}).get('fingerprint'):
            entries[row['vram'], row['rom_offset'], row['size']] = digest
    return entries


def classify(stage, manifest, units, sdk):
    """Classify only a whole report entry, bound to the verified analysis image."""
    from .repository_sync import inside

    image_name = manifest.get('image')
    if not image_name:
        return {}
    image = inside(stage, image_name).read_bytes()
    image_sha1 = hashlib.sha1(image).hexdigest()
    if image_sha1 != manifest.get('sha1'):
        raise ValueError('The analysis image does not match the export checksum.')
    console = consoles.get(manifest.get('platform'))
    ranges = console.progress_image_spans(image)
    entries = {f"{fn['seg']}/{fn['name']}": fn for fn in manifest['functions']}
    kinds = {}
    for unit in units:
        name = unit['name']
        entry = entries.get(name)
        if not entry:
            continue
        rom, vram = entry.get('rom'), entry.get('vram')
        primary = [fn for fn in unit.get('functions', []) if fn['name'] == entry['name']]
        if len(primary) != 1 or rom is None or vram is None:
            continue
        size = int(primary[0]['size'])
        if size <= 0 or not 0 <= rom <= len(image) - size:
            continue
        if category := next((kind for kind, spans in ranges.items()
                             if (kind == 'sdk' or not entry.get('c'))
                             and any(start <= rom and rom + size <= end for start, end in spans)), None):
            kinds[name] = category
            continue
        body = image[rom:rom + size]
        digest = sdk.get((vram, rom, size))
        if (
            (digest and digest == hashlib.sha256(body).hexdigest())
            or (size in console.sdk_linked_sizes and console.sdk_linked_identity(body, image_sha1))
            or (size in console.sdk_assembly_sizes and console.sdk_assembly_identity(body))
        ):
            kinds[name] = 'sdk'
            continue
        if (asm := entry.get('asm')) and not entry.get('c'):
            path = inside(stage, asm)
            if path.is_file() and split.describes_data(path, entry['name'], rom, vram, size):
                kinds[name] = 'data'
    return kinds
