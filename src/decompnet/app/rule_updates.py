"""New JSON repair rules from the library's newest release, without waiting for the pin to move.

A rule is data: the engine reads it from a folder (`DECOMP_REPAIR_SHIPPED_RULES`), so only a change to the engine needs
the pin (repair_library.toml) and a build. A running app therefore downloads the newest release now and then and keeps,
for its pin, a "live" rules folder: the pin's rules plus the release's new and changed ones.

The pinned engine is the version check. It refuses a key, guard or pattern it does not know, so a rule that needs a newer
engine is left out (or stays as the pin has it) until the pin moves. What it cannot see is a change in how the engine
behaves with the same words; such a rule only proposes C that the judge then turns down.

`DECOMP_RULE_UPDATES=0` turns it off. Like app/native_library.py, this must not import decomprepair."""
import logging
import os
import re
import shutil
import tempfile
import time
import urllib.request
from pathlib import Path

from . import native_library

log = logging.getLogger("decompdecomp")

REFRESH_SECONDS = 1800
MARK = ".release"  # in a live folder: the release its rules were last taken from
KEEP_FOLDERS = 3
MAX_ARCHIVE = 100 << 20
_checked = 0.0


def enabled() -> bool:
    return os.environ.get("DECOMP_RULE_UPDATES", "").lower() not in ("0", "off", "false", "no")


def live_folder(pin: dict) -> Path:
    return native_library._rules_folder(pin).with_name(f"live-{pin['ref']}")


def _number(version: str) -> tuple:
    return tuple(int(part) for part in version.split("."))


def latest_release(repository: str, timeout: float = 15) -> str | None:
    """The newest release's version, from where GitHub's `releases/latest` leads (no git, no API rate limit)."""
    request = urllib.request.Request(f"https://github.com/{repository}/releases/latest", method="HEAD")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            found = re.search(r"/releases/tag/v(\d+\.\d+\.\d+)$", response.geturl())
    except (OSError, ValueError) as error:
        log.info("no look for new repair rules: %s", error)
        return None
    return found[1] if found else None


def download(repository: str, version: str, folder: Path) -> Path | None:
    """The release's `rules/` folder, downloaded and unpacked inside `folder`. A tag has no pinned checksum: it is trusted
    as the app's own updates are, over https from the pin's repository."""
    archive = folder / "release.tar.gz"
    url = f"https://github.com/{repository}/archive/refs/tags/v{version}.tar.gz"
    try:
        with urllib.request.urlopen(url, timeout=120) as response, open(archive, "wb") as out:
            while block := response.read(1 << 20):
                out.write(block)
                if out.tell() > MAX_ARCHIVE:
                    log.warning("the repair library release %s is implausibly large: not read", version)
                    return None
    except (OSError, ValueError) as error:
        log.info("downloading the repair rules of %s failed: %s", version, error)
        return None
    source = native_library._unpack(archive, folder / "source")
    return source / "rules" if source is not None and (source / "rules").is_dir() else None


def engine_check(library: Path):
    """`check(text) -> [what is wrong]` as the engine in `library` reads a rule, or None when it can't be asked."""
    from ..repairs import _library, _wire
    try:
        engine = _library.Library(library)
    except (OSError, AttributeError) as error:
        log.warning("new repair rules can't be checked: %s does not load (%s)", library, error)
        return None

    def check(text: str) -> list[str]:
        raw = engine.call(engine.dispatch_json, b"rules.problems", _wire.encode_args([text]))
        if raw is None:  # not JSON, or something the engine gave up on
            return ["the repair library can't read it"]
        return list(_wire.answer(raw))

    return check


def _write(path: Path, data: bytes) -> None:
    arriving = path.with_name(f"{path.name}.{os.getpid()}.tmp")
    arriving.write_bytes(data)
    os.replace(arriving, path)


def merge(pinned: Path, newer: Path, live: Path, version: str, check) -> dict:
    """Bring `live` up to `newer`'s rules that `check` accepts. A rule it refuses stays as `live` has it (the pin's, or an
    earlier release's); one withdrawn upstream goes, unless the pin ships it. Files change one at a time and whole, so a
    search reading the folder meanwhile is never handed half a rule."""
    if not live.is_dir():
        arriving = live.with_name(f"{live.name}.{os.getpid()}.tmp")
        shutil.rmtree(arriving, ignore_errors=True)
        shutil.copytree(pinned, arriving)
        os.replace(arriving, live)
    added, changed, refused = [], [], []
    names = set()
    for path in sorted(newer.glob("*.json")):
        names.add(path.name)
        data = path.read_bytes()
        target = live / path.name
        existed = target.is_file()
        if existed and target.read_bytes() == data:
            continue
        original = pinned / path.name
        if not (original.is_file() and original.read_bytes() == data):
            try:
                found = check(data.decode("utf-8"))
            except UnicodeDecodeError:
                found = ["it is not UTF-8"]
            if found:
                refused.append(path.stem)
                log.debug("repair rule %s of %s needs a newer library: %s", path.stem, version, "; ".join(found))
                continue
        _write(target, data)
        (changed if existed else added).append(path.stem)
    for path in live.glob("*.json"):
        if path.name not in names and not (pinned / path.name).is_file():
            path.unlink(missing_ok=True)
    _write(live / MARK, f"{version}\n".encode("ascii"))
    return {"version": version, "added": added, "changed": changed, "refused": refused}


def _prune(current: Path) -> None:
    others = sorted((folder for folder in current.parent.glob("live-*") if folder != current and folder.is_dir()),
                    key=lambda folder: folder.stat().st_mtime, reverse=True)
    for folder in others[KEEP_FOLDERS - 1:]:
        shutil.rmtree(folder, ignore_errors=True)


def refresh(pin: dict) -> dict | None:
    """Take the newest release's rules for `pin` when there is one that was not taken yet; what changed, or None."""
    pinned = native_library._rules_folder(pin)
    library = native_library._repair_library_cache(pin) / native_library._rust_lib_name()
    if not (pinned.is_dir() and library.is_file()):
        return None  # the pin's own library isn't built (yet), so nothing could check or run a newer rule
    repository = pin.get("repository") or "RetroReversing/decomp-repair"
    version = latest_release(repository)
    live = live_folder(pin)
    try:
        taken = (live / MARK).read_text(encoding="ascii").strip()
    except OSError:
        taken = pin.get("version") or "0.0.0"
    if version is None or _number(version) <= _number(taken):
        return None
    with native_library._build_lock(pinned.parent, wait=False) as held, tempfile.TemporaryDirectory() as scratch:
        if not held:  # another app is writing these folders: it is taken at the next look
            return None
        newer = download(repository, version, Path(scratch))
        check = engine_check(library) if newer is not None else None
        if check is None:
            return None
        report = merge(pinned, newer, live, version, check)
        _prune(live)
    native_library.use_shipped_rules()
    log.info("repair rules of %s: %d new, %d changed, %d that need a newer library pin", version, len(report["added"]),
             len(report["changed"]), len(report["refused"]))
    return report


def maybe_refresh() -> None:
    """`refresh` at most every `REFRESH_SECONDS`, for the background thread: it never stops the app."""
    global _checked
    now = time.monotonic()
    if not enabled() or (_checked and now - _checked < REFRESH_SECONDS):
        return
    _checked = now
    try:
        pin = native_library.repair_library_pin()
        if pin is not None:
            refresh(pin)
    except Exception:  # newer rules are an extra: the app keeps the pin's
        log.exception("looking for new repair rules stopped")
