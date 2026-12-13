"""Projects verified by Decompkit's manifests instead of a build: one object per unit, from the project's own verifier.

An N64 decomp of this kind (`config/decompkit.toml`) has no rule that builds a source file. Its Makefile only splits the
game, and `tools/verify_matching_units.py` compiles the units its TSV manifests list, each with the pipeline its
manifest names (IDO, KMC GCC, SN GCC or the assembler), into one flat folder (`build/<version>/matching/<stem>.o`) and
checks each against the ROM's hash. objdiff and the app's unit builds need an object per source, where splat's
`build_path` mirrors `src/`. So the app writes a `GNUmakefile` beside the project's Makefile (GNU make reads it first;
the Makefile is left as the repository has it): it includes the Makefile, and gives each manifest unit a rule that runs
the project's verifier on that one source and copies its object into place. A unit that compiles but doesn't match
yet keeps its object (the verifier writes it before comparing), so work in progress is measured, not refused.

The pinned compilers these projects download are Linux programs (IDO's recomp, KMC GCC, and SN GCC under a Linux
wibo), so on macOS the build runs in the app's Linux container (`ForkProject._docker_only_macos`)."""

from __future__ import annotations

import re
from pathlib import Path

CONFIG = "config/decompkit.toml"
VERIFIER = "tools/verify_matching_units.py"
MAKEFILE = "GNUmakefile"
_MARK = "# Written by decompdecomp"
_CODE_PIPELINES = ("ido", "kmc", "sn", "assembly")


def detect(root: Path) -> bool:
    """A Decompkit project with the verifier this adapter drives."""
    return (root / CONFIG).is_file() and (root / VERIFIER).is_file()


def linux_toolchain(root: Path) -> bool:
    """Whether the project's toolchain scripts download Linux programs (they then build in Docker on macOS)."""
    if not detect(root):
        return False
    for script in sorted((root / "tools").glob("bootstrap_*.sh")):
        text = script.read_text(errors="replace", encoding="utf-8")
        if re.search(r"https?://\S*(?:linux|x86_64)\S*", text, re.I):
            return True
    return False


def _manifests(root: Path) -> list[Path]:
    """The code manifests `config/decompkit.toml` lists (data manifests name the same sources again)."""
    import tomllib

    try:
        config = tomllib.loads((root / CONFIG).read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return []
    found = []
    for entry in (config.get("units") or {}).get("manifests") or []:
        if isinstance(entry, dict) and entry.get("pipeline") in _CODE_PIPELINES and isinstance(entry.get("path"), str):
            path = (root / entry["path"]).resolve()
            if path.is_file() and path.is_relative_to(root.resolve()):
                found.append(path)
    return found


def catalogue(root: Path) -> dict[str, int]:
    """Each catalogued function's name and address (the `functions` file config/decompkit.toml names): the names the
    source gives functions the disassembly knows only by address."""
    import tomllib

    try:
        config = tomllib.loads((root / CONFIG).read_text(encoding="utf-8"))
        path = (root / str((config.get("project") or {}).get("functions") or "")).resolve()
        if not path.is_file() or not path.is_relative_to(root.resolve()):
            return {}
        table = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError):
        return {}
    found = {}
    for section in table.get("section") or []:
        for function in (section.get("functions") or []) if isinstance(section, dict) else []:
            if isinstance(function, dict) and isinstance(function.get("name"), str) and isinstance(function.get("vram"), int):
                found[function["name"]] = function["vram"]
    return found


def sources(root: Path) -> list[str]:
    """Every source a code manifest lists, repository-relative, in manifest order."""
    seen: dict[str, None] = {}
    for manifest in _manifests(root):
        for line in manifest.read_text(errors="replace", encoding="utf-8").splitlines():
            columns = line.split("\t")
            if line.startswith("#") or len(columns) < 3:
                continue
            source = columns[2].strip()
            if re.fullmatch(r"[\w./-]+\.(?:c|s)", source) and ".." not in source.split("/"):
                seen.setdefault(source, None)
    return list(seen)


def _build_path(root: Path) -> str:
    """splat's `build_path` (where objdiff setup looks for each unit's object), from the project's splat config."""
    for config in sorted(root.glob("config/*/splat.yaml")):
        found = re.search(r"^\s*build_path:\s*([\w./-]+)\s*$", config.read_text(errors="replace", encoding="utf-8"), re.M)
        if found and ".." not in found[1].split("/"):
            return found[1].rstrip("/")
    return "build"


def makefile(root: Path) -> str:
    """The GNUmakefile's text: the project's Makefile, then a rule per unit and `all` building them after the split."""
    build = _build_path(root)
    flat = f"{build}/matching"
    lines = [
        f"{_MARK} (forks/decompkit.py): a rule per Decompkit unit, so each source builds its own object.",
        "# The project's own Makefile is read first and left as it is.",
        "ifneq ($(wildcard /opt/decomp-venv),)",
        "# (in the app's Linux container: the checkout's .venv is the host's, the container's Python has the requirements)",
        "override VENV_PYTHON := python3",
        "endif",
        "include Makefile",
        ".NOTPARALLEL:",
        "",
    ]
    objects = []
    for source in sources(root):
        # (splat names an assembly unit's segment `boot/entry.s`, whose source is src/boot/entry.s.c: objdiff setup
        # looks for src/boot/entry.s.o there; a C unit's object is src/x.o)
        target = f"{build}/{source}.o" if source.endswith(".s") else f"{build}/{Path(source).with_suffix('.o').as_posix()}"
        stem = Path(source).stem
        objects.append(target)
        lines += [
            f"{target}: {source}",
            f"\t@rm -f $@ {flat}/{stem}.o",
            f"\t-@$(PYTHON) {VERIFIER} --source {source}",
            f"\t@test -f {flat}/{stem}.o && mkdir -p $(dir $@) && cp {flat}/{stem}.o $@",
            "",
        ]
    # the toolchain scripts the Makefile's `toolchain` leaves out (the verifier's KMC units assemble with MIPS
    # binutils from tools/bootstrap_mips_binutils.sh, which only a README step runs)
    try:
        named = (root / "Makefile").read_text(errors="replace", encoding="utf-8")
    except OSError:
        named = ""
    extra = [p.relative_to(root).as_posix() for p in sorted((root / "tools").glob("bootstrap_*.sh"))
             if p.relative_to(root).as_posix() not in named]
    binutils = ".toolchain/mips-binutils/usr/bin"
    lines += ["toolchain: decompkit-tools", ".PHONY: decompkit-tools", "decompkit-tools:",
              # (the app's Linux image has Debian's MIPS binutils, so that script installs none of its own and the
              # verifier, which reads them from .toolchain, finds none: they're linked there, in the container only)
              f"\t@if [ -x /usr/bin/mips-linux-gnu-as ] && [ -d /opt/decomp-venv ] && [ ! -e {binutils}/mips-linux-gnu-as ]; then "
              f"mkdir -p {binutils} && ln -sf /usr/bin/mips-linux-gnu-as {binutils}/mips-linux-gnu-as; fi",
              *(f"\tbash {script}" for script in extra), ""]
    lines += ["DECOMPKIT_OBJECTS := \\", *(f"\t{o} \\" for o in objects), "", "all: decompkit-objects",
              ".PHONY: decompkit-objects", "decompkit-objects:",
              # (-k: one unit that doesn't build yet leaves the rest to build; and the whole build goes on, as a build of
              # work in progress must: objdiff setup measures a unit without an object as not done, and building that
              # one unit alone still fails with its own error)
              "\t-@$(MAKE) -k $(DECOMPKIT_OBJECTS)", ""]
    return "\n".join(lines)


def prepare(root: Path, log=print) -> bool:
    """Write (or refresh) the project's GNUmakefile. Never replaces one the repository itself carries."""
    if not detect(root):
        return False
    path = root / MAKEFILE
    if path.exists() and not path.read_text(errors="replace", encoding="utf-8").startswith(_MARK):
        return False
    text = makefile(root)
    if not path.exists() or path.read_text(errors="replace", encoding="utf-8") != text:
        path.write_text(text, encoding="utf-8")
        log(f"wrote {MAKEFILE}: one build rule per Decompkit unit ({len(sources(root))} units)")
    exclude = root / ".git" / "info" / "exclude"
    if exclude.parent.is_dir():
        current = exclude.read_text(errors="replace", encoding="utf-8") if exclude.is_file() else ""
        if f"/{MAKEFILE}" not in current.split():
            exclude.write_text(current + ("" if current.endswith("\n") or not current else "\n") + f"/{MAKEFILE}\n",
                               encoding="utf-8")
    return True
