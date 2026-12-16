"""A donor's C made into a look-alike's (twins.donor_c): the Rust similarity worker builds the same text as
twins._declared + twins.apply."""
import random

import pytest

from decompnet import rust_similarity
from decompnet.app import mcp_gateway
from decompnet.app.twins import _declared, apply, donor_c

TYPES = ["s32", "u8", "u16 *", "Player", "unsigned int", "f32"]


def _cases(seed):
    rng = random.Random(seed)
    syms = [f"D_8010{i:04X}" for i in range(8)] + ["g_player", "gTimer", "func_80001000", "func_80002000"]
    for _ in range(120):
        decls = []
        for name in rng.sample(syms, rng.randint(0, 6)):
            array = rng.choice(["", "", "[4]", "[]", "[2][3]"])
            decls.append(f"extern {rng.choice(TYPES)}{rng.choice([' ', '  ', ' *', chr(9)])}{name}{array};")
        body = " ".join(f"{rng.choice(syms)} = {rng.choice(syms)}[{i}];" for i in range(rng.randint(0, 8)))
        source = "\n".join(decls) + f"\nvoid func_80001000(void) {{ {body} /* D_80100000 */ }}\n"
        names = {}
        for old in rng.sample(syms, rng.randint(0, 5)):
            names[old] = rng.choice(syms + ["g_new", "D_80200000"])
        lines = [f"extern {rng.choice(TYPES)} {n};" for n in rng.sample(syms, 5)]
        lines += ["#define D_80100001 1", "// D_80100002 here", "struct S { s32 D_80100003; };", "  ",
                  f"void {rng.choice(syms)}(s32);"]
        rng.shuffle(lines)
        header_a = "\n".join(lines) + "\n"
        header_b = rng.choice(["", header_a, "extern s32 g_new;\n"])
        yield header_a, header_b, names, "func_80001000", source


@pytest.mark.parametrize("seed", range(4))
def test_rust_matches_python(seed, monkeypatch):
    exe = mcp_gateway.built()  # (conftest turns the gateway off for helpers; this test runs it directly)
    if exe is None:
        pytest.skip("decomp-mcp-gateway binary not built")
    monkeypatch.setattr(mcp_gateway, "program", lambda: exe)
    monkeypatch.setenv("DECOMP_RUST_SIMILARITY", "on")
    for ha, hb, names, a_name, source in _cases(seed):
        expected = _declared(ha, hb, names, a_name) + apply(source, names)
        assert rust_similarity.donor_source(ha, hb, names, a_name, source) == expected, (ha, hb, names, source)


def test_falls_back_without_gateway(monkeypatch):
    monkeypatch.setattr(mcp_gateway, "program", lambda: None)
    header = "extern Player D_80047000;\n"
    names = {"D_80047000": "g_player", "func_a": "func_b"}
    assert donor_c(header, "", names, "func_a", "void func_a(void) { D_80047000.x = 1; }") == \
        "extern Player g_player;\nvoid func_b(void) { g_player.x = 1; }"
