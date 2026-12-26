"""Microsoft Visual C++, the user's own copies: any number of them (a Visual C++ 6.0, a 2008, a 2017...). The compilers
decompdecomp downloads (the msvc packs) are particular builds; a game built with another build (a service pack the
packs don't have, 2012, 2013, 2015's later updates, 2017 and newer) matches only with its own. A copy is the folder
the compiler is in, as the products lay it out:
- Visual C++ 2.x: MSVC20 (bin, include); 4.x: MSDEV (bin, include); 5.0: DevStudio/VC (the same inside). Their cl.exe
  is 32-bit and 9.x (2.x), 10.x (4.0 to 4.2) or 11.0 (5.0); 1.5 is 16-bit (cl 8.x) and out of scope. These folder
  layouts and which of cl.exe, c2.dll or c2.exe holds the version are from the products' documentation, not from a
  copy (#137): the code reads c2.dll, then c2.exe, then cl.exe, whichever has a version resource.
- Visual C++ 6.0: VC98 (bin/cl.exe, bin/c2.dll, include)
- .NET 2002 to 2013: VC, Vc7 (the same inside)
- 2015: VC/bin (x86), VC/bin/amd64 or VC/bin/x86_amd64 (x64)
- 2017 and newer: VC/Tools/MSVC/<version> (bin/Hostx86/x86/cl.exe, ...), which the user may also give as the Visual
  Studio folder, Tools/MSVC or the version's folder.
Both x86 and x64 targets are read, including copies with only an x64 compiler.
A folder whose c2.dll has no version resource (a broken or partly copied install) is passed over for a whole one
beside it; only a copy with no whole folder takes it.
Its build is its code generator's, c2.dll's file version ("15.0.30729.1" for 2008), the number a game's Rich header
gives for the compiler (consoles/pc/scratch.py). Which Visual C++ a build is, as people name it, is decided here
once: VISUAL_STUDIO and RELEASES name a product by the version and build number its tools give a game's Rich header
("9.0", 30729: 2008 SP1), rich_version reads those from a copy's build, and product_name names it ("Visual C++ 2008
SP1"). The import names a game's compiler from the same tables (consoles/pc/scratch.py, Build.compiler), so a copy
and a game built with it are named by the same product (a copy can say more: 2005's SP1, which no Rich header
does). 2015 and newer run through wine on Linux and macOS (wine.py, as
the msvc2015 pack's), older ones through wibo (unverified for 2.x to 5.0: no copy has been tried). Their Windows SDK
headers are found beside the copy (Windows Kits) when they are there; verify says when not.
"""

from __future__ import annotations

import re
from pathlib import Path

from . import Kit, OwnCompiler, file_version, find, folders

WINE_FROM = 19  # the first compiler (c2.dll's file version, cl.exe's: 2015's is 19.0) wibo can't run
SDKS = {  # compilers (c2.dll's major: cl.exe's) -> (Windows Kits folder, the include folders it gives)
    range(19, 99): ("10", ("ucrt", "um", "shared")),  # 2015 and newer
    range(17, 19): ("8.1", ("um", "shared")),  # 2012 and 2013
}
C2 = ("c2.dll", "c2.exe", "cl.exe")  # (the files that hold the compiler's version, in order)
FIRST = 9  # the first 32-bit cl (Visual C++ 2.0); 8.x is Visual C++ 1.x, 16-bit
BIN = ("bin", "bin/Hostx86/x86", "bin/Hostx64/x86")  # (a 2017 copy's compiler for 32-bit programs, by host)

X64_BIN = ("bin/amd64", "bin/x86_amd64", "bin/Hostx64/x64", "bin/Hostx86/x64")
X64_CROSS = "bin/x86_amd64"  # 2005 to 2015's x64 compiler hosted on 32-bit Windows
X64_FIRST = 14  # the first Visual C++ with a 64-bit compiler (2005, c2.dll 14.x); older copies have none to look for

# Visual C++ 2015 to 2026 share their tools' ids: the first build of each (comp_id.txt)
VC14_BUILDS = ((35503, "14.5"), (30401, "14.3"), (27508, "14.2"), (25017, "14.1"), (0, "14.0"))
VISUAL_STUDIO = {"2.0": "2.0", "4.0": "4.0", "4.1": "4.1", "4.2": "4.2", "5.0": "5.0", "6.0": "6.0", "7.0": ".NET 2002", "7.1": ".NET 2003", "8.0": "2005", "9.0": "2008", "10.0": "2010",
                 "11.0": "2012", "12.0": "2013", "14.0": "2015", "14.1": "2017", "14.2": "2019", "14.3": "2022",
                 "14.4": "2022", "14.5": "2026"}
# the release each common build is (comp_id.txt), so the import says "2008 SP1": each update generates other code.
# A key is what a game's Rich header says: the version and the build number. Where two releases say the same (2005's
# RTM and SP1 are both build 50727), a third number tells a copy's c2.dll apart, its revision: 762 is SP1's, and a
# hotfix of SP1 has a later one (product_name takes that revision and any later one)
RELEASES = {("6.0", 8447): "SP3", ("6.0", 8799): "SP4", ("6.0", 8966): "SP5", ("6.0", 9044): "SP5 Processor Pack",
            ("6.0", 9782): "SP6", ("7.1", 6030): "SP1", ("8.0", 50727, 762): "SP1", ("9.0", 30729): "SP1",
            ("10.0", 40219): "SP1", ("11.0", 51106): "Update 1", ("11.0", 60315): "Update 2",
            ("11.0", 60610): "Update 3", ("11.0", 61030): "Update 4", ("12.0", 30501): "Update 2",
            ("12.0", 30723): "Update 3", ("12.0", 31101): "Update 4", ("12.0", 40629): "Update 5",
            ("14.0", 23506): "Update 1", ("14.0", 23918): "Update 2", ("14.0", 24210): "Update 3",
            ("14.0", 24215): "Update 3.1", ("14.0", 24245): "Update 3"}  # (24245: a later fix of Update 3)


def _children(folder: Path | None) -> list[Path]:
    try:
        return sorted((c for c in folder.iterdir() if c.is_dir()), reverse=True) if folder else []
    except OSError:
        return []


def _bin(base: Path, folders: tuple[str, ...] = BIN) -> Path | None:
    """The folder of a copy's compiler: cl.exe and its code generator c2.dll. A folder whose c2.dll has no version
    resource (a broken or partly copied install) is passed over for a later folder in the list that has one; when
    none has, the first one is taken, so the copy is still found and Setup can say what is wrong with it."""
    first = None
    for sub in folders:
        at = find(base, sub, dirs=True)
        if at is None or not find(at, "cl.exe") or not (find(at, "c2.dll") or find(at, "c2.exe")):
            continue
        if _build(at) is not None:
            return at
        if first is None:
            first = at
    return first


def _build(bin_: Path | None) -> str | None:
    """The version of the compiler in a bin folder (c2.dll's, else c2.exe's or cl.exe's), or None."""
    return next((v for n in C2 if bin_ and (f := find(bin_, n)) and (v := file_version(f))), None)


def _x64_bin(base: Path) -> Path | None:
    """The folder of a copy's x64 compiler. A 2005-2013 copy with both bin/amd64 and bin/x86_amd64 takes the cross
    compiler: a 32-bit cl.exe, which wibo runs, where bin/amd64's is 64-bit and needs wine. 2015 and newer run
    through wine either way, so they keep the first of X64_BIN that has a version."""
    bin_ = _bin(base, X64_BIN)
    if bin_ is not None and _host_is_64bit(bin_) and (cross := _bin(base, (X64_CROSS,))) is not None and \
            (build := _build(cross)) and int(build.split(".")[0]) < WINE_FROM:
        return cross
    return bin_


def _host_is_64bit(bin_: Path) -> bool:
    """True when the cl.exe in this bin folder is a 64-bit (amd64-hosted) binary — it needs wine, not wibo.
    The 2005-2013 x64 cross compiler is bin/x86_amd64 (a 32-bit host), and 2017+'s bin/Hostx86/* are 32-bit too;
    only bin/amd64 and bin/Hostx64/* host a 64-bit cl.exe."""
    return bin_.name.lower() == "amd64" or any(p.lower() == "hostx64" for p in bin_.parts)


def rich_version(build: str) -> tuple[str, int]:
    """The Rich header's version and build number of a compiler's c2.dll file version, which is cl.exe's (Visual C++
    6.0's is 12.0.8168, .NET 2003's 13.10.3077, 2008's 15.0.30729, 2017's 19.16.27023): ("6.0", 8168), ("7.1", 3077),
    ("9.0", 30729), ("14.1", 27023), 2015 and newer by their build as the Rich header's are (VC14_BUILDS)."""
    major, minor, number = (int(part) for part in build.split(".")[:3])
    if major >= 19:
        return next(v for first, v in VC14_BUILDS if number >= first), number
    if major == 13:
        return ("7.1" if minor else "7.0"), number
    if major == 9:  # Visual C++ 2.x (32-bit); 1.x (cl 8, 16-bit) has none
        return "2.0", number
    if major == 10:  # 4.0, 4.1, 4.2: cl 10.00, 10.10, 10.20
        return f"4.{min(minor // 10, 2)}", number
    return ("5.0" if major == 11 else f"{major - 6}.0"), number


def product_name(version: str, number: int | None, revision: int | None = None) -> str:
    """A Visual C++ as people name it, by the version and build number a game's Rich header gives its tools ("9.0",
    30729): "Visual C++ 2008 SP1" (the release each common build is, RELEASES), "Visual C++ 2005" for a build no
    entry names. `revision` is the fourth number of a copy's c2.dll file version, which names a release where the
    Rich header can't (2005's SP1, 762, from its RTM, 42; a hotfix of SP1 has a later revision, and is SP1 too).
    No Rich header has a revision, so the import names a game's compiler without it (Build.compiler); a copy of the
    user's own is named with it (compilers, verify). Both are named by these tables, so they agree on the version."""
    release = RELEASES.get((version, number))
    if revision is not None:  # (a hotfix of a service pack has a later revision than the service pack's own)
        release = next((r for k, r in RELEASES.items() if k[:2] == (version, number) and len(k) == 3
                        and revision >= k[2]), release)
    return f"Visual C++ {VISUAL_STUDIO[version]}{' ' + release if release else ''}"


def product_of(build: str) -> str:
    """product_name for a copy's compiler, by its c2.dll file version ("14.0.50727.762": Visual C++ 2005 SP1), or by
    its first three numbers, as most ids have it."""
    version, number = rich_version(build)
    return product_name(version, number, *map(int, build.split(".")[3:]))


def copy_name(build: str, x64: bool) -> str:
    """What the app calls the compiler of a copy of the user's own."""
    return f"your {product_of(build)} ({build}{', 64-bit' if x64 else ''})"


def missing_copy_name(compiler_id: str) -> str | None:
    """copy_name for a copy that isn't set up here, from the build in its id (MSVC/own-15.0.30729-x64); None: not one."""
    m = re.fullmatch(r"MSVC/own-((\d+)\.\d+\.\d+(?:\.\d+)?)(-x64)?", compiler_id)
    return copy_name(m[1], bool(m[3])) if m and int(m[2]) >= FIRST else None


# the packs' versions that VISUAL_STUDIO has under another key: 2017's last toolset is 14.16, a Rich header's 14.1
PACK_VERSIONS = {"14.16": "14.1"}


def pack_name(compiler_id: str) -> str:
    """A compiler of the packs as people name it, with the version its id has: "Visual C++ 2008 SP1 (9.0)" is
    MSVC/9.0SP1, "Visual C++ 2017 (14.16, 64-bit)" is MSVC/14.16-x64. The product is product_name's, as a game's
    compiler and a copy of the user's own are named. The version stays because agents give try_compiler the id, and
    a game's own name has it too (Build.compiler)."""
    version = compiler_id.removeprefix("MSVC/")
    base, _, service_pack = version.removesuffix("-x64").partition("SP")
    known = PACK_VERSIONS.get(base, base)
    name = product_name(known, None) + (f" SP{service_pack}" if service_pack else "")
    detail = [base] if VISUAL_STUDIO[known] != base else []  # (6.0 is its product's name already)
    if version.endswith("-x64"):
        detail.append("64-bit")
    return f"{name} ({', '.join(detail)})" if detail else name


class VisualCpp(Kit):
    id = "visualcpp"
    name = "Microsoft Visual C++ (your own copy)"
    platform = "PC"
    description = ("A Visual C++ of your own for games the downloadable ones don't build exactly: any version from 2.0 "
                   "to 2022. Give the folder of its compiler (MSVC20, MSDEV, VC98, VC, or VC/Tools/MSVC/<version>) or of Visual "
                   "Studio; add as many copies as you have.")
    files = ("bin/cl.exe", "bin/c2.dll")

    def locate(self, folder: Path) -> Path | None:
        # Prefer a folder with an x86 compiler: a 32-bit game needs it, and the newest version (sorted first) may be
        # x64-only (2017+ drops Hostx64/x86 for some toolsets). Fall back to an x64-only copy only if no folder has x86.
        # A copy whose only compiler has no version resource (a broken or partly copied install) is taken after any
        # copy with a whole one, so a Visual Studio's newest toolset never hides the whole toolset beside it.
        msvc = [find(folder, p, dirs=True) for p in ("Tools/MSVC", "VC/Tools/MSVC")]
        whole = whole_x64 = versionless = x64_only = None
        for base in (folder, *_children(folder), *(c for m in msvc for c in _children(m))):
            if (bin_ := _bin(base)) is not None:
                if _build(bin_) is not None:
                    whole = whole or base
                else:
                    versionless = versionless or base
            if _bin(base, X64_BIN) is not None:
                x64_only = x64_only or base
                if _build(_x64_bin(base)) is not None:
                    whole_x64 = whole_x64 or base
        return next((b.resolve() for b in (whole, whole_x64, versionless, x64_only) if b is not None), None)

    def build(self, folder: Path) -> str | None:
        """c2.dll's file version, "15.0.30729.1" (2008's): cl's version, then the build number."""
        return _build(_bin(folder)) or _build(_x64_bin(folder))  # (an x64-only copy has only that folder)

    def sdk(self, folder: Path, build: str) -> list[Path]:
        """The Windows SDK header folders beside the copy that its Visual C++ needs (none to look for: 2010 and
        older bring theirs; none found: the list is empty)."""
        major = int(build.split(".")[0])
        wanted = next((v for r, v in SDKS.items() if major in r), None)
        if wanted is None:
            return []
        kit, subs = wanted
        for up in folder.parents[:6]:
            inc = find(up, f"Windows Kits/{kit}/Include", dirs=True)
            for version in _children(inc):  # (the newest first)
                found = [d for s in subs if (d := find(version, s, dirs=True)) is not None]
                if len(found) == len(subs):
                    return found
        return []

    def compilers(self, folder: Path, taken: dict[str, str] | None = None) -> list[OwnCompiler]:
        """Read each target separately: a host's width is not the width of the code it generates.
        Keep the existing x86 ids; x64 copies get the same -x64 suffix as the downloadable compilers. A copy's name
        says its product (product_of); a name may change, the id may not, as projects' manifests and
        tools/configure.py --own store it. An id is the build's first three numbers ("own-14.0.50727"); when an
        earlier copy of another build took it (2005's RTM and SP1 are both 14.0.50727), this copy's is the whole file
        version ("own-14.0.50727.762"), so both are offered. The ids follow the copies set up now: with the earlier
        copy gone, this one has the three-number id."""
        taken = taken or {}
        out = []
        for target, bin_ in (("x86", _bin(folder)), ("x64", _x64_bin(folder))):
            build = _build(bin_)
            if build is None or int(build.split(".")[0]) < FIRST:
                continue
            include = find(folder, "include", dirs=True)
            old_sdk = find(folder, "PlatformSDK/include", dirs=True)
            # The runner follows the compiler's HOST width, not its target: a 2005-2013 x64 cross
            # (bin/x86_amd64) is a 32-bit cl.exe wibo runs, while a 64-bit-hosted cl.exe (bin/amd64,
            # bin/Hostx64/...) and anything 2015+ (c2.dll's major >= WINE_FROM) need wine.
            runner = "wibo" if not _host_is_64bit(bin_) and int(build.split(".")[0]) < WINE_FROM else "wine"
            short = ".".join(build.split(".")[:3])
            suffix = "-x64" if target == "x64" else ""
            cid = f"own-{short}{suffix}"
            if taken.get(cid) not in (None, build):  # (an earlier copy of another build took this id)
                cid = f"own-{build}{suffix}"
            out.append(OwnCompiler(cid, copy_name(build, bool(suffix)), find(bin_, "cl.exe"),
                                   tuple(p for p in (include, old_sdk, *self.sdk(folder, build)) if p is not None),
                                   runner=runner, build=build))
        return out

    def other_toolsets(self, folder: Path) -> list[str]:
        """The other compiler toolsets of a 2017 or newer copy's Visual Studio (Tools/MSVC/<version> beside the copy's
        own) that aren't copies of their own yet, newest first. locate takes the newest, so a Visual Studio with 14.16
        (v141) beside 14.29 gives 14.29 alone, and Setup names the rest."""
        if folder.parent.name.lower() != "msvc":
            return []
        added = set()
        for picked in folders(self.id):
            try:
                added.add(self.locate(picked))
            except OSError:
                continue
        return [c.name for c in _children(folder.parent) if c.resolve() != folder.resolve() and
                c.resolve() not in added and (_bin(c) is not None or _bin(c, X64_BIN) is not None)]

    def verify(self, folder: Path) -> str:
        build = self.build(folder)
        if build is None:
            return "its c2.dll has no version resource: decompdecomp can't tell which build it is"
        major = int(build.split(".")[0])
        if major < FIRST:
            return f"Visual C++ {build} is 16-bit (1.x): decompdecomp builds 32-bit programs only"
        say = [f"{product_of(build)} ({build})"]  # (named as compilers() names it, without "your")
        # (#278: many 2005 editions and default installs left the x64 compilers out; a 64-bit game then builds with
        # another copy or a pack's, so Setup says why this one isn't used. An x64-only copy says nothing here: its
        # build is all a 32-bit game's note needs.)
        # (the same test compilers() makes, so the note and the compilers a 64-bit game can use always agree)
        if major >= X64_FIRST and _bin(folder) is not None and not any(c.version.endswith("-x64")
                                                                        for c in self.compilers(folder)):
            if (x64 := _bin(folder, X64_BIN)) is None:
                say.append("it has no 64-bit compiler (bin/x86_amd64 or bin/amd64 up to 2015, bin/Hostx86/x64 or "
                           "bin/Hostx64/x64 from 2017 on), so 64-bit games can't use it: install this Visual C++ "
                           "again with its x64 compilers to get one")
            else:
                say.append(f"its 64-bit compiler ({x64.relative_to(folder).as_posix()}) has a c2.dll with no "
                           "version resource, so 64-bit games can't use it: install this Visual C++ again with its "
                           "x64 compilers to get a whole one")
        if others := self.other_toolsets(folder):
            say.append(f"its Visual Studio also has the {', '.join(others)} toolset{'s' if len(others) > 1 else ''}: a "
                       "copy is one toolset, so add each one you want as a copy of its own, by its version's folder "
                       "(VC/Tools/MSVC/<version>)")
        if any(major in r for r in SDKS) and not self.sdk(folder, build):
            say.append("no Windows SDK was found beside it (Windows Kits), so a game's #include <windows.h> won't find "
                       "its headers")
        return "; ".join(say)


VISUALCPP = VisualCpp()
