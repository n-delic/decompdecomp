"""The recorded matching evidence most likely to apply to one function: the brief's "Recorded evidence" section.

docs/learnings holds two thousand entries, and agents only reached them through search_learnings, by a symptom they
had to put into words, when guide("near-match") told them to; the cited paths named files no tool opens. The brief now
names the few entries that fit the function itself, ranked by what is known about it before anyone writes C:

1. **Its compiler.** An entry's `compiler:` line is free text ("KMC GCC 2.7.2", "sn-n64-281 -G0 -mips3"), read as a
   vendor and a version (`family`). The same compiler counts fully, another build of the same GCC (KMC's and SN's
   2.7.2) or another version of the vendor's partly, and an entry for another compiler not at all: IDO's evidence
   misleads a GCC function. An entry naming no compiler we know counts a little. A different `-O` level halves it.
2. **What its code is made of.** Instructions the function uses that an entry names (`trunc.w.s`, `dsra32`), each
   weighted by how rare it is among the entries, and the processor's shapes (`Arch.learning_tags`: a loop, a jump
   table, u8 fields, a word-by-word copy) matched to the words entries use for them.
3. **What its last diff shows.** When a compile of the function was judged in this process, the kind of difference
   (permuter_focus.classify: registers, scheduling, the stack frame, a constant, control flow, a call) is the
   strongest sign of which evidence applies, as it is the symptom search_learnings would be asked about.

Rarer signals count more (an inverse document frequency over the entries), the title counts more than the body, and
an entry needs two signals besides its compiler to be shown. The entries are read once a process and again when a file changes.
Like search_learnings, this needs the checkout's docs/ (learnings_search.repository): an installed copy shows nothing."""
import math
import re
import threading
from pathlib import Path

from . import learnings_search

SHOWN = 3
MIN_SCORE = 6.0  # below it the match is the compiler and a common word or two: not worth the brief's space
EXCERPT = 260
TITLE = 3  # a signal in the title counts this many times one in the body

DIFF_TERMS = {  # permuter_focus.classify's kinds, in the words the entries use (learnings.py SYNONYMS)
    "register": ["register swap", "swapped register", "allocation", "allocat", "priority", "live range", "greg", "lreg"],
    "scheduling": ["schedul", "sched1", "sched2", "reorg", "delay slot", "too early", "instruction order"],
    "stack": ["stack frame", "frame size", "frame layout", "stack slot", "spill"],
    "constant": ["hoist", "constant", "literal", "lui"],
    "control": ["branch", "inverted", "goto", "delay slot", "basic block"],
    "call": ["argument", "prototype", "call site", "callee"],
}
DIFF_WEIGHT = 2.5
MNEMONIC_CAP = 6  # notable instructions, the rarest among the entries first, at most this many counted
RARE = 50  # without a processor reader: an instruction named by at most one entry in this many (or two)
PLAIN = re.compile(r"[a-z0-9_]+")
CODE = re.compile(r"`([^`\n]{1,60})`")
TOKEN = re.compile(r"[a-z][a-z0-9]*(?:\.[a-z0-9]+)*")
# Mnemonics that are also English or C words: counted only when an entry writes them as code (`or`, `move`).
ENGLISH = {"or", "and", "not", "nor", "b", "j", "li", "la", "move", "add", "sub", "abs", "neg", "div", "break", "nop",
           "sync", "call", "ret", "push", "pop", "cmp", "test", "inc", "dec", "mul", "and.", "lea", "int", "loop", "load",
           "store", "set", "in", "out", "mov", "jump", "neg", "sll"}

_LOCK = threading.Lock()
_INDEX = {"key": None, "index": None}


# ---------------------------------------------------------------- compilers
VENDORS = (  # (pattern, vendor), first match wins
    (r"agbcc", "agbcc"),
    (r"kmc", "kmc"),
    (r"\bido\b|ido-|ido\d", "ido"),
    (r"ee-gcc|\bee gcc|r5900", "ee-gcc"),
    (r"mwcc|mwcps2|codewarrior|metrowerks", "mwcc"),
    (r"pspsnc|\bsnc\b", "snc"),
    (r"msvc|visual c|\bcl\.exe", "msvc"),
    (r"\bsn\b|sn-|sn64|sn systems|psy-?q", "sn"),
    (r"psx|cdk", "psx-gcc"),
    (r"gcc", "gcc"),
)
GCC_CORE = {"kmc", "sn", "psx-gcc", "gcc"}  # one GCC underneath: its 2.7.2 behaves the same across these builds


def family(text):
    """(vendor, version, optimisation) of a compiler as an entry or a profile writes it; any may be None."""
    low = " ".join(str(text or "").lower().split())
    vendor = next((name for pattern, name in VENDORS if re.search(pattern, low)), None)
    version = None
    if found := re.search(r"(\d)\.(\d{1,2})(?:\.(\d{1,2}))?", low):
        version = ".".join(part for part in found.groups() if part)
    elif found := re.search(r"(?<![\d.])([2-9])([0-9])([0-9])(?![\d.])", low):  # sn-n64-281
        version = ".".join(found.groups())
    level = re.search(r"(?<![\w-])-o([0-3s])\b", low)
    optimisation = "O" + level[1] if level else ("O0" if re.search(r"(?<![\w-])-g\b", low) else None)
    return vendor, version, optimisation


def compatibility(own, entry):
    """How much an entry recorded under compiler `entry` says about a function built by `own` (families), 0-1."""
    (vendor, version, level), (their_vendor, their_version, their_level) = own, entry
    if vendor is None or their_vendor is None:
        weight = 0.3
    elif vendor == their_vendor:
        weight = 1.0 if not version or not their_version or version == their_version else 0.4
    elif vendor in GCC_CORE and their_vendor in GCC_CORE:
        weight = 0.6 if version and version == their_version else 0.3
    else:
        return 0.0
    if level and their_level and level != their_level:
        weight *= 0.5
    return weight


# ---------------------------------------------------------------- the entries
class Index:
    """Every entry, read once, with what scoring asks of it."""

    def __init__(self, root):
        self.root = Path(root)
        module = learnings_search._module(self.root)
        self.entries = []
        for path in module.entries(self.root):
            try:
                meta, body = module.parse(path)
            except ValueError:
                continue
            title = meta.get("title", path.stem)
            low_title, low_body = title.lower(), body.lower()
            code = {t for snippet in CODE.findall(body + " " + title) for t in TOKEN.findall(snippet.lower())}
            words = set(TOKEN.findall(low_title + " " + low_body))
            self.entries.append({
                "where": str(path.relative_to(self.root)), "name": path.stem, "title": title, "body": body,
                "kind": meta.get("kind", path.parent.name), "evidence": meta.get("evidence", "?"),
                "compiler": meta.get("compiler", "?"), "family": family(meta.get("compiler")),
                "low_title": low_title, "low_body": low_body,
                "title_words": set(PLAIN.findall(low_title)), "body_words": set(PLAIN.findall(low_body)),
                "mnemonics": {t for t in words if t not in ENGLISH} | code,
            })
        self.module = module
        self._terms = {}
        frequency = {}
        for entry in self.entries:
            for token in entry["mnemonics"]:
                frequency[token] = frequency.get(token, 0) + 1
        self.frequency = frequency

    def hits(self, terms):
        """{entry index: (in title, in body)} for entries holding any of `terms`, cached by the terms."""
        key = tuple(terms)
        with _LOCK:
            if key in self._terms:
                return self._terms[key]
        found = {}
        for index, entry in enumerate(self.entries):
            in_title = any(_has(term, entry["low_title"], entry["title_words"]) for term in terms)
            in_body = in_title or any(_has(term, entry["low_body"], entry["body_words"]) for term in terms)
            if in_body:
                found[index] = in_title
        with _LOCK:
            self._terms[key] = found
        return found

    def weight(self, terms):
        """A shape's weight: rarer among the entries counts more."""
        n = len(self.hits(terms))
        return math.log((len(self.entries) + 1) / (n + 1)) if n else 0.0


def _has(term, text, words):
    """A plain word as a whole word (in the text's word set), anything else ("for (", "mul.s") as a substring."""
    return term in words if PLAIN.fullmatch(term) else term in text


def index(root=None):
    """The entries of the checkout the app runs from (or `root`), read again when any file changed; None without them."""
    root = Path(root) if root else learnings_search.repository()
    if root is None:
        return None
    folder = root / "docs" / "learnings"
    try:
        key = (str(root),) + tuple((p.name, p.stat().st_mtime_ns, len(list(p.iterdir())))
                                   for p in sorted(folder.iterdir()) if p.is_dir())
    except OSError:
        return None
    with _LOCK:
        if _INDEX["key"] == key:
            return _INDEX["index"]
    built = Index(root)
    with _LOCK:
        _INDEX.update(key=key, index=built)
    return built


# ---------------------------------------------------------------- one function
def mnemonics_of(asm):
    """The instruction names a disassembly uses (splat/spimdisasm or objdump-like lines)."""
    found = set()
    for line in (asm or "").splitlines():
        line = re.sub(r"/\*.*?\*/", " ", line).strip().lower()
        if not line or line.endswith(":") or line.startswith((".", "glabel", "endlabel", "dlabel", "#", ";")):
            continue
        token = TOKEN.match(line)
        if token:
            found.add(token[0])
    return found


def rank(idx, compiler, asm="", shapes=None, diff_kind=None, top=SHOWN):
    """[{entry, score, why}] best first: the entries most likely to apply to a function built by `compiler`, whose
    disassembly is `asm`, with the processor's `shapes` ({label: terms}) and its last diff's kind."""
    if idx is None or not idx.entries:
        return []
    own = family(compiler)
    signals = []  # (label, terms, weight)
    if shapes is None:  # no reader for this processor: the instructions entries name, only the rarest of them
        most = max(2, len(idx.entries) // RARE)
        shapes = {f"`{t}`": [t] for t in mnemonics_of(asm) if 0 < idx.frequency.get(t, 0) <= most}
    instructions = sorted(((label, terms, idx.weight(terms)) for label, terms in shapes.items() if label.startswith("`")),
                          key=lambda item: -item[2])[:MNEMONIC_CAP]
    for label, terms, weight in [*((k, v, idx.weight(v)) for k, v in shapes.items() if not k.startswith("`")),
                                 *instructions]:
        if weight:
            signals.append((label, list(terms), weight))
    if diff_kind in DIFF_TERMS:
        terms = DIFF_TERMS[diff_kind]
        signals.append((f"your last diff: {diff_kind}", terms, DIFF_WEIGHT * max(1.0, idx.weight(terms))))
    scored = []
    hits = [(label, idx.hits(terms), weight) for label, terms, weight in signals]
    for number, entry in enumerate(idx.entries):
        fit = compatibility(own, entry["family"])
        if not fit:
            continue
        score, why = 0.0, []
        for label, found, weight in hits:
            if number in found:
                score += weight * (TITLE if found[number] else 1)
                why.append(label)
        if len(why) < 2:
            continue  # one shape alone is a coincidence, however rare the word or prominent its place
        used = [label for label in why if label.startswith("`")]
        why = [label for label in why if not label.startswith("`")] + (["uses " + ", ".join(used)] if used else [])
        if entry["evidence"] in ("verified", "controlled"):
            score *= 1.15
        score *= fit
        if score >= MIN_SCORE:
            scored.append({"entry": entry, "score": score, "why": why})
    scored.sort(key=lambda hit: (-hit["score"], hit["entry"]["where"]))
    return scored[:top]


FIX = re.compile(r"->|→|\bexact\b|\bmatch(?:es|ed)?\b|\bscored?\b|\binstead of\b|\bwritten as\b|\bmakes?\b|\bneeds?\b", re.I)


def excerpt(idx, hit):
    """The entry's paragraph that most likely says what to change, shortened: the one with the most signs of a
    change and its result, skipping the template's headings ("The source change, and the measured result ...:")."""
    best, best_score = "", 0
    for paragraph in re.split(r"\n\s*\n", hit["entry"]["body"]):
        flat = " ".join(paragraph.split()).lstrip("-*# ").strip()
        if not flat or flat.startswith(("```", "|")) or (flat.endswith(":") and len(flat) < 160):
            continue
        flat = re.sub(r"^(?:The source change[^:]{0,80}|What the function[^:]{0,80}|Failed experiments[^:]{0,60}):\s*",
                      "", flat)
        score = len(FIX.findall(flat)) + (1 if idx.module.FIX_VERBS.search(flat) else 0)
        if score > best_score:
            best, best_score = flat, score
    text = best
    if len(text) > EXCERPT:
        cut = text.rfind(". ", 0, EXCERPT)
        text = text[:cut + 1] if cut > EXCERPT // 2 else text[:EXCERPT].rstrip() + "..."
    return text


def lines(compiler, asm="", shapes=None, diff_kind=None, root=None, top=SHOWN):
    """The brief's section: a heading and a few lines per entry, or [] when nothing fits well enough."""
    idx = index(root)
    hits = rank(idx, compiler, asm, shapes, diff_kind, top)
    if not hits:
        return []
    out = ["", "### Recorded evidence that may apply (advisory; search_learnings(\"<symptom or entry name>\") for more)"]
    for hit in hits:
        entry = hit["entry"]
        out.append(f"- {entry['title']}  [{entry['evidence']}, {entry['compiler']}; entry {entry['name']}]")
        if hit["why"]:
            out.append(f"  why it may fit: {'; '.join(hit['why'])}")
        if text := excerpt(idx, hit):
            out.append(f"  {text}")
    return out


def entry_text(name, root=None, limit=6000):
    """One entry in full, by its file name (the brief's `entry ...`), or None when there is no such entry."""
    idx = index(root)
    name = str(name or "").strip().removesuffix(".md").rsplit("/", 1)[-1]
    if idx is None or not PLAIN.fullmatch(name.replace("-", "_")):
        return None
    for entry in idx.entries:
        if entry["name"] == name:
            text = (f"{entry['title']}  [{entry['evidence']}, {entry['compiler']}]\n{entry['where']}\n\n"
                    + entry["body"].strip())
            return text if len(text) <= limit else text[:limit].rstrip() + "\n... (shortened)"
    return None
