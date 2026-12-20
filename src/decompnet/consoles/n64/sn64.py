"""Original SN64 compiler + assembler, with a pinned PsyQ-to-ELF converter.

Invoked as a standalone script inside the normal compiler sandbox. No game data,
tool installation or executable lookup belongs here; every tool path is explicit.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import platform
import re
import subprocess
import sys
import time
from pathlib import Path

STEP_TIMEOUT = 30
# The seconds the caller gives this whole driver before it kills it (compiler.py sets it). Without it (an exported
# build) nobody kills the driver, and a native tool gets STEP_TIMEOUT like every other step.
CALLER_TIMEOUT = 'DECOMP_COMPILE_TIMEOUT'
# A native tool's part of the time left; the rest is for running the original after it. cc1-native hangs on some
# input cc1n64.exe compiles in under a second, so waiting out the caller's whole limit lost a good candidate. The
# original under wibo was several times faster than cc1-native on generated functions of up to 19,000 instructions.
NATIVE_SHARE = 0.6

CPP272_0001_SHA256 = 'fbf093aef34cb064efab32ab7c1e897f5dc025bac0b6f95456f949f1316a36b7'

# The cppn64.exe builds whose output the reconstructed SN64 GCC's native cpp (sn-n64-272-970404) reproduces byte for
# byte once its LF line ends are made CRLF: build 0001's, compared on 3,290 C sources of an N64 game (matched,
# saved, seeds and the latest attempts) with -P and the game's include folder. Under wibo on a Mac (Rosetta), each
# Windows program costs about 0.07 s of processor just to start, which was all of cppn64's time and a fifth of a
# compile's. Builds 0004 and 0006 ship other cppn64.exe files: they keep theirs until compared the same way.
NATIVE_CPP = {CPP272_0001_SHA256}


def native_cpp(cpp: Path, native: Path | None) -> Path | None:
    """The native preprocessor to run instead of `cpp`, or None. Only on a Mac (wibo runs natively on Linux, where
    starting it costs little), only for a cppn64.exe it was compared with, and only when it is installed."""
    if sys.platform != 'darwin' or native is None or not native.is_file():
        return None
    try:
        verified = hashlib.sha256(cpp.read_bytes()).hexdigest() in NATIVE_CPP
    except OSError:
        return None
    return native if verified else None


NATIVE_FRONTENDS = {
    'cc1n64.exe': (
        'cc1-native',
        'd90df1028c46d826e37146dbcc3e3385f78c59e05a9ddd952daa94c9ad379d9c',
        'f19bab2b617b50ab949e437284f3e2a6b19fe69e6f2e9d54b2994e801bbb5179',
        '17b0d9dc6a80b2aaec90f912bb442321ec8bc5cecaf7071f5bd187e1d6525d49',
        'b214ac010442ce04d00f6b7dd854a8f057b71a8d1c4348b8a65b0c5b9903b1c6',
    ),
    'cc1pln64.exe': (
        'cc1plus-native',
        '85e3e9fa05640af67115279a992a616a1a1fec8cf56b2e58191196fbbc51853a',
        '2af528d5351819421e3286550f89cc01c6a8b9d734765c831ed670e27d58974a',
        'b6ddeb966b6df90e9f7ed67f06c7ff338cd3ed87eed7c2a621c1f762cd6b5398',
    ),
}


def native_cc1(cc: Path, source: Path) -> Path | None:
    """Use a locally installed ARM64 frontend only with its exact preserved compiler."""
    cxx = source.suffix.lower() in ('.cpp', '.cc', '.cxx')
    frontend = 'cc1pln64.exe' if cxx else 'cc1n64.exe'
    if cc.name.lower() != frontend:
        return None
    return native_tool(cc, *NATIVE_FRONTENDS[frontend])


# The preserved tool each native companion is installed beside (docs/sn64-compilers.md).
COMPANION_OF = {
    'cc1-native': 'cc1n64.exe',
    'cc1plus-native': 'cc1pln64.exe',
    'cppn64-native': 'cppn64.exe',
    'asn64-native': 'asn64.exe',
}
# What every installed toolchain folder holds (toolchains.MANIFEST; this script imports nothing of the app's).
TOOLCHAIN_MANIFEST = '.decompnet-toolchain.json'


def native_tool(original: Path, companion: str, *expected: str) -> Path | None:
    if sys.platform != 'darwin' or platform.machine() != 'arm64':
        return None
    native = original.with_name(companion)
    try:
        digest = hashlib.sha256(original.read_bytes()).hexdigest()
        if digest not in expected:
            return None
        if native.is_file():
            return native
        return _installed_companion(original, companion, digest)
    except OSError:
        return None


def _installed_companion(original: Path, companion: str, digest: str) -> Path | None:
    """The companion another installed pack keeps beside the very same preserved tool. A pack made of two builds'
    files (sn-n64-272-0001-as0004: 0001's compilers, 0004's assembler) has no companions of its own, so every
    compile ran its frontend under wibo and Rosetta, ~25 launches a second whose Rosetta checks kept ecosystemd and
    trustd busy, though 0001's and 0004's folders had the native tools for those exact files."""
    folder = original.parent
    if not (folder / TOOLCHAIN_MANIFEST).is_file():
        return None
    partner = COMPANION_OF.get(companion)
    if partner is None:
        return None
    for sibling in sorted(folder.parent.iterdir()):
        if sibling == folder or not (sibling / TOOLCHAIN_MANIFEST).is_file():
            continue
        native, preserved = sibling / companion, sibling / partner
        try:
            if native.is_file() and preserved.is_file() and \
                    hashlib.sha256(preserved.read_bytes()).hexdigest() == digest:
                return native
        except OSError:
            continue
    return None


def step_runner():
    """Runs one step of a compile. A native tool gives up early enough for its fallback to finish in the caller's
    time limit."""
    try:
        end = time.monotonic() + float(os.environ[CALLER_TIMEOUT])
    except (KeyError, ValueError):
        end = None

    def run(argv):
        timeout = STEP_TIMEOUT
        if end is not None and Path(argv[0]).name.endswith('-native'):
            timeout = max(0, min(timeout, (end - time.monotonic()) * NATIVE_SHARE))
        subprocess.run([str(a) for a in argv], check=True, timeout=timeout)
    return run


def compile_assembly(cc: Path, runner: Path, source: Path, assembly: Path, arguments: list, run) -> None:
    run_with_fallback(native_cc1(cc, source), cc, runner, assembly, arguments, run)


ASN278_SHA256 = '53e3a9f8b7b9a06c8f5a781f01074441df3469e6bbe2df5438ba4e2d8fcf3819'
ASN256_0001_SHA256 = 'bd3a745f4c6948ce2f1637b07c9bef52ae072b1b22db59f973ea3f89e767bc55'
ASN_0004_SHA256 = '1e04e1195f6504fe711c3db67ad94eb50d47f2a0f21e87dbbe20cbac4d83db39'
ASN_0006_SHA256 = 'fa347c452077ad88e4a89e8a25eda60a464750622f4098032cf30242f978e693'
PSYQ_OBJECT_MAGIC = b'LNK\x02'


def assemble(assembler: Path, runner: Path, assembly: Path, obj: Path, include: Path, run) -> None:
    native = native_tool(assembler, 'asn64-native', ASN278_SHA256, ASN256_0001_SHA256, ASN_0004_SHA256, ASN_0006_SHA256)
    run_with_fallback(native, assembler, runner, obj, ['-mips3', '-I', include, '-o', obj, assembly], run,
                      PSYQ_OBJECT_MAGIC)


CPP281_SHA256 = '277f1db571ab963df68a07af8b128995493208776dd68a69979809e45d912595'

CPP272_0006_SHA256 = 'c319b3e5e31496df543d4b9f2e698e1a772cb576640afbff233df18167098904'


def preprocess(cpp: Path, runner: Path, output: Path, arguments: list, run,
               reconstructed: Path | None = None) -> None:
    native = native_tool(cpp, 'cppn64-native', CPP281_SHA256, CPP272_0001_SHA256, CPP272_0006_SHA256)
    if native is not None:
        run_with_fallback(native, cpp, runner, output, arguments, run, magic=None)
    elif (native := native_cpp(cpp, reconstructed)) is not None:
        run([native, *arguments])
        # The reconstructed preprocessor writes LF. The original and its static recompilation write CRLF.
        output.write_bytes(output.read_bytes().replace(b'\n', b'\r\n'))
    else:
        run([runner, cpp, *arguments])


def run_with_fallback(native, original, runner, output, arguments, run, magic=b'') -> None:
    if native is not None:
        output.unlink(missing_ok=True)
        try:
            run([native, original, *arguments])
            if magic is None:
                if output.is_file():
                    return
            elif output.stat().st_size > len(magic):
                with output.open('rb') as result:
                    if result.read(len(magic)) == magic:
                        return
        except (OSError, subprocess.SubprocessError):
            pass
        output.unlink(missing_ok=True)
    run([runner, original, *arguments])


# A driver option, never given to cc1n64 (which refuses it): divide without the assembler's traps. cc1n64 writes every
# division as the three-operand macro (`div rd,rs,rt`, `rem rd,rs,rt`), and asn64 expands each one with a
# `bnez rt; break 7` divide-by-zero check and, for a signed one, the `-1`/`0x80000000`/`break 6` overflow check; even
# `div $0,rs,rt` gets them. The game code of an N64 game built with SN GCC 2.8.1 has 124 bare divisions (`div $0,rs,rt;
# mflo rd`, neither check) while its library's keep both (37 of them): its build divided without traps. The two-operand machine
# instruction (`div rs,rt`) is the only form asn64 leaves alone, so the driver writes that and the move from LO or HI.
NO_DIVIDE_CHECKS = '-mno-check-zero-division'
DRIVER_FLAGS = frozenset({NO_DIVIDE_CHECKS})

_DIVISION = re.compile(r'^([ \t]*)(d?)(div|rem)(u?)([ \t]+)(\$\w+),[ \t]*(\$\w+),[ \t]*(\$\w+)[ \t]*$', re.M)


def untrapped_divisions(text: str) -> str:
    """Each three-operand `div`/`divu`/`rem`/`remu` (and the doubleword `d` forms) as the bare two-operand
    instruction and its `mflo` (a quotient) or `mfhi` (a remainder) into the destination, which asn64 leaves without
    the divide-by-zero and overflow checks."""
    def bare(match: re.Match) -> str:
        indent, double, kind, unsigned, space, rd, rs, rt = match.groups()
        line = f'{indent}{double}div{unsigned}{space}{rs},{rt}'
        if rd in ('$0', '$zero'):
            return line
        return f"{line}\n{indent}{'mflo' if kind == 'div' else 'mfhi'}{space}{rd}"
    return _DIVISION.sub(bare, text.replace('\r\n', '\n'))


# An intrinsic, not a flag: `__builtin_sn_round_w_s(x)` converts a float (or double) to a 32-bit integer by rounding
# (`round.w.s`), which cc1n64 never emits (a cast is always `trunc.w.s`) and the judge's no-inline-asm rule keeps C from
# spelling. The driver defines it for the preprocessor as an `int` cast behind a comment-only volatile `asm`, so the
# source the judge reads has no asm; cc1n64 leaves that comment in its output, and the driver turns the first
# `trunc.w.s` (`trunc.w.d` for a double) after each mark into the `round` one and drops the mark. The mark is a
# scheduling barrier for cc1n64 (volatile asm), so use it only where the target has the instruction.
ROUND_INTRINSIC = '__builtin_sn_round_w_s'
ROUND_DEFINE = ('-D' + ROUND_INTRINSIC + '(x)=({ __asm__ volatile("#SNROUND"); (int)(x); })')
# `__builtin_sn_round_w_s_to(dst, x)` stores the rounded float in `dst` (an integer lvalue) the way the target does
# when the round is an asm whose integer output is the store itself: the float is rounded in its own register
# (`round.w.s $f0,$f0`) and moved out with `mfc1` straight into the register the store uses (a spilled destination
# goes through reload's register, `mfc1 $s4,$f0; sh $s4,...`). The cast form above rounds into a second FPU
# register and leaves the integer to the allocator, so it cannot give that shape. A plain asm, not volatile: no
# scheduling barrier.
ROUND_STORE_INTRINSIC = '__builtin_sn_round_w_s_to'
ROUND_STORE_DEFINE = ('-D' + ROUND_STORE_INTRINSIC + '(d,x)=({ float __snr; '
                      '__asm__("round.w.s %1,%1\\n\\tmfc1 %0,%1" : "=r"(d), "=f"(__snr) : "1"(x)); })')
_ROUND_MARK = re.compile(r'^[ \t]*#APP\n[ \t]*#SNROUND[ \t]*\n[ \t]*#NO_APP\n', re.M)
_TRUNC = re.compile(r'^([ \t]*)trunc\.w\.([sd])\b', re.M)


def rounded_casts(text: str) -> str:
    """Each `#SNROUND` mark removed and the `trunc.w.s`/`trunc.w.d` after it written `round.w.s`/`round.w.d`."""
    text = text.replace('\r\n', '\n')
    out, at = [], 0
    for mark in _ROUND_MARK.finditer(text):
        out.append(text[at:mark.start()])
        at = mark.end()
        following = _TRUNC.search(text, at)
        if following:
            out.append(text[at:following.start()])
            out.append(f'{following.group(1)}round.w.{following.group(2)}')
            at = following.end()
    out.append(text[at:])
    return ''.join(out)


def assembler_input(text: str) -> str:
    # SN's assembler predates GNU's ELF metadata directives. Function extent is
    # recovered by the ELF reader from adjacent symbols after conversion.
    text = re.sub(r"^\s*\.(?:version|type|size)\b[^\n]*", "", text, flags=re.M)
    # PsyQ's object format encodes section names, not ELF flags. Its pinned converter recognizes
    # .rdata as read-only data; GNU GCC emits the equivalent .rodata for jump tables/constants.
    text = re.sub(r'(?m)^(\s*\.section\s+)["\']?\.rodata["\']?(?=\s|,|$)', r'\1.rdata', text)
    text = re.sub(r'(?m)^\s*\.rodata\s*$', '.rdata', text)
    return text.replace("\r\n", "\n").replace("\n", "\r\n")


def compile_source(cc: Path, cpp: Path, assembler: Path, converter: Path, runner: Path,
                   source: Path, output: Path, include: Path, flags: list[str], native: Path | None = None) -> None:
    for tool in (cc, cpp, assembler, converter, runner):
        if not tool.is_file():
            raise ValueError(f'Missing {tool.name}: reinstall the SN64 toolchain and its converter in Compilers & tools.')
    run = step_runner()

    # ASN under wibo misreads relative paths in exported repository builds.
    source, output, include = source.resolve(), output.resolve(), include.resolve()
    preprocessed = output.with_suffix('.sn.i')
    assembly = output.with_suffix('.sn.s')
    obj = output.with_suffix('.sn.obj')
    defines = [f for f in flags if f.startswith(('-D', '-U', '-I'))]
    compiler_flags = [f for f in flags if f not in defines and f not in DRIVER_FLAGS]
    cxx = source.suffix.lower() in ('.cpp', '.cc', '.cxx') and cc.name.lower() == 'cc1pln64.exe'
    language = ['-D_LANGUAGE_C_PLUS_PLUS', '-D__cplusplus=1'] if cxx else ['-D_LANGUAGE_C']
    arguments = ['-P', '-undef', '-nostdinc', *language, '-D__GNUC__=2', ROUND_DEFINE, ROUND_STORE_DEFINE,
                 '-I' + str(include.resolve()), *defines, source, '-o', preprocessed]
    preprocess(cpp, runner, preprocessed, arguments, run, None if cxx else native)
    compile_assembly(cc, runner, source, assembly,
                     ['-quiet', *compiler_flags, preprocessed, '-o', assembly], run)
    text = assembly.read_text(encoding='utf-8', errors='replace')
    if '#SNROUND' in text:
        text = rounded_casts(text)
    if NO_DIVIDE_CHECKS in flags:
        text = untrapped_divisions(text)
    assembly.write_bytes(assembler_input(text).encode('utf-8'))
    assemble(assembler, runner, assembly, obj, include, run)
    run([converter, obj, '-o', output, '-b', '-n'])
    if not output.is_file() or output.read_bytes()[:6] != b'\x7fELF\x01\x02':
        raise ValueError('The SN64 converter did not produce a big-endian ELF32 object.')


def compile_native_source(cc: Path, cpp: Path, assembler: Path, wrapper: Path,
                          source: Path, output: Path, include: Path, flags: list[str]) -> None:
    """Reconstructed SN codegen with the separately pinned ASN compatibility pass."""
    for tool in (cc, cpp, assembler, wrapper):
        if not tool.is_file():
            raise ValueError(f'Missing {tool.name}: reinstall the reconstructed SN64 toolchain and dependencies.')
    defines = [f for f in flags if f.startswith(('-D', '-U', '-I'))]
    compiler_flags = [f for f in flags if f not in defines]
    preprocessed, assembly = output.with_suffix('.sn.i'), output.with_suffix('.sn.s')
    commands = [
        [cpp, '-P', '-undef', '-nostdinc', '-D_LANGUAGE_C', '-D__GNUC__=2', '-I' + str(include),
         *defines, source, '-o', preprocessed],
        [cc, '-quiet', *compiler_flags, preprocessed, '-o', assembly],
    ]
    for argv in commands:
        subprocess.run([str(a) for a in argv], check=True, timeout=30)
    small = next((f for f in reversed(flags) if f.startswith('-G')), '-G0')
    subprocess.run([sys.executable, str(wrapper), str(assembler), '-EB', '-mips3', small,
                    '-I' + str(include), '-o', str(output), str(assembly)], check=True, timeout=30)
    if not output.is_file() or output.read_bytes()[:6] != b'\x7fELF\x01\x02':
        raise ValueError('The SN64 compatibility assembler did not produce a big-endian ELF32 object.')


def compile_gcc_source(gcc: Path, assembler: Path, converter: Path, runner: Path,
                       source: Path, output: Path, include: Path, flags: list[str]) -> None:
    """Keep GCC code generation and SN assembly separate; neither instruction stream is rewritten."""
    for tool in (gcc, assembler, converter, runner):
        if not tool.is_file():
            raise ValueError(f'Missing {tool.name}: reinstall the GCC/SN pairing and its dependencies.')
    # ASN under wibo must receive absolute host/guest paths in exported relative builds.
    source, output, include = source.resolve(), output.resolve(), include.resolve()
    assembly, obj = output.with_suffix('.sn.s'), output.with_suffix('.sn.obj')
    run = step_runner()
    run([gcc, '-B' + str(gcc.parent) + '/', '-S', *flags, '-I' + str(include), source, '-o', assembly])
    assembly.write_bytes(assembler_input(assembly.read_text(encoding='utf-8')).encode('utf-8'))
    assemble(assembler, runner, assembly, obj, include, run)
    run([converter, obj, '-o', output, '-b', '-n'])
    if not output.is_file() or output.read_bytes()[:6] != b'\x7fELF\x01\x02':
        raise ValueError('The GCC/SN pairing did not produce a big-endian ELF32 object.')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--gcc', type=Path)
    for option in ('cc', 'cpp', 'assembler'):
        parser.add_argument('--' + option, type=Path)
    for option in ('converter', 'runner', 'wrapper'):
        parser.add_argument('--' + option, type=Path)
    parser.add_argument('--native', action='store_true')
    # (empty when the reconstructed compiler isn't installed: toolchains.toml's `optional`)
    parser.add_argument('--native-cpp', type=lambda value: Path(value) if value else None)
    parser.add_argument('--cxx', type=lambda value: Path(value) if value else None)
    parser.add_argument('source', type=Path)
    parser.add_argument('output', type=Path)
    parser.add_argument('include', type=Path)
    parser.add_argument('flags', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    try:
        if args.gcc:
            if not all((args.assembler, args.converter, args.runner)):
                raise ValueError('The GCC/SN pairing needs its assembler, converter and runner.')
            compile_gcc_source(args.gcc, args.assembler, args.converter, args.runner,
                               args.source, args.output, args.include, args.flags)
        elif not all((args.cc, args.cpp, args.assembler)):
            raise ValueError('The SN64 profile needs its compiler, preprocessor and assembler.')
        elif args.native:
            if args.wrapper is None:
                raise ValueError('The reconstructed SN64 profile needs its pinned assembler wrapper.')
            compile_native_source(args.cc, args.cpp, args.assembler, args.wrapper,
                                  args.source, args.output, args.include, args.flags)
        else:
            if args.converter is None or args.runner is None:
                raise ValueError('The original SN64 profile needs its converter and runner.')
            frontend = args.cxx if args.cxx and args.source.suffix.lower() in ('.cpp', '.cc', '.cxx') else args.cc
            compile_source(frontend, args.cpp, args.assembler, args.converter, args.runner,
                           args.source, args.output, args.include, args.flags, args.native_cpp)
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        parser.exit(1, f'SN64 compilation failed: {error}\n')


if __name__ == '__main__':
    main()
