"""Install every free compiler and tool that has a build for the image's platform (Linux x86-64 or Arm), for the offload worker's image.

`decomp setup` installs only what an N64 start needs; a worker searches functions from any ROM console, so it gets
all of them up front (a new Cloud Run instance must start ready). Proprietary packs are left out unless named below, and
the wine packs are skipped: the image has no wine. So are the emulator and porting tools, which a search never runs.

ACCEPT_PROPRIETARY (a build argument, comma-separated toolchain ids, `ido` for every IDO, `sn` for every SN Systems N64 compiler) installs those
proprietary packs too, for a worker image the user builds and keeps private for their own games: they accept the
licence by naming them, as they do in Setup. Such an image must not be pushed anywhere public.
"""
import json
import os
import sys
from pathlib import Path

SKIP = {"mupenre", "n64recomp", "torch"}
# Bump when this installer or toolchains.install changes how a pack is installed: the image's compiler layer is keyed
# on the manifest below, not on toolchains.py, so an unrelated edit there no longer reinstalls and re-uploads gigabytes.
INSTALLER_VERSION = 2  # also names the compilers image (cloudbuild.yaml): bump it to rebuild that
from decompnet import toolchains

# The manifest is written on the build host, which may not be the image's platform (Cloud Build runs on x86-64 and
# builds the arm64 image too): TARGET_PLATFORM (linux-x86_64, linux-aarch64) picks the compilers for the image's.
if target := os.environ.get("TARGET_PLATFORM"):
    toolchains.current_platform = lambda: target

accepted = {name.strip() for name in os.environ.get("ACCEPT_PROPRIETARY", "").split(",") if name.strip()}


def wanted_proprietary(tid: str) -> bool:
    # a family by name: `ido` for every IDO, `sn` for every SN Systems N64 compiler
    return tid in accepted or any(f in accepted and tid.startswith(f + "-") for f in ("ido", "sn"))


def chosen() -> list[tuple[str, bool]]:
    picked = []
    for tid, tc in sorted(toolchains.registry().items()):
        proprietary = tc.proprietary and wanted_proprietary(tid)
        if tid in SKIP or (tc.proprietary and not proprietary) or tc.local or tc.wine or not tc.supported:
            continue
        picked.append((tid, proprietary))
    return picked


if sys.argv[1:2] == ["--manifest"]:
    # What the layer installs, and nothing else: the chosen packs' own entries in toolchains.toml. The same list
    # gives the same file, so the install layer is reused however much else changed in toolchains.toml.
    data = toolchains._registry_data()
    entries = {tid: data[tid] for tid, _ in chosen()}
    if len(sys.argv) > 3:
        # The installer's own code, and only it: the modules install() can load, copied out so the install step's
        # input changes only when they do. BuildKit counts a bind-mounted folder's whole content as a step's input,
        # so mounting all of src reinstalled every compiler (and re-uploaded gigabytes) after any code change.
        import importlib
        import shutil
        for name in ("https", "limits", "linuxvm", "wsl", "hostenv", "wine", "kits"):
            importlib.import_module(f"decompnet.{name}")
        root, target = Path(toolchains.__file__).parents[1], Path(sys.argv[3])
        for module in list(sys.modules.values()):
            file = getattr(module, "__file__", None)
            if file and Path(file).is_relative_to(root / "decompnet"):
                (target / Path(file).relative_to(root)).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(file, target / Path(file).relative_to(root))
        for data in [root / "decompnet" / "toolchains.toml"]:
            shutil.copy2(data, target / "decompnet" / data.name)
    Path(sys.argv[2]).write_text(json.dumps({"installer": INSTALLER_VERSION, "accepted": sorted(accepted),
                                             "platform": toolchains.current_platform(),
                                             "packs": entries}, sort_keys=True, indent=1, default=str))
    sys.exit(0)

failed = []
for tid, proprietary in chosen():
    try:
        toolchains.install(tid, accept_license=proprietary, log=lambda line: print(f"  {line}", flush=True))
    except Exception as e:  # report and go on: one broken download shouldn't sink the image
        failed.append(tid)
        print(f"  ! {tid}: {e}", flush=True)
print(f"skipped after errors: {', '.join(failed) or 'none'}")
# The compilers image is kept until the compiler list changes, so a pack missing from it stays missing: fail its build.
if failed and os.environ.get("STRICT"):
    sys.exit(f"could not install: {', '.join(failed)}")
