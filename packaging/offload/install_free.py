"""Install every free compiler and tool that has a Linux x86-64 build, for the offload worker's image.

`decomp setup` installs only what an N64 start needs; a worker searches functions from any ROM console, so it gets
all of them up front (a new Cloud Run instance must start ready). Proprietary packs are left out unless named below, and
the wine packs are skipped: the image has no wine. So are the emulator and porting tools, which a search never runs.

ACCEPT_PROPRIETARY (a build argument, comma-separated toolchain ids or `ido` for every IDO) installs those
proprietary packs too, for a worker image the user builds and keeps private for their own games: they accept the
licence by naming them, as they do in Setup. Such an image must not be pushed anywhere public.
"""
import os

SKIP = {"mupenre", "n64recomp", "torch"}
from decompnet import toolchains

accepted = {name.strip() for name in os.environ.get("ACCEPT_PROPRIETARY", "").split(",") if name.strip()}


def wanted_proprietary(tid: str) -> bool:
    return tid in accepted or ("ido" in accepted and tid.startswith("ido-"))


failed = []
for tid, tc in sorted(toolchains.registry().items()):
    proprietary = tc.proprietary and wanted_proprietary(tid)
    if tid in SKIP or (tc.proprietary and not proprietary) or tc.local or tc.wine or not tc.supported:
        continue
    try:
        toolchains.install(tid, accept_license=proprietary, log=lambda line: print(f"  {line}", flush=True))
    except Exception as e:  # report and go on: one broken download shouldn't sink the image
        failed.append(tid)
        print(f"  ! {tid}: {e}", flush=True)
print(f"skipped after errors: {', '.join(failed) or 'none'}")
