"""Which matched functions each game offers as look-alikes, kept in memory between questions.

A brief and `find_similar` look for a function's code in every compatible game. Asked per function, that was three or
four reads of each of 300 project databases (~1,200 a call), none reusable for the next function: 8 minutes a call on
a busy computer, where even a one-row read waits its turn. What the search compares is small (a size and a
fingerprint per match: 200,000 in such a home), so each game's is read once, whole, and read again only when that
game's matches change. Nothing here is a verdict: names and sources are read from the donor when a hint is shown."""
import heapq
import threading
from array import array
from bisect import bisect_left, bisect_right
from collections import OrderedDict

KINDS = ('reuse_index', 'matched_evidence')  # the read_revisions of cross_game_index, and of functions' status and name
MAX_OPS = 8192  # decoded functions kept, about 1 KB each


class DonorIndex:
    def __init__(self):
        self._games = {}  # project id -> (revisions, {compiler: (sizes, function ids, fingerprint hashes)})
        self._ops = OrderedDict()  # (fingerprint hash, size, big endian) -> mnemonics
        self._lock = threading.Lock()

    def game(self, pid: int, revisions: tuple, rows):
        """A game's matches by compiler, sorted by size. `rows(sql, *args)` reads its database; `revisions` must have
        been read before (a change in between is then read again next time)."""
        kept = self._games.get(pid)
        if kept is not None and kept[0] == revisions:
            return kept[1]
        by_compiler = {}
        for row in rows("SELECT i.function_id,i.fingerprint,i.compiler,i.size FROM cross_game_index i JOIN main.functions f "
                        "ON f.id=i.function_id AND f.status='matched' WHERE i.project_id=?", pid):
            by_compiler.setdefault(row['compiler'], []).append((row['size'], row['function_id'], hash(row['fingerprint'])))
        value = {}
        for compiler, found in by_compiler.items():
            found.sort()
            value[compiler] = tuple(array('q', column) for column in zip(*found, strict=True))
        self._games[pid] = (revisions, value)
        return value

    @staticmethod
    def exact(game, compiler: str, fingerprint: str) -> list[int]:
        """The ids of the matches with this very code. By hash: the caller reads them back by fingerprint."""
        if compiler not in game:
            return []
        _, ids, prints = game[compiler]
        wanted = hash(fingerprint)
        return sorted(ids[i] for i, value in enumerate(prints) if value == wanted) if wanted in prints else []

    @staticmethod
    def near(game, compiler: str, fingerprint: str, size: int, low: int, high: int, limit: int) -> list[tuple]:
        """The matches closest in size, other than the same code: [(size difference, id, size, fingerprint hash)]."""
        if compiler not in game:
            return []
        sizes, ids, prints = game[compiler]
        same = hash(fingerprint)
        return heapq.nsmallest(limit, ((abs(sizes[i] - size), ids[i], sizes[i], prints[i])
                                       for i in range(bisect_left(sizes, low), bisect_right(sizes, high)) if prints[i] != same))

    def mnemonics(self, wanted: dict, big_endian: bool, read, decode) -> dict:
        """The instructions of each function: {(project id, function id): (size, fingerprint hash)} -> the same keys.

        The same code is decoded once, whichever game has it (a library is in most of them): of 400 candidates, few
        have to be read. `read(project id, function ids)` gives rows with function_id, target and vram."""
        known, missing = {}, {}
        with self._lock:
            for (pid, fid), (size, print_) in wanted.items():
                key = (print_, size, big_endian)
                if key in self._ops:
                    self._ops.move_to_end(key)
                    known[key] = self._ops[key]
                elif key not in missing:
                    missing[key] = (pid, fid)
        by_game = {}
        for key, (pid, fid) in missing.items():
            by_game.setdefault(pid, {})[fid] = key
        for pid, keys in by_game.items():
            for row in read(pid, list(keys)):
                if row['target']:
                    known[keys[row['function_id']]] = decode(row)
        with self._lock:
            for key in missing:
                if key in known:
                    self._ops[key] = known[key]
            while len(self._ops) > MAX_OPS:
                self._ops.popitem(last=False)
        return {who: known[(print_, size, big_endian)] for who, (size, print_) in wanted.items()
                if (print_, size, big_endian) in known}
