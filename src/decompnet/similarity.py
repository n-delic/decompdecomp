"""Find functions that look alike: same instructions in a similar order.

Copy-pasted code, shared inlined helpers and template instantiations compile to look-alikes. A matched look-alike is the best starting point there is: its C often needs only
small changes. Comparison is on mnemonic sequences (operands differ between copies), pre-filtered by length
and instruction mix so that ranking a whole game stays fast.
"""

from __future__ import annotations

import math
import weakref
from collections import Counter
from difflib import SequenceMatcher

from . import rust_similarity

MAX_OPS = 800  # compare at most this many instructions of very large functions


def mips_mnemonics(code: bytes, big_endian: bool = True, vram: int = 0, cpu: str = "") -> list[str]:
    """A MIPS function's instructions by name (operands differ between copies of the same code). `cpu`: the
    console's processor variant (Console.cpu_variant): read as plain MIPS, a PSP's vadd, vsub and vdiv would all be
    daddi, and unlike code would look alike."""
    import rabbitizer

    from .arch import mips

    category = mips.rabbitizer_category(cpu)
    order = "big" if big_endian else "little"
    out = []
    for i in range(0, len(code) - 3, 4):
        word = int.from_bytes(code[i:i + 4], order)
        out.append(rabbitizer.Instruction(word, vram + i, category).getOpcodeName())
    return out


def mnemonics(lines: list[str]) -> list[str]:
    """Mnemonics from formatted instructions ("lwz r3, 0x10(r31)" -> "lwz")."""
    return [l.split(None, 1)[0].lower() for l in lines if l.strip()]


def _cosine(a: Counter, b: Counter) -> float:
    dot = sum(v * b.get(k, 0) for k, v in a.items())
    na = math.sqrt(sum(v * v for v in a.values()))
    nb = math.sqrt(sum(v * v for v in b.values()))
    return dot / (na * nb) if na and nb else 0.0


def score(a: list[str], b: list[str]) -> float:
    """0..1, 1 = the same instruction sequence."""
    if not a or not b:
        return 0.0
    return SequenceMatcher(None, a[:MAX_OPS], b[:MAX_OPS], autojunk=False).ratio()


def rank(target: list[str], candidates: dict[str, list[str]], top: int = 5, floor: float = 0.6) -> list[tuple[str, float]]:
    """The `top` candidates most similar to `target`, best first, at least `floor` similar."""
    if len(target) < 4:  # tiny functions all look alike
        return []
    if len(candidates) >= 8 and rust_similarity.available():
        ranked = rust_similarity.rank(target, list(candidates.items()), top, floor)
        if ranked is not None:
            return ranked
    th = Counter(target)
    rough = []
    for name, ops in candidates.items():
        if not ops or not (0.6 <= len(ops) / len(target) <= 1 / 0.6):
            continue
        c = _cosine(th, Counter(ops))
        if c >= floor:
            rough.append((c, name))
    rough.sort(reverse=True)
    exact = [(name, score(target, candidates[name])) for _, name in rough[:150]]
    exact = [(n, s) for n, s in exact if s >= floor]
    exact.sort(key=lambda x: -x[1])
    return exact[:top]


# ------------------------------------------------------------------ a library-wide shortlist by content

SHINGLE = 4  # instructions per shingle: long enough that unrelated code rarely shares many
COMMON_SHINGLE = 4000  # a shingle in more functions than this (a nop run, a prologue) says nothing about likeness


def mips_shape(code: bytes, big_endian: bool = True) -> tuple[int, ...]:
    """A MIPS function's instructions as opcode classes, without operands: the same comparison as
    `mips_mnemonics` (an opcode, a SPECIAL function, a REGIMM or coprocessor sub-opcode), read straight from the
    words. Disassembling every matched function of every game took longer than a pass's budget; this reads 30,000
    of them in a second."""
    import struct
    n = min(len(code) // 4, MAX_OPS)
    out = []
    for w in struct.unpack(('>' if big_endian else '<') + 'I' * n, code[:n * 4]):
        op = w >> 26
        if w == 0:
            out.append(300)  # nop
        elif op == 0:
            out.append(64 + (w & 63))
        elif op == 1:
            out.append(128 + ((w >> 16) & 31))
        elif 16 <= op <= 19:
            out.append(160 + (op - 16) * 32 + ((w >> 21) & 31))
        else:
            out.append(op)
    return tuple(out)


def shingles(shape) -> set:
    return {hash(shape[i:i + SHINGLE]) for i in range(len(shape) - SHINGLE + 1)}


_ADD_BUFFER_LIMIT = 2048


class ShingleIndex:
    """Every matched function of the library, findable by what its code looks like rather than by its size.

    The similar-code pass took the 400 donors nearest in byte size and ranked those: with tens of thousands of
    matched functions across a user's games, the donor most like an open function was usually not among them
    (in a sample of 6,000 open N64 functions, 5,500 projected to have a 90%-similar matched donor elsewhere, 15%
    of them ever tried). Shared shingles of four instructions find it whatever its size or id."""

    def __init__(self):
        self.shapes: dict = {}
        self.counts: dict = {}
        self.postings: dict = {}
        self._rust: tuple[int, int] | None = rust_similarity.create_index()
        self._slot_to_key: list = []
        self._key_to_slot: dict = {}
        self._pending: list[tuple[int, list[int]]] = []
        if self._rust is not None:
            epoch, index_id = self._rust
            weakref.finalize(self, rust_similarity.drop_index, epoch, index_id)

    def _slot(self, key) -> int | None:
        if key in self._key_to_slot:
            return None
        slot = len(self._slot_to_key)
        self._slot_to_key.append(key)
        self._key_to_slot[key] = slot
        return slot

    def _flush(self) -> None:
        if self._rust is None or not self._pending:
            return
        epoch, index_id = self._rust
        batch = self._pending
        self._pending = []
        rust_similarity.add_batch(epoch, index_id, batch)

    def add(self, key, shape) -> None:
        if self._rust is not None:
            slot = self._slot(key)
            if slot is None:
                return
            self._pending.append((slot, list(shape)))
            if len(self._pending) >= _ADD_BUFFER_LIMIT:
                self._flush()
            return
        if key in self.shapes:
            return
        self.shapes[key] = shape
        found = shingles(shape)
        self.counts[key] = len(found)
        for g in found:
            self.postings.setdefault(g, []).append(key)

    def add_batch(self, items) -> None:
        if self._rust is not None:
            self._flush()
            batch: list[tuple[int, list[int]]] = []
            for key, shape in items:
                slot = self._slot(key)
                if slot is not None:
                    batch.append((slot, list(shape)))
            if batch:
                epoch, index_id = self._rust
                rust_similarity.add_batch(epoch, index_id, batch)
            return
        for key, shape in items:
            self.add(key, shape)

    def add_mips_batch(self, items, big_endian: bool = True) -> None:
        if self._rust is not None:
            self._flush()
            batch: list[tuple[int, str]] = []
            max_bytes = MAX_OPS * 4
            for key, code in items:
                if not code:
                    continue
                slot = self._slot(key)
                if slot is not None:
                    batch.append((slot, bytes(code[:max_bytes]).hex()))
            if batch:
                epoch, index_id = self._rust
                rust_similarity.add_mips_batch(epoch, index_id, big_endian, batch)
            return
        for key, code in items:
            if code:
                self.add(key, mips_shape(code, big_endian))

    def estimate(self, shape) -> float:
        """How alike the closest indexed function is by shared shingles alone (0..1): cheap enough to order a
        whole game by, never a verdict."""
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            scores = rust_similarity.estimate_batch(epoch, index_id, [list(shape)])
            if scores is not None:
                return scores[0]
        mine = shingles(shape)
        if not mine:
            return 0.0
        counts: dict = {}
        for g in mine:
            post = self.postings.get(g)
            if post and len(post) <= COMMON_SHINGLE:
                for key in post:
                    counts[key] = counts.get(key, 0) + 1
        return max((c / max(len(mine), self.counts[k]) for k, c in counts.items()), default=0.0)

    def estimate_batch(self, shapes) -> list[float]:
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            scores = rust_similarity.estimate_batch(epoch, index_id, [list(s) for s in shapes])
            if scores is not None:
                return scores
        return [self.estimate(s) for s in shapes]

    def estimate_mips_batch(self, codes, big_endian: bool = True) -> list[float]:
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            max_bytes = MAX_OPS * 4
            hex_codes = [bytes(c[:max_bytes]).hex() if c else "" for c in codes]
            scores = rust_similarity.estimate_mips_batch(epoch, index_id, big_endian, hex_codes)
            if scores is not None:
                return scores
        return [self.estimate(mips_shape(c, big_endian)) for c in codes]

    def _eligible_slots(self, eligible, eligible_keys) -> tuple[list[int] | None, bool]:
        if eligible_keys is not None:
            slots = [self._key_to_slot[k] for k in eligible_keys if k in self._key_to_slot]
            return slots, False
        if eligible is not None:
            return None, True
        return None, False

    def query(self, shape, top: int = 48, *, ratio: float = .75, eligible=None, eligible_keys=None) -> list:
        """The `top` keys sharing the most shingles with `shape`, best first, sized within `ratio` of it."""
        if len(shape) < SHINGLE:
            return []
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            slots, filter_in_python = self._eligible_slots(eligible, eligible_keys)
            if slots is not None and not slots:
                return []
            ask_top = len(self._slot_to_key) if filter_in_python else top
            found = rust_similarity.query(epoch, index_id, list(shape), ask_top, ratio, eligible=slots)
            if found is not None:
                keys = [self._slot_to_key[slot] for slot in found]
                if filter_in_python:
                    keys = [k for k in keys if eligible(k)][:top]
                return keys
        counts: dict = {}
        for g in shingles(shape):
            post = self.postings.get(g)
            if post and len(post) <= COMMON_SHINGLE:
                for key in post:
                    counts[key] = counts.get(key, 0) + 1
        n = len(shape)
        if eligible_keys is not None and eligible is None:
            eligible = eligible_keys.__contains__
        ranked = sorted(((c, k) for k, c in counts.items()
                         if (ratio <= 0 or ratio <= len(self.shapes[k]) / n <= 1 / ratio) and (eligible is None or eligible(k))),
                        key=lambda item: -item[0])
        return [k for _, k in ranked[:top]]

    def query_mips(self, code: bytes, big_endian: bool = True, top: int = 48, *, ratio: float = .75,
                   eligible=None, eligible_keys=None) -> list:
        if not code or len(code) < SHINGLE * 4:
            return []
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            slots, filter_in_python = self._eligible_slots(eligible, eligible_keys)
            if slots is not None and not slots:
                return []
            ask_top = len(self._slot_to_key) if filter_in_python else top
            hex_code = bytes(code[:MAX_OPS * 4]).hex()
            found = rust_similarity.query_mips(epoch, index_id, hex_code, big_endian, ask_top, ratio, eligible=slots)
            if found is not None:
                keys = [self._slot_to_key[slot] for slot in found]
                if filter_in_python:
                    keys = [k for k in keys if eligible(k)][:top]
                return keys
        return self.query(mips_shape(code, big_endian), top, ratio=ratio, eligible=eligible, eligible_keys=eligible_keys)

    def query_mips_scores(self, code: bytes, big_endian: bool = True, top: int = 48, *, ratio: float = .75,
                          eligible=None, eligible_keys=None) -> list[tuple]:
        if not code or len(code) < SHINGLE * 4:
            return []
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            slots, filter_in_python = self._eligible_slots(eligible, eligible_keys)
            if slots is not None and not slots:
                return []
            if not filter_in_python:
                hex_code = bytes(code[:MAX_OPS * 4]).hex()
                hits = rust_similarity.query_mips(
                    epoch, index_id, hex_code, big_endian, top, ratio, eligible=slots, with_scores=True
                )
                if hits is not None:
                    return [(self._slot_to_key[slot], float(s)) for slot, s in hits]
        shape = mips_shape(code, big_endian)
        found = self.query(shape, top, ratio=ratio, eligible=eligible, eligible_keys=eligible_keys)
        return [(k, score(list(shape), list(self.shapes[k]))) for k in found]

    def best(self, shape, candidates: int = 6, **kwargs) -> float:
        """How alike the closest indexed function is (0..1, `score`'s scale), from the shingle shortlist."""
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            ratio = kwargs.get("ratio", .75)
            eligible = kwargs.get("eligible")
            eligible_keys = kwargs.get("eligible_keys")
            slots, filter_in_python = self._eligible_slots(eligible, eligible_keys)
            if slots is not None and not slots:
                return 0.0
            if not filter_in_python:
                val = rust_similarity.best(epoch, index_id, list(shape), candidates, ratio, eligible=slots)
                if val is not None:
                    return val
        found = self.query(shape, candidates, **kwargs)
        return max((score(list(shape), list(self.shapes[k])) for k in found), default=0.0)

    def best_mips(self, code: bytes, big_endian: bool = True, candidates: int = 6, **kwargs) -> float:
        if not code or len(code) < SHINGLE * 4:
            return 0.0
        if self._rust is not None:
            self._flush()
            epoch, index_id = self._rust
            ratio = kwargs.get("ratio", .75)
            eligible = kwargs.get("eligible")
            eligible_keys = kwargs.get("eligible_keys")
            slots, filter_in_python = self._eligible_slots(eligible, eligible_keys)
            if slots is not None and not slots:
                return 0.0
            if not filter_in_python:
                hex_code = bytes(code[:MAX_OPS * 4]).hex()
                val = rust_similarity.best_mips(epoch, index_id, hex_code, big_endian, candidates, ratio, eligible=slots)
                if val is not None:
                    return val
        return self.best(mips_shape(code, big_endian), candidates, **kwargs)
