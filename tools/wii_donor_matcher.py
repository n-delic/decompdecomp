#!/usr/bin/env python3
"""Match .text functions of a decomp target repo against donor Wii game objects.

Parses ELF32 big-endian .o files in pure Python, normalizes PPC words
(ignoring branch/immediate fields), hashes with SHA-1, and groups matched
functions per donor object into contiguous monotonic runs. Stdlib only.
"""
import argparse
import glob
import hashlib
import json
import os
import struct
import sys

OP_B = 18
OP_MASK16 = (14, 15, 24)
STT_FUNC = 2
SHT_SYMTAB = 2


def _cstr(blob, off):
    return blob[off:blob.index(b"\x00", off)].decode("utf-8", "replace")


class Elf32:
    """Minimal ELF32 big-endian reader for relocatable objects."""

    def __init__(self, data):
        if data[:6] != b"\x7fELF\x01\x02":
            raise ValueError("not an ELF32 big-endian file")
        self.data = data
        (shoff,) = struct.unpack_from(">I", data, 32)
        shentsize, shnum, shstrndx = struct.unpack_from(">HHH", data, 46)
        self.sections = []
        for i in range(shnum):
            name, stype, _f, addr, off, size, link, _i, _a, _e = \
                struct.unpack_from(">10I", data, shoff + i * shentsize)
            self.sections.append(dict(idx=i, name_off=name, type=stype, addr=addr,
                                      offset=off, size=size, link=link))
        shstr = self.sections[shstrndx]
        blob = self.data[shstr["offset"]:shstr["offset"] + shstr["size"]]
        for s in self.sections:
            s["name"] = _cstr(blob, s["name_off"])

    def section(self, name=None, stype=None):
        for s in self.sections:
            if (name is None or s["name"] == name) and \
               (stype is None or s["type"] == stype):
                return s
        return None

    def text_functions(self):
        """Return [(st_value, st_size, name, code_bytes)] for STT_FUNC in .text."""
        text = self.section(name=".text")
        symtab = self.section(stype=SHT_SYMTAB)
        if text is None or symtab is None:
            return []
        strtab = self.sections[symtab["link"]]
        sblob = self.data[symtab["offset"]:symtab["offset"] + symtab["size"]]
        tdata = self.data[text["offset"]:text["offset"] + text["size"]]
        nblob = self.data[strtab["offset"]:strtab["offset"] + strtab["size"]]
        funcs = []
        for off in range(0, len(sblob) - 15, 16):
            st_name, st_value, st_size, st_info, _o, st_shndx = \
                struct.unpack_from(">IIIBBH", sblob, off)
            if (st_info & 0xF) != STT_FUNC or st_shndx != text["idx"]:
                continue
            funcs.append((st_value, st_size, _cstr(nblob, st_name),
                          tdata[st_value:st_value + st_size]))
        return funcs


def parse_object(path):
    with open(path, "rb") as fh:
        return Elf32(fh.read()).text_functions()


def norm_ppc(data: bytes) -> str:
    """SHA-1 over PPC words with branch/immediate fields masked out."""
    h = hashlib.sha1()
    n = len(data) & ~3
    for i in range(0, n, 4):
        (w,) = struct.unpack_from(">I", data, i)
        op = w >> 26
        if op == OP_B:
            w &= 0xFC000003            # keep opcode + aa/lk, drop LI
        elif op in OP_MASK16 or 32 <= op <= 55:
            w &= 0xFFFF0000            # drop immediate/field low half
        h.update(struct.pack(">I", w))
    if n != len(data):
        h.update(data[n:])
    return h.hexdigest()


def load_symbols(path):
    """Parse config symbols.txt -> {name: addr_or_None}."""
    syms = {}
    if not os.path.isfile(path):
        return syms
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        for line in fh:
            line = line.strip()
            if not line or line.startswith("#"):
                continue
            parts = line.split()
            addr = None
            if len(parts) > 1:
                try:
                    addr = int(parts[0], 16)
                except ValueError:
                    pass
            syms[parts[-1].split("@")[0]] = addr
    return syms


def classify(donor_name, target_name, target_names):
    if donor_name == target_name:
        return "same"
    return "collision" if donor_name in target_names else "rename"


def group_runs(matches):
    """Sort matches by donor st_value; split where target order breaks."""
    runs, cur, last = [], [], None
    for m in sorted(matches, key=lambda m: m["st_value"]):
        if last is not None and m["t_addr"] is not None and m["t_addr"] <= last:
            runs.append(cur)
            cur = []
        cur.append(m)
        if m["t_addr"] is not None:
            last = m["t_addr"]
    if cur:
        runs.append(cur)
    return runs


def match_donor(obj_path, target_index, target_names, min_size):
    try:
        funcs = parse_object(obj_path)
    except (OSError, ValueError, struct.error) as exc:
        print(f"  skip {obj_path}: {exc}", file=sys.stderr)
        return []
    matches, seen = [], set()
    for st_value, st_size, name, code in funcs:
        if st_size < min_size or not code:
            continue
        for t in target_index.get(norm_ppc(code), ()):
            if t["name"] in seen:
                continue
            seen.add(t["name"])
            matches.append({"st_value": st_value, "st_size": st_size,
                            "donor_name": name, "target_name": t["name"],
                            "t_addr": t["addr"],
                            "status": classify(name, t["name"], target_names)})
            break
    return matches


def main(argv=None):
    ap = argparse.ArgumentParser(description="Match target funcs against donor objects.")
    ap.add_argument("--target", required=True, help="target decomp repo")
    ap.add_argument("--donor", required=True, help="donor game repo")
    ap.add_argument("--version", default="REXE01", help="target build version dir")
    ap.add_argument("--min-size", type=int, default=16)
    ap.add_argument("--out", help="write JSON plan here")
    args = ap.parse_args(argv)

    targets = sorted(glob.glob(os.path.join(
        args.target, "build", args.version, "obj", "**", "*.o"), recursive=True))
    donors = sorted(glob.glob(os.path.join(
        args.donor, "build", "*", "src", "**", "*.o"), recursive=True))
    target_names = load_symbols(os.path.join(
        args.target, "config", args.version, "symbols.txt"))

    target_index = {}
    for path in targets:
        try:
            funcs = parse_object(path)
        except (OSError, ValueError, struct.error) as exc:
            print(f"  skip {path}: {exc}", file=sys.stderr)
            continue
        for st_value, st_size, name, code in funcs:
            if st_size >= args.min_size and code:
                target_index.setdefault(norm_ppc(code), []).append(
                    {"name": name, "addr": target_names.get(name), "file": path})

    nfuncs = sum(len(v) for v in target_index.values())
    print(f"target: {len(targets)} objects, {nfuncs} hashed functions, "
          f"{len(target_names)} known symbols")
    print(f"donor:  {len(donors)} objects")
    if not targets or not donors:
        print("nothing to match")
        return 0

    results = []
    for path in donors:
        m = match_donor(path, target_index, target_names, args.min_size)
        if m:
            results.append({"file": path, "matched": len(m),
                            "runs": group_runs(m), "matches": m})
    results.sort(key=lambda r: (-r["matched"], r["file"]))

    total = sum(r["matched"] for r in results)
    print(f"\n{total} matched functions across {len(results)} donor objects:\n")
    print(f"{'matches':>7} {'renames':>7} {'collide':>7}  donor object")
    for r in results:
        st = [m["status"] for m in r["matches"]]
        print(f"{r['matched']:>7} {st.count('rename'):>7} "
              f"{st.count('collision'):>7}  {r['file']}")
        for i, run in enumerate(r["runs"], 1):
            end = run[-1]["st_value"] + run[-1]["st_size"]
            print(f"        run {i}: {len(run)} funcs "
                  f"@ 0x{run[0]['st_value']:08x}..0x{end:08x} (donor)")

    if args.out:
        with open(args.out, "w") as fh:
            json.dump({"target": args.target, "donor": args.donor,
                       "version": args.version, "min_size": args.min_size,
                       "total_matches": total, "donors": results}, fh, indent=2)
        print(f"\nwrote {args.out}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
