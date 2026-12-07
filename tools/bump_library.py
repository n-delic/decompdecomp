#!/usr/bin/env python3
"""Move decompdecomp's pin of the decomp-repair library to its newest release tag (tools/pin_library.sh's step).

Agents used to tag the library and bump the pin by hand, racing each other for tag numbers (AGENTS.md, "Agents"). The
library now releases itself (its release workflow tags each batch of merged changes), and tools/pin_library.sh (run by hand;
the scheduled workflow stalled) calls this to rewrite the pin, then runs the tests and lands it through a pull request.

The pin is src/decompnet/repair_library.toml: the library is pure Rust since v0.6.717, and the app builds that source
(app/native_library.py). Its `version`, `ref` (the tag's commit), `url` and `sha256` move together. The Python package
pin in pyproject.toml stays at 0.6.716, the last release with a Python package: pointing it at a later tag fails
`uv lock` ("does not appear to be a Python project"), which is how the pin stalled at 0.6.716 while releases went on.

    bump_library.py             rewrite repair_library.toml to the newest tag when it is newer than the pin; print the version
    bump_library.py --check     only say whether a newer tag exists (exit 0 either way)

With GITHUB_OUTPUT set it also writes `version=` (empty when the pin is current) and `summary=` (what the release is,
from the tagged commit's subject) for the workflow's later steps.
"""
import hashlib
import os
import re
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = "RetroReversing/decomp-repair"
PIN_FILE = Path(__file__).resolve().parents[1] / "src" / "decompnet" / "repair_library.toml"
FIELD = re.compile(r'^(?P<key>version|ref|url|sha256) = "(?P<value>[^"]*)"$', re.M)
TAG = re.compile(r"refs/tags/v(\d+\.\d+\.\d+)(\^\{\})?$")
RELEASE_SUBJECT = re.compile(r"^Release decomprepair \S+: ")


def key(version):
    return tuple(int(part) for part in version.split("."))


def fields(text):
    return {m["key"]: m["value"] for m in FIELD.finditer(text)}


def pinned(text):
    """The release the pin names; a pin without `version` (set by hand from a commit) counts as older than any tag."""
    values = fields(text)
    if not all(values.get(k) for k in ("ref", "url", "sha256")):
        sys.exit("repair_library.toml has no complete [source] pin (ref, url, sha256)")
    return values.get("version") or "0.0.0"


def versions(ls_remote_output):
    """Every vX.Y.Z among `git ls-remote --tags` lines (other tags, annotated-tag `^{}` entries, are ignored)."""
    return {m[1] for line in ls_remote_output.splitlines()
            if (m := TAG.search(line.split("\t")[-1].strip())) and not m[2]}


def commits(ls_remote_output):
    """Each vX.Y.Z tag's commit: an annotated tag's peeled `^{}` line names the commit, so it wins over the tag object."""
    found, peeled = {}, {}
    for line in ls_remote_output.splitlines():
        sha, _, name = line.partition("\t")
        if m := TAG.search(name.strip()):
            (peeled if m[2] else found)[m[1]] = sha.strip()
    return found | peeled


def newest(ls_remote_output):
    found = versions(ls_remote_output)
    return max(found, key=key) if found else None


def archive_url(version):
    return f"https://github.com/{REPO}/archive/refs/tags/v{version}.tar.gz"


def commit_url(commit):
    return f"https://github.com/{REPO}/archive/{commit}.tar.gz"


def checksum(url, attempts=3, read=None):
    """The SHA-256 of `url`, read twice so a truncated or changing download is never pinned; None when they disagree."""
    def fetch(address):
        digest = hashlib.sha256()
        with urllib.request.urlopen(address, timeout=300) as reply:
            while chunk := reply.read(1 << 20):
                digest.update(chunk)
        return digest.hexdigest()
    read = read or fetch
    seen = []
    for _ in range(attempts):
        try:
            seen.append(read(url))
        except OSError:
            continue
        if len(seen) >= 2 and seen[-1] == seen[-2]:
            return seen[-1]
    return None


def downloadable(version, attempts=12, wait=10, fetch=None, sleep=time.sleep):
    """True once the tag's archive (the URL the pin installs from) downloads. The release workflow pushes the tag and
    only then creates the release, and codeload answered 404 for a tag that `git ls-remote` already listed (v0.5.642,
    8 seconds after its push), which failed the whole run at `uv lock`. Wait up to attempts*wait seconds; a tag that
    still isn't there is skipped this run and picked up by the next one."""
    def head(url):
        request = urllib.request.Request(url, method="HEAD")
        try:
            with urllib.request.urlopen(request, timeout=30) as reply:
                return reply.status
        except urllib.error.HTTPError as error:
            return error.code
        except OSError:
            return 0
    fetch = fetch or head
    for attempt in range(attempts):
        if fetch(archive_url(version)) == 200:
            return True
        if attempt + 1 < attempts:
            sleep(wait)
    return False


def pick(tags, current, ready=downloadable):
    """The newest tag above the pin whose archive downloads, or None: a tag that isn't ready yet is skipped, so one
    that is (an older, finished one) can still be pinned and the rest wait for the next run."""
    for version in sorted((v for v in versions(tags) if key(v) > key(current)), key=key, reverse=True):
        if ready(version):
            return version
        print(f"decomprepair {version} is tagged but its archive isn't downloadable yet; skipping it this run")
    return None


def rewrite(text, version, commit, sha256):
    """The pin moved to `version` (commit `commit`, archive checksum `sha256`); every other line stays."""
    new = {"version": version, "ref": commit, "url": commit_url(commit), "sha256": sha256}
    if "version" not in fields(text):
        text = re.sub(r'^(ref = ")', f'version = "{version}"\n\\1', text, count=1, flags=re.M)
    return FIELD.sub(lambda m: f'{m["key"]} = "{new[m["key"]]}"', text)


def summary(version):
    """The release's one-line description (its commit subject without the `Release decomprepair X:` prefix), or ''."""
    try:
        done = subprocess.run(["gh", "api", f"repos/{REPO}/commits/v{version}", "--jq", ".commit.message"],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return ""
    subject = done.stdout.strip().splitlines()[0] if done.returncode == 0 and done.stdout.strip() else ""
    return RELEASE_SUBJECT.sub("", subject)


def output(**values):
    if path := os.environ.get("GITHUB_OUTPUT"):
        with open(path, "a") as out:
            out.writelines(f"{k}={v}\n" for k, v in values.items())


def main(argv):
    text = PIN_FILE.read_text()
    current = pinned(text)
    tags = subprocess.run(["git", "ls-remote", "--tags", f"https://github.com/{REPO}", "refs/tags/v*"],
                          capture_output=True, text=True, check=True).stdout
    latest = newest(tags)
    if latest is None or key(latest) <= key(current):
        output(version="", summary="")
        print(f"decomprepair {current} is the newest release")
        return 0
    if "--check" not in argv:
        latest = pick(tags, current)
        if latest is None:
            output(version="", summary="")
            print(f"no tag newer than decomprepair {current} has a downloadable archive yet; the next run retries")
            return 0
    if "--check" in argv:
        print(f"decomprepair {latest} is newer than the pin {current}")
        return 0
    commit = commits(tags)[latest]
    sha256 = checksum(commit_url(commit))
    if sha256 is None:
        output(version="", summary="")
        print(f"decomprepair {latest}'s archive did not download the same twice; the next run retries")
        return 0
    PIN_FILE.write_text(rewrite(text, latest, commit, sha256))
    output(version=latest, summary=summary(latest).replace("\n", " "))
    print(f"pin: decomprepair {current} -> {latest}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
