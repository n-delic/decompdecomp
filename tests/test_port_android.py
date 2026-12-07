"""The Android export (port/wasm/android.py): the game as a static 64-bit ARM program, a NativeActivity built without
the NDK, Android's binary manifest and an APK Signature Scheme v2 signature, all made here."""

import hashlib
import os
import struct
import subprocess
import zipfile
from pathlib import Path

import pytest

from decompnet import consoles, toolchains
from decompnet.port.wasm import android, export

KIT = Path(consoles.get("n64").port_kit.wasm)


@pytest.fixture(scope="module")
def key():
    return android.new_key(1024)  # (a short key keeps the test quick; exports use 2048 bits)


def _lp(data, offset):
    n, = struct.unpack_from("<I", data, offset)
    return data[offset + 4:offset + 4 + n], offset + 4 + n


def test_android_is_an_export_kind_without_a_workflow():
    assert "android" in export.KINDS
    assert export.target_selection(["android", "retroid"]) == ["android", "retroid"]


def test_the_package_name_is_one_per_game():
    assert android.package_name("RALLY 64") == "com.decompdecomp.rally64"
    assert android.package_name("64 Rally!") == "com.decompdecomp.rally"
    assert android.package_name("???") == "com.decompdecomp.game"


def test_the_manifest_is_androids_binary_xml():
    data = android.manifest("com.decompdecomp.rally64", "RALLY 64", 3)
    kind, head, size = struct.unpack_from("<HHI", data, 0)
    assert (kind, head, size) == (0x0003, 8, len(data))
    pool_kind, _, pool_size, count = struct.unpack_from("<HHII", data, 8)
    assert pool_kind == 0x0001
    resmap_kind, _, resmap_size = struct.unpack_from("<HHI", data, 8 + pool_size)
    assert resmap_kind == 0x0180
    ids = struct.unpack_from(f"<{(resmap_size - 8) // 4}I", data, 16 + pool_size)
    assert list(ids) == sorted(ids) and android.ATTR_IDS["extractNativeLibs"] in ids
    for text in (b"android.app.NativeActivity", b"android.app.lib_name", b"glue", b"com.decompdecomp.rally64",
                 b"android.intent.category.LAUNCHER", b"RALLY 64"):
        assert text in data


def test_the_apk_is_signed_with_v2_and_holds_the_game_the_activity_and_the_rom(tmp_path, key):
    program, glue, rom = tmp_path / "game", tmp_path / "glue", tmp_path / "rom.z64"
    program.write_bytes(b"\x7fELFgame")
    glue.write_bytes(b"\x7fELFglue")
    rom.write_bytes(b"\x80\x37\x12\x40" + bytes(60))
    dest = android.package(program, glue, tmp_path / "out", "RALLY 64", rom, key=key)
    apk = (dest / "Rally64.apk").read_bytes()
    with zipfile.ZipFile(dest / "Rally64.apk") as z:
        assert sorted(z.namelist()) == ["AndroidManifest.xml", "lib/arm64-v8a/libgame.so", "lib/arm64-v8a/libglue.so",
                                        "lib/arm64-v8a/librom.so", "lib/arm64-v8a/libtouch.so"]
        assert z.read("lib/arm64-v8a/libtouch.so")[:4] == b"DDT1"
        assert z.read("lib/arm64-v8a/librom.so") == rom.read_bytes()
    eocd = apk.rindex(b"PK\x05\x06")
    cd, = struct.unpack_from("<I", apk, eocd + 16)
    assert apk[cd - 16:cd] == b"APK Sig Block 42"
    size, = struct.unpack_from("<Q", apk, cd - 24)
    start = cd - size - 8
    assert struct.unpack_from("<Q", apk, start)[0] == size
    pair_len, pair_id = struct.unpack_from("<QI", apk, start + 8)
    assert pair_id == 0x7109871A
    value = apk[start + 20:start + 16 + pair_len]
    signers, _ = _lp(value, 0)
    signer, _ = _lp(signers, 0)
    signed, at = _lp(signer, 0)
    signatures, at = _lp(signer, at)
    public, _ = _lp(signer, at)
    assert public == android.public_key_der(key)
    digests, _ = _lp(signed, 0)
    entry, _ = _lp(digests, 0)
    digest, _ = _lp(entry, 4)
    end = bytearray(apk[eocd:])
    struct.pack_into("<I", end, 16, start)  # digested as if the block weren't there
    assert digest == android._chunked_digest([apk[:start], apk[cd:eocd], bytes(end)])
    sig_entry, _ = _lp(signatures, 0)
    assert struct.unpack_from("<I", sig_entry, 0)[0] == 0x0103
    signature, _ = _lp(sig_entry, 4)
    n, e = int(key["n"], 16), int(key["e"], 16)
    em = pow(int.from_bytes(signature, "big"), e, n).to_bytes((n.bit_length() + 7) // 8, "big")
    assert em.endswith(android.DIGEST_INFO + hashlib.sha256(signed).digest()) and em.startswith(b"\x00\x01\xff")
    readme = (dest / "README.txt").read_text()
    assert "com.decompdecomp.rally64" in readme and "Retroid Pocket" in readme
    assert "Rally64.apk" in android.instructions(dest, "RALLY 64")[0]


def test_the_apk_needs_the_rom(tmp_path):
    with pytest.raises(Exception, match="ROM"):
        android.package(tmp_path / "g", tmp_path / "g", tmp_path / "out", "RALLY 64", None)


def test_the_signing_key_is_made_once_and_kept(tmp_path, monkeypatch):
    made = []
    monkeypatch.setattr(android, "new_key", lambda bits=2048: made.append(1) or {"n": "1", "e": "3", "d": "1",
                                                                                 "certificate": ""})
    assert android.signing_key(tmp_path) == android.signing_key(tmp_path) and made == [1]
    assert (tmp_path / "android-signing-key.json").stat().st_mode & 0o077 == 0


def test_export_makes_the_apk_without_a_workflow(tmp_path, monkeypatch, key):
    from decompnet.port.wasm import play, workflows
    repo, rom, program = tmp_path / "save", tmp_path / "rom.z64", tmp_path / "game"
    repo.mkdir()
    rom.write_bytes(b"\x80\x37\x12\x40" + bytes(60))
    program.write_bytes(b"\x7fELF")
    monkeypatch.setattr(play, "game", lambda net, slug: (repo, {"platform": "n64", "rom": {"title": "RALLY 64"}}, rom))
    monkeypatch.setattr(play, "inputs", lambda net, slug, log=print: {
        "leave_out": set(), "library_c": {}, "library_names": {}, "recomp": None, "function_headers": {}})
    monkeypatch.setattr(android, "build", lambda *a, **k: (program, program))
    monkeypatch.setattr(android, "signing_key", lambda folder=None: key)
    monkeypatch.setattr(workflows, "write", lambda *a, **k: pytest.fail("an APK has no workflow"))
    result = export.export(None, "rally", "android", log=lambda *a: None)
    assert "Rally64.apk" in result["files"] and result["github"] is None


def test_the_game_side_replaces_live_c():
    text = (KIT / "android" / "android.c").read_text()
    for call in ("port_live_start", "port_live_frame", "port_live_audio", "port_live_input", "port_live_rom",
                 "port_live_app", "port_live_gate", "port_live_pump", "port_live_active"):
        assert call in text, call


def _zig():
    if toolchains.installed("zig") is None or not toolchains.binary("zig").is_file():
        pytest.skip("needs the pinned Zig")
    return toolchains.binary("zig")


def test_the_activity_links_against_only_androids_libraries(tmp_path):
    _zig()
    from elftools.elf.elffile import ELFFile
    glue = android.build_glue(KIT, tmp_path / "android", log=lambda *a: None)
    with open(glue, "rb") as f:
        elf = ELFFile(f)
        dynamic = elf.get_section_by_name(".dynamic")
        needed = {t.needed for t in dynamic.iter_tags() if t.entry.d_tag == "DT_NEEDED"}
        assert needed <= {"libc.so", "libdl.so", "liblog.so", "libandroid.so", "libaaudio.so"}
        assert not any(t.entry.d_tag == "DT_TEXTREL" for t in dynamic.iter_tags())
        names = {s.name for s in elf.get_section_by_name(".dynsym").iter_symbols()}
        assert "ANativeActivity_onCreate" in names
        assert all(s.header.p_align >= 16384 for s in elf.iter_segments() if s.header.p_type == "PT_LOAD")


def test_the_game_side_links_statically_for_arm64(tmp_path):
    zig = _zig()
    main = tmp_path / "main.c"
    main.write_text("#include <stdint.h>\nvoid port_live_start(void); int port_live_input(uint16_t*,int8_t*,int8_t*);\n"
                    "int main(void){uint16_t b;int8_t x,y;port_live_start();return port_live_input(&b,&x,&y);}\n")
    env = {**os.environ, "ZIG_GLOBAL_CACHE_DIR": str(tmp_path / "zc"), "ZIG_LOCAL_CACHE_DIR": str(tmp_path / "zc")}
    done = subprocess.run([str(zig), "cc", *android.TARGET, *android.FLAGS, "-static", *android.PAGE, str(main),
                           str(KIT / "android" / "android.c"), "-o", str(tmp_path / "game")],
                          capture_output=True, text=True, env=env, timeout=300)
    assert done.returncode == 0, done.stderr
    head = (tmp_path / "game").read_bytes()[:20]
    assert head[:4] == b"\x7fELF" and struct.unpack_from("<H", head, 18)[0] == 183  # EM_AARCH64
