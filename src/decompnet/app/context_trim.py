"""Verified minimal `context.h` trimming for native deep-judge plans.

Large ROM projects accumulate thousands of top-level `extern` function prototypes and global
declarations in `context.h`. Re-parsing all of them in `cc1` on every candidate can dominate
compile time even though a single function only touches a handful of symbols.

We trim only top-level `extern` declarations (outside `{ ... }` bodies and not spanning
preprocessor directives) whose declared identifiers are unreferenced by the function's
`best_source`, target `asm`, `relocs`, `seed`, name/aliases, or any kept part of `context.h`
(all preprocessor lines, `typedef`s, `struct`/`union`/`enum` definitions, and `static`/`inline`
functions are always kept verbatim). Before a trimmed header is used in a judge plan, it is
verified once to produce byte-identical compiled object output on `best_source` and cached per
`(project_id, fn_id, sha256(header), sha256(best_source))`.
"""

from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import threading
from collections import OrderedDict
from collections.abc import Iterable

log = logging.getLogger('decompdecomp')

MIN_TRIM_BYTES = 4096
MIN_SAVED_BYTES = 2048
MIN_SAVED_RATIO = 0.20
_MAX_VERIFY_CACHE = 512
_MAX_VERIFY_CACHE_BYTES = 64 * 1024 * 1024  # 64 MiB of cached trimmed context.h strings

_VERIFY_LOCK = threading.Lock()
_VERIFY_CACHE: OrderedDict[tuple, str | None] = OrderedDict()
_VERIFY_CACHE_BYTES = 0

_OUTER_RE = re.compile(
    r'(?P<comment>/\*[\s\S]*?\*/|//[^\n]*)'
    r'|(?P<string>"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\')'
    r'|(?P<pp>^[ \t]*#(?:[^\n\\]|\\\r?\n)*)'
    r'|(?P<brace>[{}])'
    r'|(?P<semi>;)',
    re.MULTILINE,
)
_COMMENT_RE = re.compile(r'/\*[\s\S]*?\*/|//[^\n]*')
_DEFINE_RE = re.compile(r'^[ \t]*#[ \t]*define[ \t]+([A-Za-z_][A-Za-z0-9_]*)')
_EXTERN_LINKAGE_RE = re.compile(r'^\s*extern\s+"[^"]*"\s*$')
_STARTS_EXTERN_RE = re.compile(r'^\s*(?:__extension__\s+)?extern\b')
_SIMPLE_EXTERN_RE = re.compile(
    r'^\s*extern\s+'
    r'(?:(?:const|volatile|unsigned|signed|long|short|struct|union|enum)\s+)*'
    r'[A-Za-z_][A-Za-z0-9_]*(?:\s*\*+|\s+)'
    r'(?:(?:const|volatile)\s+)*'
    r'([A-Za-z_][A-Za-z0-9_]*)\s*'
    r'(?:\([^()]*\)|(?:\[[^\[\]]*\])+)?\s*$'
)
_IDENT_RE = re.compile(r'[A-Za-z_][A-Za-z0-9_]*')
_DECL_TOKEN_RE = re.compile(
    r'"(?:\\.|[^"\\\n])*"|\'(?:\\.|[^\'\\\n])*\'|[A-Za-z_][A-Za-z0-9_]*|[()\[\],*=]'
)
_TRAILING_EOL_RE = re.compile(r'[ \t]*\r?\n')
_TEMP_WORKSPACE_RE = re.compile(rb'decompnet-[A-Za-z0-9_-]+')

_C_KEYWORDS = frozenset({
    'auto', 'char', 'const', 'double', 'enum', 'extern', 'float', 'inline', 'int', 'long',
    'register', 'restrict', 'short', 'signed', 'static', 'struct', 'typedef', 'union',
    'unsigned', 'void', 'volatile', '_Bool', '_Complex', '_Imaginary',
    '__const', '__const__', '__inline', '__inline__', '__restrict', '__restrict__',
    '__signed', '__signed__', '__volatile', '__volatile__', '__extension__',
})
_TAG_KEYWORDS = frozenset({'struct', 'union', 'enum'})
_ATTR_KEYWORDS = frozenset({
    '__attribute__', '__attribute', '__declspec', 'asm', '__asm', '__asm__',
})
_TYPEOF_KEYWORDS = frozenset({'typeof', '__typeof', '__typeof__'})


def enabled() -> bool:
    """Whether verified `context.h` trimming is active (default on; opt out with `DECOMP_TRIM_CONTEXT=off`)."""
    return os.environ.get('DECOMP_TRIM_CONTEXT', '').strip().lower() not in ('0', 'off', 'false', 'no')


def clear_cache() -> None:
    """Drop in-memory verification results (for tests)."""
    global _VERIFY_CACHE_BYTES
    with _VERIFY_LOCK:
        _VERIFY_CACHE.clear()
        _VERIFY_CACHE_BYTES = 0


def _store_verify(cache_key: tuple, value: str | None) -> None:
    global _VERIFY_CACHE_BYTES
    with _VERIFY_LOCK:
        old = _VERIFY_CACHE.pop(cache_key, None)
        if old is not None:
            _VERIFY_CACHE_BYTES -= len(old)
        _VERIFY_CACHE[cache_key] = value
        if value is not None:
            _VERIFY_CACHE_BYTES += len(value)
        while len(_VERIFY_CACHE) > 1 and (
            len(_VERIFY_CACHE) > _MAX_VERIFY_CACHE or _VERIFY_CACHE_BYTES > _MAX_VERIFY_CACHE_BYTES
        ):
            _, evicted = _VERIFY_CACHE.popitem(last=False)
            if evicted is not None:
                _VERIFY_CACHE_BYTES -= len(evicted)


def _matching_close(tokens: list[str], open_idx: int, open_ch: str, close_ch: str) -> int:
    depth = 0
    for idx in range(open_idx, len(tokens)):
        tok = tokens[idx]
        if tok == open_ch:
            depth += 1
        elif tok == close_ch:
            depth -= 1
            if depth == 0:
                return idx
    return -1


def _strip_attrs(tokens: list[str]) -> list[str] | None:
    """Remove `__attribute__((...))`, `__declspec(...)`, and `asm(...)`; normalize `typeof(...)` to a type keyword."""
    out: list[str] = []
    i = 0
    n = len(tokens)
    while i < n:
        tok = tokens[i]
        if tok in _ATTR_KEYWORDS:
            if i + 1 < n and tokens[i + 1] == '(':
                close = _matching_close(tokens, i + 1, '(', ')')
                if close < 0:
                    return None
                i = close + 1
                continue
        elif tok in _TYPEOF_KEYWORDS:
            if i + 1 < n and tokens[i + 1] == '(':
                close = _matching_close(tokens, i + 1, '(', ')')
                if close < 0:
                    return None
                out.append('int')
                i = close + 1
                continue
        out.append(tok)
        i += 1
    return out


def _is_ident(tok: str) -> bool:
    return bool(tok) and (tok[0].isalpha() or tok[0] == '_') and tok not in _C_KEYWORDS


def _last_declarator_ident(tokens: list[str], *, require_type_prefix: bool) -> str | None:
    """Find the declared identifier in a token slice with no top-level `(` or `[`."""
    if require_type_prefix and len(tokens) < 2:
        return None
    for idx in range(len(tokens) - 1, -1, -1):
        tok = tokens[idx]
        if _is_ident(tok):
            if idx > 0 and tokens[idx - 1] in _TAG_KEYWORDS:
                return None  # `extern struct Foo;` — tag name, not a declarator
            return tok
    return None


def _extract_declarator_name(tokens: list[str], *, is_first: bool, is_nested: bool = False) -> str | None:
    """Extract the declared identifier from one comma-separated declarator item, or None if ambiguous."""
    if not tokens:
        return None
    first_delim = -1
    for idx, tok in enumerate(tokens):
        if tok in ('(', '['):
            first_delim = idx
            break
    if first_delim < 0:
        return _last_declarator_ident(tokens, require_type_prefix=(is_first and not is_nested))

    if tokens[first_delim] == '[':
        before = tokens[:first_delim]
        return _last_declarator_ident(before, require_type_prefix=(is_first and not is_nested))

    # First delimiter is '('
    close = _matching_close(tokens, first_delim, '(', ')')
    if close < 0:
        return None
    before = tokens[:first_delim]
    inside = tokens[first_delim + 1:close]
    after = tokens[close + 1:]

    # Decide whether `(...)` is a parenthesized declarator (e.g. `(*g_cb)(int)`, `(func)(int)`, `int (g_x)`)
    # or a function parameter list (e.g. `void func_80012340(s32 a)`).
    if inside and inside[0] in ('*', '('):
        return _extract_declarator_name(inside, is_first=False, is_nested=True)
    if after and after[0] in ('(', '['):
        return _extract_declarator_name(inside, is_first=False, is_nested=True)
    if not any(_is_ident(tok) for tok in before) or (before and before[-1] == '*'):
        return _extract_declarator_name(inside, is_first=False, is_nested=True)
    return _last_declarator_ident(before, require_type_prefix=False)


def _parse_extern_names(stmt_text: str) -> frozenset[str] | None:
    """Return declared identifier(s) for a top-level `extern ...;` statement, or None when it must be kept."""
    cleaned = _COMMENT_RE.sub(' ', stmt_text)
    tokens = _DECL_TOKEN_RE.findall(cleaned)
    if not tokens:
        return None
    if tokens[0] == '__extension__':
        tokens = tokens[1:]
    if not tokens or tokens[0] != 'extern':
        return None
    tokens = tokens[1:]
    if not tokens or tokens[0][0] in ('"', "'"):
        return None  # `extern "C" ...`
    stripped = _strip_attrs(tokens)
    if not stripped:
        return None

    # Split by top-level `,` and reject `=` (definitions with initializers) at depth 0.
    items: list[list[str]] = []
    current: list[str] = []
    depth = 0
    for tok in stripped:
        if tok in ('(', '['):
            depth += 1
            current.append(tok)
        elif tok in (')', ']'):
            depth -= 1
            if depth < 0:
                return None
            current.append(tok)
        elif depth == 0 and tok == '=':
            return None
        elif depth == 0 and tok == ',':
            items.append(current)
            current = []
        else:
            current.append(tok)
    if depth != 0:
        return None
    items.append(current)

    names: set[str] = set()
    for idx, item in enumerate(items):
        name = _extract_declarator_name(item, is_first=(idx == 0))
        if not name:
            return None
        names.add(name)
    return frozenset(names) if names else None


def _consume_eol(text: str, pos: int) -> int:
    m = _TRAILING_EOL_RE.match(text, pos)
    return m.end() if m else pos


def trim_header(
    header: str,
    *,
    seed_texts: Iterable[str] = (),
    extra_identifiers: Iterable[str] = (),
    min_bytes: int = MIN_TRIM_BYTES,
    min_saved_bytes: int = MIN_SAVED_BYTES,
    min_saved_ratio: float = MIN_SAVED_RATIO,
) -> str:
    """Trim unreferenced top-level `extern` declarations from `header`.

    Returns the original `header` unchanged when it is smaller than `min_bytes` or when trimming
    does not save at least `min_saved_bytes` or `min_saved_ratio`.
    """
    header_len = len(header)
    if header_len < min_bytes:
        return header

    segments: list[tuple[bool, int, int, frozenset[str] | None]] = []  # (is_extern, start, end, names)
    defined_macros: set[str] = set()
    brace_depth = 0
    stmt_start = 0
    stmt_has_brace = False
    stmt_has_pp = False
    has_extern = False

    for m in _OUTER_RE.finditer(header):
        kind = m.lastgroup
        if kind in ('comment', 'string'):
            continue
        if kind == 'pp':
            dm = _DEFINE_RE.match(m.group())
            if dm:
                defined_macros.add(dm.group(1))
            if brace_depth == 0:
                prefix = header[stmt_start:m.start()]
                if not _COMMENT_RE.sub('', prefix).strip():
                    end = _consume_eol(header, m.end())
                    segments.append((False, stmt_start, end, None))
                    stmt_start = end
                    stmt_has_brace = False
                    stmt_has_pp = False
                else:
                    stmt_has_pp = True
            continue
        if kind == 'brace':
            ch = m.group()
            if ch == '{':
                if brace_depth == 0:
                    prefix = _COMMENT_RE.sub(' ', header[stmt_start:m.start()])
                    if _EXTERN_LINKAGE_RE.match(prefix):
                        end = _consume_eol(header, m.end())
                        segments.append((False, stmt_start, end, None))
                        stmt_start = end
                        stmt_has_brace = False
                        stmt_has_pp = False
                        continue
                brace_depth += 1
                stmt_has_brace = True
            else:
                if brace_depth > 0:
                    brace_depth -= 1
                if brace_depth == 0:
                    end = m.end()
                    segments.append((False, stmt_start, end, None))
                    stmt_start = end
                    stmt_has_brace = False
                    stmt_has_pp = False
            continue
        # kind == 'semi'
        if brace_depth != 0:
            continue
        end = _consume_eol(header, m.end())
        if stmt_has_brace or stmt_has_pp:
            segments.append((False, stmt_start, end, None))
        else:
            raw = header[stmt_start:m.start()]
            # Fast pre-check before stripping comments/tokenizing.
            if 'extern' in raw:
                sm = _SIMPLE_EXTERN_RE.match(raw) if '/' not in raw else None
                if sm and sm.group(1) not in _C_KEYWORDS:
                    segments.append((True, stmt_start, end, frozenset((sm.group(1),))))
                    has_extern = True
                elif _STARTS_EXTERN_RE.match(_COMMENT_RE.sub(' ', raw)):
                    names = _parse_extern_names(raw)
                    if names:
                        segments.append((True, stmt_start, end, names))
                        has_extern = True
                    else:
                        segments.append((False, stmt_start, end, None))
                else:
                    segments.append((False, stmt_start, end, None))
            else:
                segments.append((False, stmt_start, end, None))
        stmt_start = end
        stmt_has_brace = False
        stmt_has_pp = False

    if stmt_start < header_len:
        segments.append((False, stmt_start, header_len, None))

    if not has_extern:
        return header

    keep_identifiers: set[str] = {ident for ident in extra_identifiers if ident}
    for text in seed_texts:
        if text:
            keep_identifiers.update(_IDENT_RE.findall(text))
    for is_extern, start, end, _ in segments:
        if not is_extern:
            keep_identifiers.update(_IDENT_RE.findall(header[start:end]))

    kept_flags = [False] * len(segments)
    pending_externs: list[int] = []
    for idx, (is_extern, start, end, names) in enumerate(segments):
        if not is_extern or names is None or (names & defined_macros) or (names & keep_identifiers):
            kept_flags[idx] = True
        else:
            pending_externs.append(idx)

    # Transitive check: if a kept `extern` mentions another `extern` in an array bound / `sizeof(...)`,
    # pull that referenced `extern` in as well.
    if pending_externs:
        newly_kept = [
            idx for idx, (is_extern, start, end, _) in enumerate(segments)
            if is_extern and kept_flags[idx] and ('[' in header[start:end] or 'sizeof' in header[start:end])
        ]
        while newly_kept and pending_externs:
            added: set[str] = set()
            for idx in newly_kept:
                _, start, end, _ = segments[idx]
                added.update(_IDENT_RE.findall(header[start:end]))
            added -= keep_identifiers
            if not added:
                break
            keep_identifiers.update(added)
            next_newly_kept: list[int] = []
            still_pending: list[int] = []
            for idx in pending_externs:
                _, start, end, names = segments[idx]
                if names and (names & added):
                    kept_flags[idx] = True
                    if '[' in header[start:end] or 'sizeof' in header[start:end]:
                        next_newly_kept.append(idx)
                else:
                    still_pending.append(idx)
            newly_kept = next_newly_kept
            pending_externs = still_pending

    kept_len = sum(end - start for keep, (_, start, end, _) in zip(kept_flags, segments) if keep)
    saved = header_len - kept_len
    if saved <= 0 or (saved < min_saved_bytes and saved / header_len < min_saved_ratio):
        return header

    return ''.join(header[start:end] for keep, (_, start, end, _) in zip(kept_flags, segments) if keep)


def _objects_match(full_obj: bytes, trim_obj: bytes) -> bool:
    """True when two compiled objects are byte-identical (allowing only the random `decompnet-*` temp path in ELF `.strtab`)."""
    if full_obj == trim_obj:
        return True
    if not (full_obj.startswith(b'\x7fELF') and trim_obj.startswith(b'\x7fELF')):
        return False
    try:
        from elftools.common.exceptions import ELFError
        from elftools.elf.elffile import ELFFile
    except ImportError:
        return False
    try:
        ef = ELFFile(io.BytesIO(full_obj))
        et = ELFFile(io.BytesIO(trim_obj))
        for field in ('e_ident', 'e_type', 'e_machine', 'e_flags', 'e_entry'):
            if ef.header[field] != et.header[field]:
                return False
        s_full = list(ef.iter_sections())
        s_trim = list(et.iter_sections())
        if len(s_full) != len(s_trim):
            return False
        for sf, st in zip(s_full, s_trim):
            if (sf.name != st.name or sf['sh_type'] != st['sh_type']
                    or sf['sh_flags'] != st['sh_flags'] or sf['sh_size'] != st['sh_size']):
                return False
            df, dt = sf.data(), st.data()
            if df == dt:
                continue
            if sf.name != '.strtab':
                return False
            if _TEMP_WORKSPACE_RE.sub(b'decompnet-TMP', df) != _TEMP_WORKSPACE_RE.sub(b'decompnet-TMP', dt):
                return False
        return True
    except (ELFError, KeyError, ValueError):
        return False


def verified_header(
    invocation,
    header: str,
    *,
    project_id: int,
    fn_id: int,
    fn_name: str,
    best_source: str,
    asm: str = '',
    aliases: Iterable[str] = (),
    extra_texts: Iterable[str] = (),
    compile_fn=None,
) -> str:
    """Return a byte-identical verified trimmed `context.h`, or the original `header` on opt-out/fallback.

    Verification runs at most once per `(project_id, fn_id, sha256(header), sha256(best_source))`
    so repeated profile checks reuse the verified header without re-compiling.
    """
    if not enabled() or len(header) < MIN_TRIM_BYTES:
        return header
    source = (best_source or '').strip()
    if not source:
        return header

    header_sha = hashlib.sha256(header.encode('utf-8')).hexdigest()
    source_sha = hashlib.sha256(source.encode('utf-8')).hexdigest()
    cache_key = (project_id, fn_id, header_sha, source_sha)

    with _VERIFY_LOCK:
        if cache_key in _VERIFY_CACHE:
            _VERIFY_CACHE.move_to_end(cache_key)
            cached = _VERIFY_CACHE[cache_key]
            return cached if cached is not None else header

    trimmed = trim_header(
        header,
        seed_texts=(source, asm, *extra_texts),
        extra_identifiers=(fn_name, *aliases),
    )
    if trimmed == header:
        _store_verify(cache_key, None)
        return header

    if compile_fn is None:
        from .. import compiler
        compile_fn = compiler.compile_source

    verified = False
    try:
        full_res = compile_fn(invocation, header, source)
        if full_res.ok and full_res.obj is not None:
            trim_res = compile_fn(invocation, trimmed, source)
            verified = (
                trim_res.ok
                and trim_res.obj is not None
                and _objects_match(full_res.obj, trim_res.obj)
                and trim_res.language == full_res.language
            )
            if not verified:
                log.warning(
                    'context_trim: %s verification disagreed (trim_ok=%s, lang=%s/%s); keeping full context.h',
                    fn_name, trim_res.ok, full_res.language, trim_res.language,
                )
    except Exception as error:  # noqa: BLE001 - never break plan preparation on trim verification error
        log.debug('context_trim: %s verification failed (%s); keeping full context.h', fn_name, error)
        verified = False

    _store_verify(cache_key, trimmed if verified else None)

    if verified:
        log.debug(
            'context_trim: %s trimmed %d -> %d bytes (%.1f%% saved)',
            fn_name, len(header), len(trimmed), 100.0 * (len(header) - len(trimmed)) / len(header),
        )
        return trimmed
    return header
