"""Install every free compiler and tool that has a Linux x86-64 build, for the offload worker's image.

`decomp setup` installs only what an N64 start needs; a worker searches functions from any ROM console, so it gets
all of them up front (a new Cloud Run instance must start ready). Proprietary packs are never installed here, and
the wine packs are skipped: the image has no wine. So are the emulator and porting tools, which a search never runs.
"""
SKIP = {"mupenre", "n64recomp", "torch"}
from decompnet import toolchains

failed = []
for tid, tc in sorted(toolchains.registry().items()):
    if tid in SKIP or tc.proprietary or tc.local or tc.wine or not tc.supported:
        continue
    try:
        toolchains.install(tid, log=lambda line: print(f"  {line}", flush=True))
    except Exception as e:  # report and go on: one broken download shouldn't sink the image
        failed.append(tid)
        print(f"  ! {tid}: {e}", flush=True)
print(f"skipped after errors: {', '.join(failed) or 'none'}")
