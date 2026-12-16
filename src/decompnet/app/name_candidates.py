"""Which functions get an inferred name: the selection the full pass's two naming steps share.

`Twins.reuse_names` (names from exact verified donors in other games) and `sdk_names._rename_functions`
(SDK signatures) both name a function only when exactly one name is offered for it, the name is free, nobody
has claimed the function, and no other function is offered the same name. `decomp-mcp-gateway name-candidates`
makes that choice in Rust (docs/RUST_MIGRATION_PLAN.md); `select_python` is the same choice, used when the
gateway isn't built. The callers keep the checks that need Python's name rules and do the renames.

A request: `donors` [{key, name, provenance}] in order; `targets` [{id, key, names?, provenance?, skip}] in
order (`names`: offered directly, else the donors of `key`); `taken` names; `claimed` function ids;
`unique_keys`: every fingerprint key, when a target's own must occur once among them (empty: unchecked);
`limit`. The answer: [{id, name, provenance}].
"""
import json
import subprocess
from collections import Counter


def select(request: dict) -> list[dict]:
    """The chosen names, from Rust when the gateway is built, else from `select_python`."""
    answer = _rust(request)
    return answer if answer is not None else select_python(request)


def _rust(request: dict) -> list[dict] | None:
    from . import mcp_gateway

    exe = mcp_gateway.program()
    if exe is None:
        return None
    try:
        proc = subprocess.run([str(exe), "name-candidates"], input=json.dumps(request), text=True,
                              capture_output=True, timeout=60)
        if proc.returncode != 0:
            return None
        return json.loads(proc.stdout)["candidates"]
    except (OSError, subprocess.SubprocessError, ValueError, KeyError):
        return None  # an older gateway without the subcommand: Python decides


def select_python(request: dict) -> list[dict]:
    choices: dict[str, dict[str, object]] = {}
    for d in request.get("donors", ()):
        choices.setdefault(d["key"], {}).setdefault(d["name"], d.get("provenance"))
    taken = set(request.get("taken", ()))
    claimed = set(request.get("claimed", ()))
    unique = Counter(request.get("unique_keys", ()))
    picked = []
    for t in request["targets"]:
        if t.get("skip"):
            continue
        if unique and unique.get(t.get("key")) != 1:
            continue
        if t.get("names") is not None:
            if len(t["names"]) != 1:
                continue
            name, provenance = t["names"][0], t.get("provenance")
        else:
            offered = choices.get(t.get("key"), {})
            if len(offered) != 1:
                continue
            name, provenance = next(iter(offered.items()))
        if name in taken or t["id"] in claimed:
            continue
        picked.append({"id": t["id"], "name": name, "provenance": provenance})
    counts = Counter(c["name"] for c in picked)
    return [c for c in picked if counts[c["name"]] == 1][:request["limit"]]
