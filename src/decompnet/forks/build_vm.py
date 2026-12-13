"""A Colima VM, with Rosetta, for the project builds that run in the app's Linux image on an Apple Silicon Mac.

Docker on such a Mac runs x86 programs through whatever emulation its VM has. Colima's default VM uses QEMU, which runs
most of an N64 project's Linux compilers but crashes some (wibo, which runs SN GCC's Windows compiler, every time; IDO
and KMC GCC now and then). Apple's Rosetta runs them. The compiler runner's VM (`linuxvm.py`) has Rosetta but mounts
nothing from the Mac on purpose, and a project build has to mount its checkout, so these builds get a VM of their own:
the `decompdecomp-builds` profile, with Rosetta and only the projects' folder mounted, writable. The app starts it
itself when such a build needs it (the user asked for that), and adds a project's folder to its mounts when a project
lives elsewhere (Colima mounts are fixed at start, so that restarts it). When Colima isn't installed the build uses the
Docker engine the user's own context names, as before."""

from __future__ import annotations

import json
import os
import platform
import subprocess
import sys
import threading
from pathlib import Path

from .. import linuxvm
from ..hostenv import NO_WINDOW

PROFILE = "decompdecomp-builds"
_LOCK = threading.Lock()


def wanted() -> bool:
    """Apple Silicon with Colima and Docker installed: the only place Rosetta helps."""
    return (sys.platform == "darwin" and platform.machine().lower() in ("arm64", "aarch64")
            and bool(linuxvm.executable("colima")) and bool(linuxvm.executable("docker")))


def host() -> str:
    """The Docker endpoint of the VM, for DOCKER_HOST."""
    return "unix://" + str(Path.home() / ".colima" / PROFILE / "docker.sock")


def _colima(args: list[str], timeout: float) -> subprocess.CompletedProcess:
    return subprocess.run([linuxvm.executable("colima") or "colima", *args], capture_output=True, timeout=timeout,
                          env=linuxvm._env(), creationflags=NO_WINDOW)


def _running() -> bool:
    try:
        result = _colima(["list", "--json", "--profile", PROFILE], 20)
    except (OSError, subprocess.TimeoutExpired):
        return False
    for line in result.stdout.decode(errors="replace").splitlines():
        try:
            entry = json.loads(line)
        except ValueError:
            continue
        if isinstance(entry, dict) and entry.get("name") == PROFILE:
            return entry.get("status") == "Running"
    return False


def mounts() -> list[str]:
    """The folders the VM's configuration mounts (read from its colima.yaml; empty when it has none yet)."""
    config = Path.home() / ".colima" / PROFILE / "colima.yaml"
    try:
        text = config.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return []
    found, inside = [], False
    for line in text.splitlines():
        if line.startswith("mounts:"):
            inside = not line.strip().endswith("[]")
            continue
        if inside:
            if line and not line.startswith((" ", "-", "#")):
                break
            stripped = line.strip()
            if stripped.startswith("- location:"):
                found.append(os.path.expanduser(stripped.split(":", 1)[1].strip().strip("'\"")))
    return found


def covered(folder: Path, mounted: list[str]) -> bool:
    folder = folder.resolve()
    return any(folder == Path(m).resolve() or Path(m).resolve() in folder.parents for m in mounted)


def start_args(folders: list[str]) -> list[str]:
    """`colima start` for the VM, mounting each folder writable."""
    cpus, memory = linuxvm.wanted_size()
    args = ["start", PROFILE, "--activate=false", "--vm-type", "vz", "--vz-rosetta", "--mount-type", "virtiofs",
            "--cpus", str(cpus), "--memory", str(memory), "--disk", "40"]
    for folder in folders:
        args += ["--mount", f"{folder}:w"]
    return args


def ensure(folder: Path, log=print) -> str | None:
    """DOCKER_HOST for a build of the project in `folder`, starting the VM (or adding the folder to its mounts) when it
    needs it; None when this Mac can't have it, so the build uses the user's own Docker."""
    if not wanted():
        return None
    with _LOCK:
        mounted = mounts()
        running = _running()
        if running and covered(folder, mounted):
            return host()
        # the projects' folder (the project's parent), so every project there shares one start
        wanted_folders = list(dict.fromkeys([*mounted, str(folder.resolve().parent)]))
        if running:
            log("restarting the project build VM to give it this project's folder")
            _colima(["stop", "--force", PROFILE], 180)
        else:
            log("starting the project build VM (Colima with Rosetta; the first start downloads its OS image)")
        result = _colima(start_args(wanted_folders), 900)
        if result.returncode:
            log("the project build VM could not start; using Docker's own engine:\n"
                + result.stderr.decode(errors="replace")[-1500:])
            return None
        return host()
