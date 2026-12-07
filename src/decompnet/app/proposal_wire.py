"""How the proposal worker sends its candidates to the app: the request's source once, each candidate as one splice of it.

A candidate is the source with one region rewritten, so sending each in full repeated ~5 KB of identical C per
candidate: a deep pass's proposal worker wrote 104 MB of JSON for 21,039 candidates in 13 requests, and the aliases
sent each source a second time. Here a candidate is `[reference, prefix, suffix, middle, label]`: the first `prefix`
and last `suffix` characters of the reference with `middle` between them. The reference is the base (-1) or the
candidate just before (its index), whichever leaves the shorter middle: a family that rewrites the whole function
(a respelling, a declaration moved to the top and a use at the end) proposes many children of one rewritten form, and
the previous child shares far more of it than the base does. An alias names its candidate by index. `expand`
gives back the exact strings and lists `encode` was given, so what the app compiles is unchanged.
"""


def _prefix(a, b):
    """The length of the longest common prefix of `a` and `b` (a binary search over C-level slice compares)."""
    low, high = 0, min(len(a), len(b))
    if a[:high] == b[:high]:
        return high
    while low < high:
        middle = (low + high + 1) // 2
        if a[low:middle] == b[low:middle]:
            low = middle
        else:
            high = middle - 1
    return low


def _suffix(a, b, limit):
    """The length of the longest common suffix of `a` and `b`, at most `limit`."""
    low, high = 0, limit
    if a[len(a) - high:] == b[len(b) - high:]:
        return high
    while low < high:
        middle = (low + high + 1) // 2
        if a[len(a) - middle:len(a) - low] == b[len(b) - middle:len(b) - low]:
            low = middle
        else:
            high = middle - 1
    return low


def splice(base, text):
    """[prefix, suffix, middle] with base[:prefix] + middle + base[len(base)-suffix:] == text."""
    prefix = _prefix(base, text)
    suffix = _suffix(base, text, min(len(base), len(text)) - prefix)
    return [prefix, suffix, text[prefix:len(text) - suffix]]


def encode(base, candidates, aliases):
    """The wire form of [(source, label)] and [(source, families)], every source a splice of `base` or the one before it."""
    index = {}
    edits = []
    previous = None
    for number, (text, label) in enumerate(candidates):
        index.setdefault(text, number)
        edit = [-1] + splice(base, text)
        if previous is not None and len(edit[3]) > 64:
            other = [number - 1] + splice(previous, text)
            if len(other[3]) < len(edit[3]):
                edit = other
        edits.append(edit + [label])
        previous = text
    return {'base': base, 'edits': edits,
            'alias_indexes': [[index[text], families] for text, families in aliases]}


def expand(result):
    """`result` with 'candidates' and 'aliases' as full strings again (a result already in that form is returned as it is)."""
    if 'edits' not in result:
        return result
    base = result.pop('base')
    texts = []
    for reference, prefix, suffix, middle, _ in result['edits']:
        source = base if reference < 0 else texts[reference]
        texts.append(source[:prefix] + middle + source[len(source) - suffix:])
    result['candidates'] = [(text, edit[4]) for text, edit in zip(texts, result.pop('edits'))]
    result['aliases'] = [(texts[number], families) for number, families in result.pop('alias_indexes')]
    return result
