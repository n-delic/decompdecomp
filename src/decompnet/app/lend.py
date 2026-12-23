"""Lend idle computers of yours to the one doing the work, over your tailnet (docs/HOSTED.md, "Lend an idle computer").

Two roles, and a computer may have either or both:

- The host (LendHost) is the computer you work on. It runs a hosted server (gateway/src/hosted.rs) bound to its
  Tailscale address only, never to the LAN or the internet, and hands out one-time pairing codes. While a lent
  computer is connected, the host publishes the project's verification pack to that server and sends the Deep
  Permuter's score-only search batches through its queue (RemoteJudge.configured finds the settings here, so no
  DECOMP_REMOTE_JUDGES file is needed).
- A lender (Lender) is an idle computer paired with a host (lend_pairing.py). It runs a verifier that leases only
  search trials, judging with its own compilers from the verification pack, so it needs no game imported. The
  verifier runs at low priority and ends with the app.

A lent computer only compiles and scores. It can't claim functions, record a match or change a project: the host
still rejudges any winner through its own judge, and keeps searching locally while no one is lent. The verifier
and the host's server are children of the app and stop with it.
"""
from __future__ import annotations

import hashlib
import logging
import os
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import httpx

from ..network import NetworkError
from . import collab, lend_pairing, mcp_gateway, process_names
from .remote_judge import verifier_command

log = logging.getLogger(__name__)
PORT = 6491  # the hosted server's (6481 is the rooms'); it listens on the tailnet address only
START_SECONDS = 15.0
CONNECTED_SECONDS = 90.0  # a lent computer that asked for work within this long is connected
REPUBLISH_SECONDS = 600.0  # how long a published pack is trusted before the project is published again
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
PROBE_SECONDS = 1.5  # how long to wait for a computer to say whether it accepts helpers
PHONES = ("ios", "android", "tvos")  # computers that can't lend processors


def _gateway() -> Path:
    exe = mcp_gateway.program()
    if exe is None:
        raise NetworkError("The decompdecomp gateway program isn't installed on this computer, and lending needs it. "
                           "Update decompdecomp, or build it with `cargo build --release` in gateway/.")
    return Path(exe)


def accepting(address: str) -> bool:
    """Whether a lending server answers at `address`: it refuses an unauthenticated /v1/projects in its own words."""
    try:
        reply = httpx.get(f"{address}/v1/projects", timeout=PROBE_SECONDS)
        return reply.status_code == 401 and "API token" in str(reply.json().get("error", ""))
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def own_computers(status: dict) -> list[dict]:
    """The online computers signed in to the same Tailscale account as this one, phones left out:
    [{"name", "address" (its tailnet name), "os"}] from a `tailscale status --json` answer."""
    mine = (status.get("Self") or {}).get("UserID")
    found = []
    for peer in (status.get("Peer") or {}).values():
        dns = (peer.get("DNSName") or "").rstrip(".")
        if (not peer.get("Online") or not dns or peer.get("UserID") != mine
                or str(peer.get("OS", "")).lower() in PHONES):
            continue
        found.append({"name": dns.split(".")[0], "address": dns, "os": peer.get("OS", "")})
    return found


def peers(probe=accepting) -> dict:
    """The online computers signed in to this computer's Tailscale account, for the Lend computers dropdown:
    {"tailscale": whether Tailscale answered, "peers": [{"name", "address", "os", "accepting"}]}, those accepting
    helpers first. Phones and offline computers are left out; `accepting` is a quick look at whether the computer
    runs a lending server (so it is False for one that is online but not accepting helpers)."""
    status = collab.tailscale_status()
    if status is None:
        return {"tailscale": False, "peers": []}
    found = own_computers(status)
    with ThreadPoolExecutor(max_workers=max(1, min(8, len(found)))) as pool:
        for item, yes in zip(found, pool.map(lambda item: probe(f"http://{item['address']}:{PORT}"), found)):
            item["accepting"] = bool(yes)
    found.sort(key=lambda item: (not item["accepting"], item["name"]))
    return {"tailscale": True, "peers": found}


class LendHost:
    def __init__(self, internal):
        self.internal = Path(internal)
        self.dir = self.internal / "lend-host"
        self.process: subprocess.Popen | None = None
        self.address = ""  # what a lent computer pairs with: http://<tailnet name>:PORT
        self.local = ""  # what this computer's own searches use: http://<tailnet ip>:PORT
        self.lock = threading.RLock()
        self.published: dict[str, tuple[float, str | None]] = {}  # slug -> (when, pack digest or None when it failed)
        self.counted: tuple[float, int] = (0.0, 0)

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def _admin(self, exe: Path) -> str:
        path = self.dir / "admin-token"
        try:
            if token := path.read_text(encoding="utf-8").strip():
                return token
        except OSError:
            pass

        def run(*words):
            done = subprocess.run([str(exe), "hosted", *words, "--dir", str(self.dir), "--name", "owner"],
                                  capture_output=True, text=True, timeout=30, creationflags=NO_WINDOW)
            if done.returncode:
                raise NetworkError(f"The lending server's users couldn't be set up: {done.stderr.strip()[:300]}")
            return done.stdout.strip()

        try:
            token = run("add-user", "--role", "admin")
        except NetworkError:
            token = run("rotate-token")  # the owner exists but its token was lost
        descriptor = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(descriptor, "w", encoding="utf-8") as out:
            out.write(token)
        return token

    @staticmethod
    def _account_flags() -> list[str]:
        """Let the server pair this account's own computers with no code (it asks Tailscale who a caller is)."""
        program, owner = collab.tailscale_program(), collab.tailscale_owner()
        return ["--tailscale", program, "--owner", owner] if program and owner else []

    def token(self) -> str:
        try:
            return (self.dir / "admin-token").read_text(encoding="utf-8").strip()
        except OSError:
            return ""

    def start(self) -> dict:
        with self.lock:
            if self.running():
                return self.status()
            exe = _gateway()
            me = collab.tailscale_self()
            if not me or not me[1]:
                raise NetworkError("Tailscale isn't running on this computer. Start it and sign in, then try again: "
                                   "computers are paired over your tailnet, and nothing is shared with other networks.")
            name, ips = me
            self.dir.mkdir(parents=True, exist_ok=True)
            self._admin(exe)
            logs = self.internal / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            with (logs / "lend-host.log").open("ab") as errors:
                process = subprocess.Popen(
                    [process_names.rust(exe, "lend-host"), "hosted", "serve", "--dir", str(self.dir),
                     "--listen", f"{ips[0]}:{PORT}", *self._account_flags()], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=errors,
                    close_fds=True, creationflags=NO_WINDOW)
            found: list[str] = []
            reader = threading.Thread(target=lambda: found.append(process.stdout.readline().decode("ascii", "replace")),
                                      daemon=True, name="lend-host-start")
            reader.start()
            reader.join(START_SECONDS)
            if not (found and found[0].startswith("LISTENING")):
                process.kill()
                process.wait(timeout=5)
                raise NetworkError(f"The lending server didn't start on {ips[0]}:{PORT}. Another program may be using "
                                   "that port; the details are in logs/lend-host.log.")
            self.process = process
            self.address = f"http://{name or ips[0]}:{PORT}"
            self.local = f"http://{ips[0]}:{PORT}"
            self.published.clear()
            return self.status()

    def stop(self) -> None:
        with self.lock:
            process, self.process = self.process, None
            self.published.clear()
        if process is not None and process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()

    def _get(self, path: str):
        reply = httpx.get(self.local + path, headers={"Authorization": f"Bearer {self.token()}"}, timeout=5)
        reply.raise_for_status()
        return reply.json()

    def workers(self) -> list[dict]:
        """The lent computers that have registered, each with whether it asked for work recently."""
        if not self.running():
            return []
        try:
            rows = self._get("/v1/verifiers")["verifiers"]
        except (httpx.HTTPError, ValueError, KeyError):
            return []
        now = time.time()
        return [{"name": row["user"], "computer": row["name"], "slots": row["slots"],
                 "connected": now - float(row["last_seen"]) < CONNECTED_SECONDS} for row in rows]

    def code(self) -> dict:
        if not self.running():
            raise NetworkError("Start lending on this computer first, then ask for a pairing code.")
        return {**lend_pairing.new_code(self.local, self.token()), "address": self.address}

    def connected(self) -> int:
        """How many lent computers are connected now (a few seconds old at most: searches ask for it often)."""
        at, count = self.counted
        if time.monotonic() - at > 10:
            count = sum(1 for worker in self.workers() if worker["connected"])
            self.counted = (time.monotonic(), count)
        return count

    def judge_settings(self, net, slug: str) -> dict | None:
        """RemoteJudge's settings for `slug` while a lent computer is connected, else None (searches stay local).

        The project's pack is published to this host's own server when it hasn't been for a while; a pack that
        changed since only makes the lent computers decline until the next publish, and the search carries on
        locally. A project that can't be published (project mode) is not tried again for the same while."""
        if not self.running() or not self.connected():
            return None
        with self.lock:
            when, digest = self.published.get(slug, (0.0, None))
            if time.monotonic() - when > REPUBLISH_SECONDS:
                try:
                    from ..hosted_export import publish
                    digest = publish(net, slug, self.local, self.token(), log=lambda *_: None)["pack_sha256"]
                except (RuntimeError, ValueError, OSError, KeyError, httpx.HTTPError, NetworkError) as error:
                    log.info("Could not publish %s for lent computers: %s", slug, error)
                    digest = None
                self.published[slug] = (time.monotonic(), digest)
        if not digest:
            return None
        return {"server": self.local, "remote": slug, "token": self.token(), "pack_sha256": digest}

    def status(self) -> dict:
        return {"running": self.running(), "address": self.address if self.running() else "",
                "workers": self.workers()}


class Lender:
    def __init__(self, internal):
        self.internal = Path(internal)
        self.process: subprocess.Popen | None = None
        self.server = ""
        self.lock = threading.Lock()

    def running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    def start(self, server: str, slots: int | None = None) -> dict:
        server = lend_pairing.clean_server(server)
        pair = next((p for p in lend_pairing.read_pairs(self.internal) if p["server"] == server), None)
        if pair is None:
            raise NetworkError("This computer isn't paired with that host. Pair it with a code from the host first.")
        with self.lock:
            if self.running() and self.server == server:
                return self.status()
            self.stop()
            exe = _gateway()
            slots = slots or max(1, min(4, (os.cpu_count() or 2) // 2))
            packs = self.internal / "lend-packs" / hashlib.sha256(server.encode()).hexdigest()[:16]
            logs = self.internal / "logs"
            logs.mkdir(parents=True, exist_ok=True)
            with (logs / "lending.log").open("ab") as output:
                process = subprocess.Popen(
                    verifier_command(exe, server, pair["name"], packs, slots=slots, poll=1.0),
                    env=dict(os.environ, DECOMP_VERIFIER_TOKEN=pair["token"], DECOMP_WINDOW="0", DECOMP_TRAY="0"),
                    stdin=subprocess.PIPE, stdout=output, stderr=output, creationflags=NO_WINDOW)
            if hasattr(os, "setpriority"):
                try:
                    os.setpriority(os.PRIO_PROCESS, process.pid, 10)  # the judges it starts inherit it
                except OSError:
                    pass
            self.process, self.server = process, server
            return self.status()

    def stop(self) -> None:
        process, self.process, self.server = self.process, None, ""
        if process is None:
            return
        try:
            process.stdin.close()  # --parent-pipe: the verifier ends when its stdin does
        except OSError:
            pass
        try:
            process.wait(timeout=3)
        except subprocess.TimeoutExpired:
            process.kill()
            process.wait()

    def status(self) -> dict:
        running = self.running()
        return {"running": running, "server": self.server if running else ""}


class Lend:
    """What the app keeps as `net.lend`."""

    def __init__(self, internal):
        self.internal = Path(internal)
        self.host = LendHost(internal)
        self.lender = Lender(internal)

    def judge_settings(self, net, slug: str) -> dict | None:
        return self.host.judge_settings(net, slug)

    def status(self) -> dict:
        pairs = [{"server": p["server"], "name": p["name"], "paired_at": p.get("paired_at")}
                 for p in lend_pairing.read_pairs(self.internal)]
        return {"host": self.host.status(), "pairs": pairs, "lending": self.lender.status()}

    def close(self) -> None:
        self.lender.stop()
        self.host.stop()
