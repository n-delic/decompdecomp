#!/usr/bin/env python3
"""Prune local branches, stale worktrees and stale sibling clones whose work is merged.

Usage: tools/prune_local.py [--yes] [CHECKOUT ...]

Each CHECKOUT is a git checkout (default: this repository, plus every clone of
decomp-repair found beside it). Dry run unless --yes.

A branch is merged when GitHub has a merged pull request whose last head commit is
the branch's tip, or when the tip is already in origin/<default>. Squash merges
make `git branch --merged` useless, hence the pull request check.

- Local branches: deleted when merged, not checked out anywhere.
- Worktrees: removed when clean (no changes, no untracked files) and on a merged
  branch (or detached at a commit in origin/<default>). Missing folders are pruned.
- Sibling clones (folders beside the checkout cloned from the same GitHub repo, like
  decomp-repair-forkA): deleted with the same test, and also only with no stash and
  no local branch holding unmerged commits.
The primary checkout itself is never removed.
"""
import argparse
import json
import shutil
import subprocess
import sys
from pathlib import Path


def git(d, *a, check=True):
    r = subprocess.run(["git", "-C", str(d), *a], capture_output=True, text=True)
    if check and r.returncode:
        raise RuntimeError(r.stderr.strip())
    return r.stdout.strip()

def slug(d):
    url = git(d, "remote", "get-url", "origin", check=False)
    if "github.com" not in url:
        return None
    return url.split("github.com")[1].lstrip(":/").removesuffix(".git").lower()

_prs = {}
def merged_heads(repo):
    """branch name -> set of head commits of its merged pull requests."""
    if repo not in _prs:
        out = subprocess.run(["gh", "pr", "list", "-R", repo, "--state", "merged", "--limit", "10000",
                              "--json", "headRefName,headRefOid"], capture_output=True, text=True, check=True).stdout
        m = {}
        for p in json.loads(out):
            m.setdefault(p["headRefName"], set()).add(p["headRefOid"])
        _prs[repo] = m
    return _prs[repo]

def default_ref(d):
    ref = git(d, "symbolic-ref", "--short", "refs/remotes/origin/HEAD", check=False)
    return ref or "origin/main"

def is_merged(d, repo, branch, tip, base):
    if tip in merged_heads(repo).get(branch, ()):
        return True
    return subprocess.run(["git", "-C", str(d), "merge-base", "--is-ancestor", tip, base]).returncode == 0

def worktrees(d):
    out, cur = [], {}
    for line in git(d, "worktree", "list", "--porcelain").splitlines() + [""]:
        if not line:
            if cur: out.append(cur)
            cur = {}
        else:
            k, _, v = line.partition(" ")
            cur[k] = v
    return out

def clean(d):
    return git(d, "status", "--porcelain", check=False) == ""

def prune_checkout(d, yes, removable_self=False):
    repo = slug(d)
    if not repo:
        print(f"  skip {d}: no GitHub origin"); return
    git(d, "fetch", "-q", "--prune", "origin", check=False)
    base = default_ref(d)
    main = Path(git(d, "rev-parse", "--show-toplevel")).resolve()
    wts = worktrees(d)
    print(f"== {d} ({repo})")
    git(d, "worktree", "prune", *([] if yes else ["--dry-run", "-v"]), check=False)
    checked_out = set()
    for w in wts:
        path, br = Path(w["worktree"]), w.get("branch", "").removeprefix("refs/heads/")
        if path.resolve() == main or "bare" in w:
            if br: checked_out.add(br)
            continue
        if not path.exists():
            continue
        tip = w["HEAD"]
        ok = clean(path) and (is_merged(d, repo, br, tip, base) if br else
                              subprocess.run(["git", "-C", str(d), "merge-base", "--is-ancestor", tip, base]).returncode == 0)
        if ok:
            print(f"  {'remove' if yes else 'would remove'} worktree {path} [{br or 'detached'}]")
            if yes:
                git(d, "worktree", "remove", str(path), check=False)
                continue
        else:
            print(f"  keep worktree {path} [{br or 'detached'}]: {'unmerged' if clean(path) else 'has changes'}")
        if br: checked_out.add(br)
    unmerged = []
    for line in git(d, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads").splitlines():
        br, tip = line.rsplit(" ", 1)
        if br in checked_out:
            continue
        if is_merged(d, repo, br, tip, base):
            if yes: git(d, "branch", "-D", br, check=False)
            print(f"  {'deleted' if yes else 'would delete'} branch {br}")
        else:
            unmerged.append(br)
    if unmerged:
        print(f"  kept {len(unmerged)} unmerged branch(es): {', '.join(unmerged[:8])}{' ...' if len(unmerged) > 8 else ''}")
    return repo

def stale_clone(d, repo):
    """A sibling clone is stale when nothing in it is unmerged or uncommitted."""
    if slug(d) != repo or not clean(d) or git(d, "stash", "list", check=False):
        return False
    if len(worktrees(d)) > 1:
        return False
    git(d, "fetch", "-q", "origin", check=False)
    base = default_ref(d)
    for line in git(d, "for-each-ref", "--format=%(refname:short) %(objectname)", "refs/heads").splitlines():
        br, tip = line.rsplit(" ", 1)
        if not is_merged(d, repo, br, tip, base):
            return False
    head = git(d, "rev-parse", "HEAD")
    return subprocess.run(["git", "-C", str(d), "merge-base", "--is-ancestor", head, base]).returncode == 0 \
        or any(head in s for s in merged_heads(repo).values())

def main():
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("--yes", action="store_true")
    ap.add_argument("checkouts", nargs="*")
    a = ap.parse_args()
    here = Path(git(Path(__file__).parent, "rev-parse", "--path-format=absolute", "--git-common-dir")).parent
    checkouts = [Path(c).resolve() for c in a.checkouts] or [here]
    parent = checkouts[0].parent
    if not a.checkouts:  # the decomp-repair clone that is the main one: the sibling named decomp-repair, else none
        if (parent / "decomp-repair" / ".git").is_dir():
            checkouts.append(parent / "decomp-repair")
    worktree_paths = set()
    repos = set()
    for c in checkouts:
        repos.add(prune_checkout(c, a.yes))
        worktree_paths |= {Path(w["worktree"]).resolve() for w in worktrees(c)}
    repos.add("retroreversing/decomp-repair")
    print("== sibling clones in", parent)
    for d in sorted(parent.iterdir()):
        if not (d / ".git").is_dir() or d.resolve() in worktree_paths or d.resolve() in checkouts:
            continue
        repo = slug(d)
        if repo not in repos:
            continue
        if stale_clone(d, repo):
            print(f"  {'delete' if a.yes else 'would delete'} clone {d}")
            if a.yes: shutil.rmtree(d)
        else:
            print(f"  keep clone {d}")
    if not a.yes:
        print("(dry run; pass --yes to delete)")

if __name__ == "__main__":
    sys.exit(main())
