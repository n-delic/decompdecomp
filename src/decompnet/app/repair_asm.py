"""The target's assembly as a repair family should read it: callees and data under the names the C uses.

A function's stored assembly keeps the names it was split with (`jal func_8005BB50`); a symbol identified or renamed
later (`sprintf`) is what drafts and agents' C call. Families that pair the C's calls with the target's `jal`s then see
no call of that name and propose nothing: an 84-instruction N64 function's missing `sprintf` argument was offered in a
run on the renamed text and never in prove_chain.

Drafts also read calls the console respells (`Console.draft_call_names`: on GBA a call to a bare luvdis label, and one
to a libgcc call-through-a-register thunk), so a source drafted that way calls a name the stored assembly doesn't have.
The two go opposite ways: a renamed symbol is taken up when the source spells its new name; a respelled call is taken
up unless the source still calls the stored name. Saved drafts from before still call `sub_X` for a thunk, and
`arm_call_veneer_indirect` finds those calls only under that name: naming the thunk for them took its children away on
five open functions of a GBA game."""
import re

_AUTO = re.compile(r'\b(?:func|D)_[0-9A-F]{8}\b')
# data the split filed as another symbol plus an offset: `%lo(D_80022B20 + 0x204)` is what the C calls D_80022D24
_OFFSET = re.compile(r'%(hi|lo)\((?:func|D)_([0-9A-F]{8}) \+ (0x[0-9A-Fa-f]+|\d+)\)')
_CALL = re.compile(r'^(\s*bl\s+)(\w+)', re.M)


def _address_name(match) -> str:
    return f'D_{int(match[2], 16) + int(match[3], 0):08X}'


def renames(net, proj, asm: str) -> dict:
    """{name in `asm`: the name drafts read there now}: automatic names renamed since the split, and the calls the
    console respells (their keys are never automatic names)."""
    if not asm:
        return {}
    found = {}
    rename = getattr(net, 'rename_tokens', None)
    if rename is not None:
        tokens = set(_AUTO.findall(asm)) | {_address_name(m) for m in _OFFSET.finditer(asm)}
        found = {token: now for token in tokens if (now := rename(proj, token)) != token}
    console = getattr(net, 'console', None)
    if console is not None:
        respelled = console(proj).draft_call_names(asm, lambda address: net.symbols(proj['id']).name_at(address))
        if respelled != asm:
            found |= {old[1]: new[1] for old, new in zip(_CALL.findall(asm), _CALL.findall(respelled))
                      if old[1] != new[1] and not _AUTO.fullmatch(old[1])}
    return found


def apply(asm: str, names: dict, source: str) -> str:
    """`asm` with each of `names` under the name `source` reads it by; unchanged otherwise."""
    if not asm:
        return ''
    words = set(re.findall(r'\b[A-Za-z_]\w*', source or ''))
    # a source still written with the old name keeps it
    spelled = {token: now for token, now in names.items()
               if _AUTO.fullmatch(token) and token not in words and now in words}
    calls = {token: now for token, now in names.items() if not _AUTO.fullmatch(token) and token not in words}
    if spelled:
        asm = _AUTO.sub(lambda m: spelled.get(m[0], m[0]), asm)
    if calls:
        asm = _CALL.sub(lambda m: m[1] + calls.get(m[2], m[2]), asm)

    def named(match):
        # only when the source declares or reads that address by name: a rule's `%lo\(name\)` guard then fires
        target = _address_name(match)
        spelled = next((word for word in (names.get(target), target) if word in words), None)
        return f'%{match[1]}({spelled})' if spelled else match[0]
    return _OFFSET.sub(named, asm)


def current(net, proj, asm: str, source: str) -> str:
    """The stored `asm` as a repair family reading `source` should see it; the stored text itself is never changed."""
    return apply(asm, renames(net, proj, asm), source)


def canonical(net, proj, asm: str) -> str:
    """The target's current symbol names, even when a donor source does not yet spell them."""
    names = renames(net, proj, asm)
    return _AUTO.sub(lambda match: names.get(match[0], match[0]), asm or '')
