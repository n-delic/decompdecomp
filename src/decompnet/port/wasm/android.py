"""The Android build of a finished game (docs/PORTING.md, "Export"): an installable APK for the Retroid Pocket (and any
64-bit ARM Android 8.0+ device), made from any computer with nothing but the pinned Zig: no Android SDK, NDK, Java
or Gradle.

How, in three parts:
- the game: the native build's game C (build.py) with android/android.c in place of live.c, compiled by the pinned Zig
  as a static 64-bit ARM Linux program (musl), which needs nothing from Android's C library. It goes in the APK as
  lib/arm64-v8a/libgame.so, so Android installs it in the app's library folder, the one place an app may start a
  program from; the user's ROM goes beside it as librom.so (an APK holds no other file the game could open by path).
- the activity: android/glue.c, a NativeActivity library (lib/arm64-v8a/libglue.so) built freestanding against stub
  libraries that only carry the names of the Android calls it makes (`_stubs`). It starts the game, shows its frames,
  plays its sound through AAudio and passes it the gamepad's buttons.
- the package: the binary manifest (`manifest`, Android's compiled XML, written here), the zip, and an APK Signature
  Scheme v2 signature (`sign`) with an RSA key and certificate made here too (`signing_key`), kept in the data folder so
  every export of every game is signed alike and a new export installs over the old one, saves kept.

The APK holds the user's ROM, like the Steam Deck's and the Miyoo Mini's folders: it is for their own device. The
export folder is never committed (export.py).
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import shutil
import struct
import zipfile
from pathlib import Path

from ... import consoles, toolchains
from ...network import NetworkError
from . import build as native
from . import touch

TARGET = ["-target", "aarch64-linux-musl"]
FLAGS = ["-O2", "-g0", "-fno-strict-aliasing", "-fwrapv", "-fno-delete-null-pointer-checks", "-Wno-everything"]
STEPS = (*native.STEPS, "Building for Android")
MIN_SDK, TARGET_SDK = 26, 34  # AAudio is Android 8.0's
PAGE = ["-Wl,-z,max-page-size=16384"]  # Android 15's 16 KB pages

# the calls glue.c makes, by the device library that answers them
STUBS = {
    "libc.so": ["socketpair", "fork", "execve", "read", "send", "open", "close", "dup2", "kill", "waitpid", "chmod",
                "usleep", "_exit", "malloc", "realloc", "free", "memcpy", "memset", "strlen", "snprintf", "pthread_create",
                "pthread_join"],
    "libdl.so": ["dladdr"],
    "liblog.so": ["__android_log_print"],
    "libandroid.so": ["ANativeWindow_getWidth", "ANativeWindow_getHeight", "ANativeWindow_setBuffersGeometry",
                      "ANativeWindow_lock", "ANativeWindow_unlockAndPost", "ALooper_prepare", "ALooper_pollOnce",
                      "ALooper_wake", "AInputQueue_attachLooper", "AInputQueue_detachLooper", "AInputQueue_getEvent",
                      "AInputQueue_preDispatchEvent", "AInputQueue_finishEvent", "AInputEvent_getType",
                      "AKeyEvent_getAction", "AKeyEvent_getKeyCode", "AMotionEvent_getAxisValue",
                      "AInputEvent_getSource", "AMotionEvent_getAction", "AMotionEvent_getPointerCount",
                      "AMotionEvent_getPointerId", "AMotionEvent_getX", "AMotionEvent_getY",
                      "ANativeActivity_finish", "ANativeActivity_setWindowFlags"],
    "libaaudio.so": ["AAudio_createStreamBuilder", "AAudioStreamBuilder_setSampleRate",
                     "AAudioStreamBuilder_setChannelCount", "AAudioStreamBuilder_setFormat",
                     "AAudioStreamBuilder_setPerformanceMode", "AAudioStreamBuilder_setDataCallback",
                     "AAudioStreamBuilder_openStream", "AAudioStreamBuilder_delete", "AAudioStream_requestStart",
                     "AAudioStream_requestPause", "AAudioStream_close"],
}


def _folder(title: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "", title.title())[:32] or "Game"


def package_name(title: str) -> str:
    """The app's id: one per game, the same on every export, so a new one replaces the old (its saves kept)."""
    return "com.decompdecomp." + (re.sub(r"[^a-z0-9]+", "", title.lower()).lstrip("0123456789")[:40] or "game")


# ---------------------------------------------------------------- building

def _zig_env(out: Path) -> dict:
    return {**os.environ, "ZIG_GLOBAL_CACHE_DIR": str(out / "zig-cache"), "ZIG_LOCAL_CACHE_DIR": str(out / "zig-cache")}


def _stubs(dest: Path, zig: Path, env: dict, log) -> list[Path]:
    """Stub libraries with only the names glue.c links against, each with the device library's own soname."""
    made = []
    dest.mkdir(parents=True, exist_ok=True)
    for lib, names in STUBS.items():
        src = dest / (lib + ".c")
        src.write_text("".join(f"void {n}(void) {{}}\n" for n in names), encoding="utf-8")
        so = dest / lib
        done = native._run([zig, "cc", *TARGET, "-shared", "-nostdlib", "-fPIC", f"-Wl,-soname,{lib}", src, "-o", so],
                           log, env=env)
        if done.returncode:
            raise NetworkError(f"making the Android stub {lib} failed: {done.stderr.strip()[-400:]}")
        made.append(so)
    return made


def build_glue(host: Path, out: Path, log=print) -> Path:
    """android/glue.c as lib/arm64-v8a/libglue.so: freestanding, linked against the stubs (out/android/)."""
    zig = toolchains.binary("zig")
    env = _zig_env(out.parent)
    dest = out / "stubs"
    stubs = _stubs(dest, zig, env, log)
    glue = out / "libglue.so"
    done = native._run([zig, "cc", *TARGET, "-shared", "-nostdlib", "-ffreestanding", "-fno-stack-protector", "-fPIC",
                        "-O2", "-Wl,-soname,libglue.so", "-Wl,--no-undefined", *PAGE, host / "android" / "glue.c",
                        *stubs, "-o", glue], log, env=env)
    if done.returncode:
        raise NetworkError(f"building the Android activity failed: {done.stderr.strip()[-600:]}")
    return glue


def build(repo: Path, *, console: str = "n64", log=print, steps=STEPS, leave_out=(), library_c=None,
          library_names=None, function_headers=None, recomp=None, runtime_image=None, code_offsets=None,
          idle_random=None) -> tuple[Path, Path]:
    """Build the game for the PC (only what changed), then for Android: (the game's program, the activity library),
    in port/wasm/build/android/."""
    native.build(repo, console=console, log=log, steps=steps, leave_out=leave_out, library_c=library_c,
                 library_names=library_names, function_headers=function_headers, recomp=recomp, runtime_image=runtime_image,
                 code_offsets=code_offsets, idle_random=idle_random)
    repo = Path(repo).expanduser().resolve()
    host = Path(consoles.get(console).port_kit.wasm)
    if not (host / "android" / "glue.c").is_file():
        raise NetworkError(f"{consoles.get(console).name} has no Android host yet")
    native.Progress(log, steps).start(STEPS[-1])
    log("building the game for Android (64-bit ARM)")
    wabt = toolchains.ensure("wabt", log=log)
    out = repo / "port" / "wasm" / "build"
    rt = wabt / "share" / "wabt" / "wasm2c"
    units = [*sorted((out / "c").glob("game_*.c")), rt / "wasm-rt-impl.c", rt / "wasm-rt-mem-impl.c",
             rt / "wasm-rt-exceptions-impl.c", *(p for p in sorted(host.glob("*.c")) if p.name != "live.c"),
             *native.game_host(host, repo), host / "android" / "android.c",
             out / "funcs.c", out / "stubs.c", out / "interp.c"]
    program = native.cross_host(repo, "android", "Android", units, TARGET, FLAGS,
                                ["-static", *PAGE, "-lpthread", "-lm"], recomp, log)
    return program, build_glue(host, out / "android", log)


# ---------------------------------------------------------------- the manifest, as Android's binary XML

ANDROID_NS = "http://schemas.android.com/apk/res/android"
ATTR_IDS = {"label": 0x01010001, "name": 0x01010003, "hasCode": 0x0101000C, "exported": 0x01010010,
            "screenOrientation": 0x0101001E, "configChanges": 0x0101001F, "value": 0x01010024,
            "minSdkVersion": 0x0101020C, "versionCode": 0x0101021B, "versionName": 0x0101021C,
            "targetSdkVersion": 0x01010270, "required": 0x0101028E, "isGame": 0x010103F4,
            "extractNativeLibs": 0x010104EA}
T_STRING, T_INT, T_HEX, T_BOOL = 0x03, 0x10, 0x11, 0x12


def _manifest_tree(package: str, label: str, version: int) -> tuple:
    a = lambda name, kind, value: (True, name, kind, value)  # noqa: E731 - an android: attribute
    return ("manifest", [(False, "package", T_STRING, package), a("versionCode", T_INT, version),
                         a("versionName", T_STRING, str(version))], [
        ("uses-sdk", [a("minSdkVersion", T_INT, MIN_SDK), a("targetSdkVersion", T_INT, TARGET_SDK)], []),
        ("uses-feature", [a("name", T_STRING, "android.hardware.gamepad"), (True, "required", T_BOOL, False)], []),
        ("application", [a("label", T_STRING, label), a("hasCode", T_BOOL, False), a("isGame", T_BOOL, True),
                         a("extractNativeLibs", T_BOOL, True)], [
            ("activity", [a("name", T_STRING, "android.app.NativeActivity"), a("label", T_STRING, label),
                          a("exported", T_BOOL, True), a("screenOrientation", T_INT, 6),  # sensorLandscape
                          a("configChanges", T_HEX, 0xFF0)], [
                ("meta-data", [a("name", T_STRING, "android.app.lib_name"), a("value", T_STRING, "glue")], []),
                ("intent-filter", [], [
                    ("action", [a("name", T_STRING, "android.intent.action.MAIN")], []),
                    ("category", [a("name", T_STRING, "android.intent.category.LAUNCHER")], []),
                    ("category", [a("name", T_STRING, "android.intent.category.LEANBACK_LAUNCHER")], []),
                ]),
            ]),
        ]),
    ])



def _utf8_len(n: int) -> bytes:
    return bytes([n]) if n < 0x80 else bytes([0x80 | n >> 8, n & 0xFF])


def manifest(package: str, label: str, version: int = 1) -> bytes:
    """AndroidManifest.xml in Android's compiled form (what aapt2 writes): a string pool whose first strings are the
    android: attribute names, the resource map giving their ids, then the elements."""
    tree = _manifest_tree(package, label, version)
    attrs: list[str] = []
    others: list[str] = []

    def walk(node):
        tag, attributes, children = node
        for ns, name, kind, value in attributes:
            (attrs if ns else others).append(name)
            if kind == T_STRING:
                others.append(value)
        others.append(tag)
        for child in children:
            walk(child)
    walk(tree)
    attrs = sorted(set(attrs), key=lambda n: ATTR_IDS[n])
    strings = [*attrs, *dict.fromkeys(s for s in ["android", ANDROID_NS, *others] if s not in attrs)]
    index = {s: i for i, s in enumerate(strings)}

    data, offsets = b"", []
    for s in strings:
        offsets.append(len(data))
        raw = s.encode("utf-8")
        data += _utf8_len(len(s)) + _utf8_len(len(raw)) + raw + b"\0"
    data += b"\0" * (-len(data) % 4)
    head = 28 + 4 * len(strings)
    pool = struct.pack("<HHIIIIII", 0x0001, 28, head + len(data), len(strings), 0, 1 << 8, head, 0)
    pool += b"".join(struct.pack("<I", o) for o in offsets) + data
    resmap = struct.pack("<HHI", 0x0180, 8, 8 + 4 * len(attrs)) + b"".join(struct.pack("<I", ATTR_IDS[n]) for n in attrs)
    none, ns = 0xFFFFFFFF, index[ANDROID_NS]
    body = struct.pack("<HHIIIII", 0x0100, 16, 24, 1, none, index["android"], ns)

    def element(node):
        nonlocal body
        tag, attributes, children = node
        ordered = sorted(attributes, key=lambda x: (x[0], ATTR_IDS.get(x[1], 0)))
        out = b""
        for has_ns, name, kind, value in ordered:
            if kind == T_STRING:
                raw, value_data = index[value], index[value]
            else:
                raw, value_data = none, (0xFFFFFFFF if value else 0) if kind == T_BOOL else value
            out += struct.pack("<IIIHBBI", ns if has_ns else none, index[name], raw, 8, 0, kind, value_data)
        body += struct.pack("<HHIIIIIHHHHHH", 0x0102, 16, 36 + len(out), 1, none, none, index[tag], 20, 20,
                            len(ordered), 0, 0, 0) + out
        for child in children:
            element(child)
        body += struct.pack("<HHIIIII", 0x0103, 16, 24, 1, none, none, index[tag])
    element(tree)
    body += struct.pack("<HHIIIII", 0x0101, 16, 24, 1, none, index["android"], ns)
    content = pool + resmap + body
    return struct.pack("<HHI", 0x0003, 8, 8 + len(content)) + content


# ---------------------------------------------------------------- the signing key, made here

def _der(tag: int, content: bytes) -> bytes:
    n = len(content)
    size = bytes([n]) if n < 0x80 else (lambda b: bytes([0x80 | len(b)]) + b)(n.to_bytes((n.bit_length() + 7) // 8, "big"))
    return bytes([tag]) + size + content


def _der_int(v: int) -> bytes:
    return _der(0x02, v.to_bytes(v.bit_length() // 8 + 1, "big"))


def _der_oid(dotted: str) -> bytes:
    parts = [int(p) for p in dotted.split(".")]
    out = bytes([parts[0] * 40 + parts[1]])
    for p in parts[2:]:
        chunk = [p & 0x7F]
        while p := p >> 7:
            chunk.append(0x80 | p & 0x7F)
        out += bytes(reversed(chunk))
    return _der(0x06, out)


SEQ, NULL = 0x30, b"\x05\x00"
SHA256_RSA = _der(SEQ, _der_oid("1.2.840.113549.1.1.11") + NULL)
DIGEST_INFO = bytes.fromhex("3031300d060960864801650304020105000420")


def _probable_prime(bits: int) -> int:
    small = [p for p in range(3, 2000, 2) if all(p % q for q in range(3, int(p ** 0.5) + 1, 2))]
    while True:
        n = secrets.randbits(bits) | (3 << (bits - 2)) | 1
        if any(n % p == 0 for p in small):
            continue
        d, r = n - 1, 0
        while d % 2 == 0:
            d, r = d // 2, r + 1
        for _ in range(40):
            x = pow(secrets.randbelow(n - 3) + 2, d, n)
            if x in (1, n - 1):
                continue
            for _ in range(r - 1):
                x = pow(x, 2, n)
                if x == n - 1:
                    break
            else:
                break
        else:
            return n


def _rsa_sign(key: dict, message: bytes) -> bytes:
    n, d = int(key["n"], 16), int(key["d"], 16)
    size = (n.bit_length() + 7) // 8
    t = DIGEST_INFO + hashlib.sha256(message).digest()
    em = b"\x00\x01" + b"\xff" * (size - len(t) - 3) + b"\x00" + t
    return pow(int.from_bytes(em, "big"), d, n).to_bytes(size, "big")


def public_key_der(key: dict) -> bytes:
    rsa = _der(SEQ, _der_int(int(key["n"], 16)) + _der_int(int(key["e"], 16)))
    return _der(SEQ, _der(SEQ, _der_oid("1.2.840.113549.1.1.1") + NULL) + _der(0x03, b"\0" + rsa))


def new_key(bits: int = 2048) -> dict:
    """An RSA key and a self-signed certificate for it (what Android checks an APK's signature with)."""
    e = 65537
    while True:
        p, q = _probable_prime(bits // 2), _probable_prime(bits // 2)
        phi = (p - 1) * (q - 1)
        if p != q and phi % e:
            break
    key = {"n": f"{p * q:x}", "e": f"{e:x}", "d": f"{pow(e, -1, phi):x}"}
    name = _der(SEQ, _der(0x31, _der(SEQ, _der_oid("2.5.4.3") + _der(0x0C, b"decompdecomp export"))))
    validity = _der(SEQ, _der(0x17, b"260101000000Z") + _der(0x18, b"20760101000000Z"))
    tbs = _der(SEQ, _der(0xA0, _der_int(2)) + _der_int(secrets.randbits(63)) + SHA256_RSA + name + validity + name
               + public_key_der(key))
    cert = _der(SEQ, tbs + SHA256_RSA + _der(0x03, b"\0" + _rsa_sign(key, tbs)))
    return key | {"certificate": cert.hex()}


def signing_key(folder: Path | None = None) -> dict:
    """The key every Android export is signed with, made once and kept in the data folder (.decomp/), so a new export
    of a game installs over the one before it."""
    if folder is None:
        from ...app import edition
        folder = edition.home_dir() / ".decomp"
    path = Path(folder) / "android-signing-key.json"
    if path.is_file():
        return json.loads(path.read_text(encoding="utf-8"))
    key = new_key()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(key), encoding="utf-8")
    try:
        path.chmod(0o600)
    except OSError:
        pass
    return key


# ---------------------------------------------------------------- APK Signature Scheme v2

def _lp(data: bytes) -> bytes:
    return struct.pack("<I", len(data)) + data


def _chunked_digest(sections: list[bytes]) -> bytes:
    chunks = [s[i:i + (1 << 20)] for s in sections for i in range(0, len(s), 1 << 20)]
    digests = b"".join(hashlib.sha256(b"\xa5" + struct.pack("<I", len(c)) + c).digest() for c in chunks)
    return hashlib.sha256(b"\x5a" + struct.pack("<I", len(chunks)) + digests).digest()


def sign(apk: bytes, key: dict) -> bytes:
    """`apk` (a zip without a comment) with an APK Signing Block holding a v2 signature (RSA PKCS#1 v1.5, SHA-256),
    put before its central directory."""
    eocd = apk.rindex(b"PK\x05\x06")
    cd_size, cd_offset = struct.unpack_from("<II", apk, eocd + 12)
    entries, central, end = apk[:cd_offset], apk[cd_offset:eocd], bytearray(apk[eocd:])
    digest = _chunked_digest([entries, central, bytes(end)])  # the EOCD as it is: its offset is where the block goes
    algorithm = 0x0103
    cert = bytes.fromhex(key["certificate"])
    signed = _lp(_lp(struct.pack("<I", algorithm) + _lp(digest))) + _lp(_lp(cert)) + _lp(b"")
    signer = _lp(signed) + _lp(_lp(struct.pack("<I", algorithm) + _lp(_rsa_sign(key, signed)))) + _lp(public_key_der(key))
    value = _lp(_lp(signer))
    pair = struct.pack("<Q", 4 + len(value)) + struct.pack("<I", 0x7109871A) + value
    size = len(pair) + 8 + 16
    block = struct.pack("<Q", size) + pair + struct.pack("<Q", size) + b"APK Sig Block 42"
    struct.pack_into("<I", end, 16, cd_offset + len(block))
    return entries + block + central + bytes(end)


# ---------------------------------------------------------------- the package

def package(program: Path, glue: Path, dest: Path, title: str, rom_file: Path | None, key: dict | None = None,
            version: int = 1, touch_layout: dict | None = None) -> Path:
    """The APK in `dest` (replaced): <Folder>.apk, signed, holding the game, the activity and the user's ROM, and a
    README."""
    if rom_file is None:
        raise NetworkError("the Android export holds your ROM, and this project has none to put in it")
    folder = _folder(title)
    if dest.exists():
        shutil.rmtree(dest)
    dest.mkdir(parents=True)
    unsigned = dest / (folder + ".unsigned.apk")
    with zipfile.ZipFile(unsigned, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("AndroidManifest.xml", manifest(package_name(title), title, version))
        z.write(glue, "lib/arm64-v8a/libglue.so")
        z.write(program, "lib/arm64-v8a/libgame.so")
        z.write(rom_file, "lib/arm64-v8a/librom.so")
        z.writestr("lib/arm64-v8a/libtouch.so", touch.pack(touch_layout))  # the on-screen controls (touch.py)
    apk = dest / (folder + ".apk")
    apk.write_bytes(sign(unsigned.read_bytes(), key or signing_key()))
    unsigned.unlink()
    heading = f"{title} for Android"
    (dest / "README.txt").write_text(README.format(title=title, apk=apk.name, underline="=" * len(heading),
                                                   package=package_name(title)), encoding="utf-8", newline="\n")
    return dest


README = """{title} for Android
{underline}

The game, compiled for 64-bit ARM Android (8.0 or newer: the Retroid Pocket 2S, 3, 3+, 4, 4 Pro, 5, Mini, Flip and
Flip 2, and other Android handhelds) from its decompilation. {apk} holds your own ROM, copied from your project: it's
for your own device, so keep it to yourself.

Install
-------

1. Copy {apk} to the device (a USB cable, a microSD card or the network).
2. Open it in the device's file manager and allow installing apps from that app when Android asks. (Or, with USB
   debugging on: adb install {apk}.)
3. Start {title} from the app list.

Exporting again and installing the new APK replaces the old one and keeps your saves (the app's id is {package},
signed with the key in your decompdecomp data folder).

Buttons
-------

A is A, B, X and Y are B, the left stick and the d-pad steer, the right stick is the C buttons, L1 is L, R1 is R, L2
and R2 are Z, START is START, SELECT is C-down. BACK quits; the game's own saves are kept by the app.

Without a controller, the touch controls on the screen play it (set them up in decompdecomp's Porting tab, Touch
controls); they can hide while a controller is used.

If it closes at once, the game's log is play.log in the app's private files (adb shell run-as {package} cat
files/play.log), and `adb logcat -s decompdecomp` shows the app's side.
"""


def instructions(dest: Path, title: str) -> list[str]:
    apk = dest / (_folder(title) + ".apk")
    return [f"Copy {apk} to your Retroid Pocket (or another Android 8.0+ device).",
            "Open it in the file manager and allow installing apps when Android asks.",
            f"Start {title} from the app list."]
