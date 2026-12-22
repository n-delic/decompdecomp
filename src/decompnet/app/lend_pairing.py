"""Pair this computer with another one of yours, so it can lend its idle processors (docs/HOSTED.md, "Lend an idle computer").

    decomp lend-pair --server studio [--code ABCDE-23456] [--name my-laptop]
    decomp lend-pair --list
    decomp lend-pair --remove http://studio.my-tailnet.ts.net:8080

The computer that owns the work runs a hosted server (gateway/src/hosted.rs). Its owner asks it for a one-time
pairing code (`POST /v1/pairing`, an admin's token); this computer trades the code for a verifier's token
(`POST /v1/pair`; no code is needed from a computer signed in to the host's own Tailscale account) and keeps it in .decomp/lend-pairs.json (owner-only, like hosted-links.json), so nothing is ever
pasted as a token or a settings file. A code works once and expires after ten minutes; a server refuses every code
for a minute after ten wrong ones.

A pairing is only a credential. It lets this computer's verifier lease score-only trials from that server's queue
(remote_judge.py); it grants no claims, matches or project access beyond what the server's policy gives a verifier.
"""
from __future__ import annotations

import json
import os
import socket
import time
from pathlib import Path
from urllib.parse import urlsplit

import httpx

from ..network import NetworkError

TIMEOUT = 10.0
DEFAULT_PORT = 6491  # the lending server's (lend.PORT)


def pairs_file(internal: Path) -> Path:
    return Path(internal) / "lend-pairs.json"


def read_pairs(internal: Path) -> list[dict]:
    try:
        pairs = json.loads(pairs_file(internal).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    return [p for p in pairs if isinstance(p, dict) and p.get("server") and p.get("token")]


def write_pairs(internal: Path, pairs: list[dict]) -> None:
    path = pairs_file(internal)
    part = path.with_name(path.name + ".part")
    descriptor = os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(descriptor, "w", encoding="utf-8") as out:
        json.dump(pairs, out, indent=1)
    os.replace(part, path)


def clean_server(server: str) -> str:
    """The host as http(s)://host:port, whatever was typed: `studio`, `studio.my-tailnet.ts.net`, `100.64.0.5:6491` or
    a full address. A bare name is http on the lending port (a tailnet's own tunnels encrypt it); an address with
    its scheme is kept as typed. One spelling is stored and compared."""
    text = (server or "").strip()
    bad = NetworkError("Enter the host's tailnet name, such as studio or studio.my-tailnet.ts.net "
                       "(an address like http://studio:6491 also works).")
    if not text or any(c.isspace() for c in text):
        raise bad
    parts = urlsplit(text if "://" in text else f"http://{text}")
    try:
        port = parts.port
    except ValueError:
        raise bad from None
    if (parts.scheme not in ("http", "https") or not parts.hostname or parts.path.strip("/") or parts.query
            or parts.username or parts.password):
        raise bad
    if "://" not in text and port is None:
        return f"http://{parts.netloc}:{DEFAULT_PORT}"
    return f"{parts.scheme}://{parts.netloc}"


def _answer(response) -> dict:
    try:
        body = response.json()
    except ValueError:
        body = {}
    if response.status_code != 200:
        raise NetworkError(str(body.get("error") or f"The host answered {response.status_code}."))
    return body


def _call(post, url: str, **kwargs) -> dict:
    try:
        return _answer((post or httpx.post)(url, timeout=TIMEOUT, **kwargs))
    except httpx.HTTPError:
        raise NetworkError("Could not reach the host. Check that both computers are online on the same tailnet "
                           "and that its server is running.") from None


def new_code(server: str, admin_token: str, post=None) -> dict:
    """On the host's side: {"code", "expires_in"} for one other computer to pair with."""
    return _call(post, clean_server(server) + "/v1/pairing", headers={"Authorization": f"Bearer {admin_token}"})


def pair(internal: Path, server: str, code: str, name: str = "", post=None) -> dict:
    """Trade a pairing code for this computer's token on `server` and remember it (replacing an older pairing)."""
    server = clean_server(server)
    # No code: the host accepts a computer signed in to its own Tailscale account, and says so when this isn't one.
    body = _call(post, server + "/v1/pair", json={"code": (code or "").strip(), "name": name or socket.gethostname()})
    if not body.get("token") or not body.get("name"):
        raise NetworkError("The host's answer was not a pairing. Is it a decompdecomp hosted server?")
    item = {"server": server, "token": body["token"], "name": body["name"], "paired_at": time.time()}
    write_pairs(internal, [*(p for p in read_pairs(internal) if p["server"] != server), item])
    return item


def unpair(internal: Path, server: str) -> bool:
    server = clean_server(server)
    pairs = read_pairs(internal)
    kept = [p for p in pairs if p["server"] != server]
    write_pairs(internal, kept)
    return len(kept) != len(pairs)


def main(args, internal: Path) -> int:
    import sys

    try:
        if args.list:
            for item in read_pairs(internal):
                print(f"{item['server']}  as {item['name']}")
            return 0
        if args.remove:
            print("Removed." if unpair(internal, args.remove) else "That host was not paired.")
            return 0
        item = pair(internal, args.server or "", args.code or "", args.name or "")
    except NetworkError as error:
        print(error, file=sys.stderr)
        return 1
    print(f"Paired with {item['server']} as {item['name']}.")
    return 0
