"""A cheaper `decomprepair.rules.signature`, installed into the library on import.

The library's registry asks `rules.signature()` on every `declared()` call to notice a rule file added, changed or
removed. That lists every rules folder and stats every file, and a proposal worker asks hundreds of times a second: a
worker's CPU log on a large N64 game showed 23 s of its 54 s of generation in `scandir` and `stat` for a folder that had
not changed. Python's registry is pinned at the last Python tag of decomp-repair, so the fix lives here.

The answer is kept while the folders' own modification times stay the same (adding, removing or replacing a file, as
add_repair_rule does with `os.replace`, changes them at once) and the environment variable names the same folders, and
for at most `REFRESH` seconds, so a rule file edited in place is still seen within that time. The folders themselves are
looked at no more than once every `CHECK` seconds: about 30 proposal workers asking all the time still spent ~200 s of
CPU in 20 minutes statting the folders on every call, and ~150 s in full rescans when REFRESH was 2 s.
"""
import os
import time

try:
    from decomprepair import rules
except ImportError:   # a library without rules: nothing to speed up
    rules = None

CHECK = 1.0     # seconds between looks at the folders' modification times
REFRESH = 30.0  # seconds before a full rescan even when no folder changed (a rule file edited in place)
_original = None
_cache = (None, 0.0, ())   # (key, when the signature was read, signature)
_checked = 0.0             # when the key was last compared


def _key():
    out = [os.environ.get(rules.ENVIRONMENT, '')]
    for folder in rules.directories():
        try:
            out.append(folder.stat().st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def signature():
    global _cache, _checked
    now = time.monotonic()
    if (_cache[0] is not None and now - _checked < CHECK and now - _cache[1] < REFRESH
            and _cache[0][0] == os.environ.get(rules.ENVIRONMENT, '')):
        return _cache[2]  # (looked at less than CHECK seconds ago, the same folders named: no disk access at all)
    key = _key()
    _checked = now
    if _cache[0] == key and now - _cache[1] < REFRESH:
        return _cache[2]
    value = _original()
    _cache = (key, now, value)
    return value


def clear():
    global _cache, _checked
    _cache, _checked = (None, 0.0, ()), 0.0


def install():
    global _original
    if rules is None or _original is not None or not hasattr(rules, 'signature'):
        return
    _original = rules.signature
    rules.signature = signature


install()
