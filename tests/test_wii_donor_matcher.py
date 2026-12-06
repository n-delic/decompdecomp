import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
#!/usr/bin/env python3
"""Tests for wii_donor_matcher: ELF parsing, norm_ppc, run grouping, CLI."""
import contextlib
import io
import json
import os
import struct
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from wii_donor_matcher import Elf32, classify, group_runs, main, norm_ppc, parse_object


def build_elf(funcs):
    """Synthesize an ELF32 BE .o with .text/.symtab/.strtab; funcs=[(name, code)]."""
    text, names, syms, off = b"", b"\x00", b"", 0
    for name, code in funcs:
        stroff = len(names)
        names += name.encode() + b"\x00"
        info = (0x1 << 4) | 0x2  # BIND_LOCAL? use global-ish: bind=1? keep 0x12
        syms += struct.pack(">IIIBBH", stroff, off, len(code), 0x12, 0, 1)
        off += len(code)
        text += code
    syms += b"\x00" * 16
    shstr = b"\x00.text\x00.symtab\x00.strtab\x00.shstrtab\x00"
    text_off = 52
    symtab_off = text_off + len(text)
    strtab_off = symtab_off + len(syms)
    shstr_off = strtab_off + len(names)
    shoff = shstr_off + len(shstr)
    hdr = struct.pack(">16sHHIIIIIHHHHHH", b"\x7fELF\x01\x02\x01" + b"\x00" * 9,
                      1, 20, 1, 0, 0, shoff, 0, 52, 0, 0, 40, 5, 4)
    null_sh = b"\x00" * 40
    def sh(name_off, stype, addr, soff, size, link=0, info=0, entsize=0):
        return struct.pack(">10I", name_off, stype, 0x6, addr, soff, size,
                           link, info, 4, entsize)
    secs = (null_sh + sh(1, 1, 0, text_off, len(text))
            + sh(7, 2, 0, symtab_off, len(syms), link=3, info=1, entsize=16)
            + sh(15, 3, 0, strtab_off, len(names))
            + sh(23, 3, 0, shstr_off, len(shstr)))
    return hdr + text + syms + names + shstr + secs


W = lambda op, imm=0: struct.pack(">I", (op << 26) | imm)


class TestParse(unittest.TestCase):
    def test_text_functions(self):
        a, b = W(18) + W(31, 0x2A6), W(4, 0x1234) * 4  # b+... and 4 words
        data = build_elf([("func_a", a), ("func_b", b)])
        funcs = Elf32(data).text_functions()
        self.assertEqual([f[2] for f in funcs], ["func_a", "func_b"])
        self.assertEqual(funcs[0][:3], (0, len(a), "func_a"))
        self.assertEqual(funcs[0][3], a)
        self.assertEqual(funcs[1][0], len(a))
        self.assertEqual(funcs[1][3], b)


class TestNormPPC(unittest.TestCase):
    def test_branch_immediate_invariant(self):
        self.assertEqual(norm_ppc(W(18, 0)), norm_ppc(W(18, 0x03FFFFFC)))

    def test_mask16_ops_invariant(self):
        for op in (14, 15, 24, 32, 44, 55):
            self.assertEqual(norm_ppc(W(op, 1)), norm_ppc(W(op, 0xFFFF)))

    def test_other_ops_sensitive(self):
        self.assertNotEqual(norm_ppc(W(4, 1)), norm_ppc(W(4, 0xFFFF)))


class TestGrouping(unittest.TestCase):
    def test_monotonic_runs_split(self):
        m = [{"st_value": 0, "t_addr": 0x100}, {"st_value": 4, "t_addr": 0x200},
             {"st_value": 8, "t_addr": 0x150}]
        runs = group_runs(m)
        self.assertEqual([len(r) for r in runs], [2, 1])
        self.assertEqual([x["st_value"] for x in runs[0]], [0, 4])

    def test_classify(self):
        names = {"func_b"}
        self.assertEqual(classify("func_a", "func_a", names), "same")
        self.assertEqual(classify("func_x", "func_a", names), "rename")
        self.assertEqual(classify("func_b", "func_a", names), "collision")


class TestEndToEnd(unittest.TestCase):
    def test_cli_plan(self):
        code = W(18) + W(31, 0x2A6) + W(14, 0x10) + W(19, 0x20)
        with tempfile.TemporaryDirectory() as root:
            t = os.path.join(root, "target")
            d = os.path.join(root, "donor")
            os.makedirs(os.path.join(t, "build", "REXE01", "obj", "sub"))
            os.makedirs(os.path.join(t, "config", "REXE01"))
            os.makedirs(os.path.join(d, "build", "RPGB01", "src", "sys"))
            with open(os.path.join(t, "build", "REXE01", "obj", "sub", "a.o"), "wb") as f:
                f.write(build_elf([("func_a", code)]))
            with open(os.path.join(t, "config", "REXE01", "symbols.txt"), "w") as f:
                f.write("80001000 func_a\n")
            with open(os.path.join(d, "build", "RPGB01", "src", "sys", "b.o"), "wb") as f:
                f.write(build_elf([("func_b", code)]))
            out = os.path.join(root, "plan.json")
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                rc = main(["--target", t, "--donor", d, "--out", out])
            self.assertEqual(rc, 0)
            with open(out) as f:
                plan = json.load(f)
            self.assertEqual(plan["total_matches"], 1)
            match = plan["donors"][0]["matches"][0]
            self.assertEqual((match["donor_name"], match["target_name"]),
                             ("func_b", "func_a"))
            self.assertEqual(match["status"], "rename")
            self.assertEqual(len(plan["donors"][0]["runs"]), 1)
            self.assertIn("matched functions", buf.getvalue())


if __name__ == "__main__":
    unittest.main(verbosity=2)
