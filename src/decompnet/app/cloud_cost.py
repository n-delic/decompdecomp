"""What the cloud runs have cost, estimated from the time the app kept a worker busy (cloud_offload.py).

Google has no API that returns a project's spending as it happens: its billing export reaches BigQuery hours later.
The app knows how long every cloud search ran and how big the worker is (cloud_setup.py), so it records that time
per month in `<home>/.decomp/cloud-usage.json` and prices it with Google's list prices below:
- Cloud Run bills an instance only while it answers a request (concurrency 1), so each search's own time is what
  is billed: 4 vCPU and 8 GiB. The monthly free allowance (180,000 vCPU-seconds and 360,000 GiB-seconds) is shown
  apart, as it is shared with anything else in the Google project.
- The spot VM bills for the time it is switched on: the run, plus the idle minutes before it powers itself off.
  Its 50 GB disk bills every month whether it runs or not.
- A worker of the user's own (an address they entered) has a price nobody here knows: only its hours are shown.
Network traffic and the image's storage are left out (usually cents), so these are estimates, labelled as such.
"""
import json
import threading
import time
from pathlib import Path

# Cloud Run, us-central1, instance billing during requests (USD per second).
RUN_CPU = 4
RUN_GIB = 8
RUN_VCPU_SECOND = 0.000024
RUN_GIB_SECOND = 0.0000025
RUN_FREE_VCPU_SECONDS = 180_000
RUN_FREE_GIB_SECONDS = 360_000
# The spot VM (cloud_setup.MACHINE, c2d-highcpu-16 spot in us-central1) and its 50 GB standard disk.
SPOT_HOUR = 0.14
SPOT_DISK_MONTH = 2.0

_lock = threading.Lock()


def _path(net) -> Path:
    return Path(net.workspace) / ".decomp" / "cloud-usage.json"


def _read(net) -> dict:
    try:
        return json.loads(_path(net).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def month(now: float | None = None) -> str:
    return time.strftime("%Y-%m", time.gmtime(now if now is not None else time.time()))


def record(net, target: str | None, seconds: float, now: float | None = None) -> None:
    """Add `seconds` of billed worker time to this month's total for `target` ("run", "spot" or "own")."""
    if seconds <= 0:
        return
    key = target or "own"
    with _lock:
        usage = _read(net)
        months = usage.setdefault(month(now), {})
        months[key] = round(months.get(key, 0) + seconds, 1)
        path = _path(net)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(usage), encoding="utf-8")


def price(target: str | None, seconds: float) -> float | None:
    """The list price of `seconds` of worker time, before any free allowance; None for a worker of the user's own."""
    if target == "run":
        return seconds * (RUN_CPU * RUN_VCPU_SECOND + RUN_GIB * RUN_GIB_SECOND)
    if target == "spot":
        return seconds / 3600 * SPOT_HOUR
    return None


def free_allowance(seconds: float) -> float:
    """How much of `seconds` of Cloud Run time a month's free allowance would cover, in dollars."""
    covered = min(seconds, RUN_FREE_VCPU_SECONDS / RUN_CPU, RUN_FREE_GIB_SECONDS / RUN_GIB)
    return price("run", covered)


def summary(net, now: float | None = None) -> dict:
    """This month's worker hours and estimated cost, per kind of worker, for the cloud card."""
    used = _read(net).get(month(now), {})
    out = {"month": month(now), "hours": round(sum(used.values()) / 3600, 2), "cost": 0.0, "free": 0.0, "unpriced_hours": 0.0}
    for target, seconds in used.items():
        cost = price(target, seconds)
        if cost is None:
            out["unpriced_hours"] += round(seconds / 3600, 2)
            continue
        out["cost"] += cost
        if target == "run":
            out["free"] += free_allowance(seconds)
        if target == "spot":
            out["cost"] += SPOT_DISK_MONTH
    out["cost"], out["free"] = round(out["cost"], 2), round(out["free"], 2)
    return out
