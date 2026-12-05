"""A cheaper `decomprepair.rules.signature`, installed into the library on import.

The library's registry asks `rules.signature()` on every `declared()` call to notice a rule file added, changed or
removed. That lists every rules folder and stats every file, and a proposal worker asks hundreds of times a second: a
worker's CPU log on a large N64 game showed 23 s of its 54 s of generation in `scandir` and `stat` for a folder that had
not changed. Python's registry is pinned at the last Python tag of decomp-repair, so the fix lives here.

The answer is kept while the folders' own modification times stay the same (adding, removing or replacing a file, as
add_repair_rule does with `os.replace`, changes them at once) and the environment variable names the same folders, and
for at most `REFRESH` seconds, so a rule file edited in place is still seen within that time."""
import os
import time

try:
    from decomprepair import rules
except ImportError:   # a library without rules: nothing to speed up
    rules = None

REFRESH = 2.0
_original = None
_cache = (None, 0.0, ())   # (key, when, signature)


def _key():
    out = [os.environ.get(rules.ENVIRONMENT, '')]
    for folder in rules.directories():
        try:
            out.append(folder.stat().st_mtime_ns)
        except OSError:
            out.append(None)
    return tuple(out)


def signature():
    global _cache
    key, now = _key(), time.monotonic()
    if _cache[0] == key and now - _cache[1] < REFRESH:
        return _cache[2]
    value = _original()
    _cache = (key, now, value)
    return value


def clear():
    global _cache
    _cache = (None, 0.0, ())


def install():
    global _original
    if rules is None or _original is not None or not hasattr(rules, 'signature'):
        return
    _original = rules.signature
    rules.signature = signature


install()
