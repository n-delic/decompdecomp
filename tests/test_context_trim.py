"""Tests for verified minimal `context.h` trimming (`decompnet.app.context_trim`)."""

from __future__ import annotations

import json
import shutil
import time
import types
from pathlib import Path

import pytest

from decompnet import compiler, toolchains
from decompnet.app import context_trim, deep_judge_plan
from decompnet.compiler import CompileResult


def _synthetic_large_header(n_externs: int = 2000) -> str:
    """Build a realistic >100 KB N64-style `context.h` with structs, typedefs, defines, static inlines, and many externs."""
    parts = [
        '#ifndef CONTEXT_H\n',
        '#define CONTEXT_H\n',
        'typedef signed char s8;\n',
        'typedef unsigned char u8;\n',
        'typedef signed short s16;\n',
        'typedef unsigned short u16;\n',
        'typedef signed int s32;\n',
        'typedef unsigned int u32;\n',
        'typedef float f32;\n',
        'struct Vec3f {\n    f32 x;\n    f32 y;\n    f32 z;\n};\n',
        'union WordBits {\n    u32 u;\n    f32 f;\n};\n',
        'enum Mode {\n    MODE_IDLE = 0,\n    MODE_ACTIVE = 1\n};\n',
        '#define CALL_HELPER(x) helper_from_macro(x)\n',
        'extern s32 helper_from_macro(s32 x);\n',
        'extern s32 g_static_inline_ref;\n',
        'static inline s32 add_bias(s32 x) {\n    return x + g_static_inline_ref;\n}\n',
        'extern s32 g_asm_symbol;\n',
        'extern s32 func_80001234(s32 x);\n',
        'extern void (*g_used_cb)(s32 a, s32 b);\n',
        'extern void (*g_unused_cb)(s32 a, s32 b);\n',
        'extern s32 g_used_global;\n',
    ]
    for i in range(n_externs):
        parts.append(f'extern s32 unused_func_{i:04d}(struct Vec3f *pos, s32 flags, u32 mask, f32 scale);\n')
        if i % 3 == 0:
            parts.append(f'extern u8 D_801{i:05X}[16];\n')
    parts.append('#endif\n')
    return ''.join(parts)


def test_trim_header_keeps_referenced_symbols_and_all_structural_constructs():
    header = _synthetic_large_header(500)
    assert len(header) > 30_000

    t0 = time.perf_counter()
    trimmed = context_trim.trim_header(
        header,
        seed_texts=(
            's32 my_func(s32 a) { g_used_cb(a, g_used_global); return add_bias(a); }',
            'lw $v0, g_asm_symbol($gp)\njal func_80001234',
        ),
        extra_identifiers=('my_func', 'func_80001000'),
    )
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    # Fast in pure Python and dramatically smaller
    assert elapsed_ms < 100.0
    assert len(trimmed) < len(header) * 0.15

    # All structural definitions and preprocessor directives kept
    for expected in (
        '#ifndef CONTEXT_H',
        '#define CONTEXT_H',
        '#endif',
        'typedef signed int s32;',
        'struct Vec3f {',
        'union WordBits {',
        'enum Mode {',
        '#define CALL_HELPER(x) helper_from_macro(x)',
        'static inline s32 add_bias(s32 x)',
    ):
        assert expected in trimmed

    # Referenced externs (from best_source, asm, #define, static inline) kept
    for expected in (
        'extern s32 helper_from_macro(s32 x);',
        'extern s32 g_static_inline_ref;',
        'extern s32 g_asm_symbol;',
        'extern s32 func_80001234(s32 x);',
        'extern void (*g_used_cb)(s32 a, s32 b);',
        'extern s32 g_used_global;',
    ):
        assert expected in trimmed

    # Unreferenced externs dropped
    assert 'g_unused_cb' not in trimmed
    assert 'unused_func_0000' not in trimmed
    assert 'unused_func_0499' not in trimmed
    assert 'D_80100000' not in trimmed


def test_trim_header_tricky_c_syntax_edge_cases():
    padding = ''.join(f'extern int pad_fn_{i:04d}(int a, int b, int c);\n' for i in range(250))
    header = (
        '#ifdef __cplusplus\n'
        'extern "C" {\n'
        '#endif\n'
        '#define DECL_MACRO(x) int x\n'
        'extern DECL_MACRO(macro_declared);\n'
        # Multi-line extern with comments inside (unused -> dropped)
        'extern s32 /* mid comment */\n'
        'unused_multiline(\n'
        '    s32 a, // arg 1\n'
        '    void (*cb)(int, int)\n'
        ');\n'
        # Multi-line extern (used -> kept)
        'extern s32\n'
        'used_multiline(\n'
        '    s32 a,\n'
        '    s32 b\n'
        ');\n'
        # Complex function pointers & nested declarators
        'extern void (*unused_fp_arr[4])(int, void *);\n'
        'extern void (*used_fp_arr[4])(int, void *);\n'
        'extern int (*(*unused_fp_nested)(int))(int);\n'
        'extern int (*(*used_fp_nested)(int))(int);\n'
        'extern void (*unused_ret_fp(int x))(int);\n'
        'extern void (*used_ret_fp(int x))(int);\n'
        # Multi-declarator extern
        'extern s32 multi_a, *multi_b, multi_c[8];\n'
        'extern s32 keep_a, *keep_b, keep_c[8];\n'
        # Extern inside #ifdef
        '#ifdef FEATURE_X\n'
        'extern int inside_ifdef_unused;\n'
        'extern int inside_ifdef_used;\n'
        '#endif\n'
        # Extern spanning preprocessor directives (must ALWAYS be kept)
        '#ifdef USE_LONG\n'
        'extern long\n'
        '#else\n'
        'extern int\n'
        '#endif\n'
        'split_across_pp;\n'
        # Extern with inline struct body (must ALWAYS be kept)
        'extern struct InlineStruct { int field; } g_inline_struct;\n'
        # Extern with initializer (definition -> must ALWAYS be kept)
        'extern int g_extern_with_init = 42;\n'
        # Transitive sizeof/array dependency
        'extern u8 g_trans_dep[16];\n'
        'extern u8 g_trans_used[sizeof(g_trans_dep)];\n'
        + padding +
        '#ifdef __cplusplus\n'
        '}\n'
        '#endif\n'
    )
    trimmed = context_trim.trim_header(
        header,
        seed_texts=(
            'void f(void) { used_multiline(1, 2); used_fp_arr[0](0, 0); used_fp_nested(1); '
            'used_ret_fp(1); keep_b = 0; inside_ifdef_used = 1; g_trans_used[0] = 0; }',
        ),
    )

    # Kept items
    assert 'extern "C" {' in trimmed
    assert 'extern DECL_MACRO(macro_declared);' in trimmed
    assert 'used_multiline(' in trimmed
    assert 'used_fp_arr' in trimmed
    assert 'used_fp_nested' in trimmed
    assert 'used_ret_fp' in trimmed
    assert 'keep_a, *keep_b, keep_c[8];' in trimmed
    assert 'inside_ifdef_used' in trimmed
    assert 'split_across_pp;' in trimmed
    assert 'struct InlineStruct { int field; } g_inline_struct;' in trimmed
    assert 'g_extern_with_init = 42;' in trimmed
    assert 'g_trans_dep[16];' in trimmed
    assert 'g_trans_used[sizeof(g_trans_dep)];' in trimmed
    assert '#ifdef FEATURE_X' in trimmed
    assert '#endif' in trimmed

    # Dropped items
    assert 'unused_multiline' not in trimmed
    assert 'unused_fp_arr' not in trimmed
    assert 'unused_fp_nested' not in trimmed
    assert 'unused_ret_fp' not in trimmed
    assert 'multi_a' not in trimmed
    assert 'inside_ifdef_unused' not in trimmed
    assert 'pad_fn_0000' not in trimmed


def test_trim_header_respects_size_and_savings_thresholds():
    small = 'extern int a;\nextern int b;\n'
    assert context_trim.trim_header(small, seed_texts=('int f() { return 0; }',)) == small

    # Large header with almost no externs -> savings < 20% and < 2048 bytes -> returned unchanged
    big_structs = ''.join(f'struct S{i:03d} {{ int x; int y; }};\n' for i in range(400))
    header = big_structs + 'extern int tiny_unused;\n'
    assert len(header) >= context_trim.MIN_TRIM_BYTES
    assert context_trim.trim_header(header, seed_texts=('int f() { return 0; }',)) == header


def test_verified_header_opt_out_caching_and_fallbacks(monkeypatch):
    context_trim.clear_cache()
    header = _synthetic_large_header(300)
    source = 's32 my_func(s32 a) { return a + g_used_global; }\n'
    inv = object()

    # 1. Opt-out via DECOMP_TRIM_CONTEXT=off
    calls = []

    def fake_compile(invocation, hdr, src):
        calls.append(len(hdr))
        return CompileResult(True, b'\x7fELF-same', '', 'c')

    monkeypatch.setenv('DECOMP_TRIM_CONTEXT', 'off')
    assert context_trim.verified_header(
        inv, header, project_id=1, fn_id=10, fn_name='my_func', best_source=source, compile_fn=fake_compile,
    ) == header
    assert calls == []

    # 2. Empty best_source falls back without compiling
    monkeypatch.delenv('DECOMP_TRIM_CONTEXT', raising=False)
    assert context_trim.verified_header(
        inv, header, project_id=1, fn_id=10, fn_name='my_func', best_source='   ', compile_fn=fake_compile,
    ) == header
    assert calls == []

    # 3. Matching object bytes -> verified once and cached for repeated calls (e.g. profile checks)
    res1 = context_trim.verified_header(
        inv, header, project_id=1, fn_id=10, fn_name='my_func', best_source=source, compile_fn=fake_compile,
    )
    assert len(res1) < len(header) * 0.25
    assert len(calls) == 2  # once full, once trimmed

    res2 = context_trim.verified_header(
        inv, header, project_id=1, fn_id=10, fn_name='my_func', best_source=source, compile_fn=fake_compile,
    )
    assert res2 == res1
    assert len(calls) == 2  # cache hit — no extra compiles

    # 4. Object bytes disagree -> falls back to full header and caches failure
    def disagree_compile(invocation, hdr, src):
        calls.append(len(hdr))
        obj = b'\x7fELF-full' if hdr == header else b'\x7fELF-diff'
        return CompileResult(True, obj, '', 'c')

    res3 = context_trim.verified_header(
        inv, header, project_id=1, fn_id=11, fn_name='my_func', best_source=source, compile_fn=disagree_compile,
    )
    assert res3 == header
    assert len(calls) == 4
    # Cached fallback avoids re-compiling
    res4 = context_trim.verified_header(
        inv, header, project_id=1, fn_id=11, fn_name='my_func', best_source=source, compile_fn=disagree_compile,
    )
    assert res4 == header
    assert len(calls) == 4

    # 5. Untrimmed compile fails -> keeps full header without running trimmed compile
    def fail_compile(invocation, hdr, src):
        calls.append(len(hdr))
        return CompileResult(False, None, 'syntax error', 'c')

    res5 = context_trim.verified_header(
        inv, header, project_id=1, fn_id=12, fn_name='my_func', best_source=source, compile_fn=fail_compile,
    )
    assert res5 == header
    assert len(calls) == 5  # only the full compile ran


def test_deep_judge_plan_stages_verified_trimmed_context(tmp_path, monkeypatch):
    """`deep_judge_plan.prepare` stages the verified trimmed `context.h` and reuses verification across calls."""
    from decompnet import scoring
    from decompnet.elfobj import FunctionObj
    from decompnet.network import Network
    from decompnet.rom import match
    from decompnet.rom.symbols import Symbol, SymbolTable

    deep_judge_plan.clear_caches()
    proj_root = tmp_path / 'proj'
    proj_root.mkdir()
    big_header = _synthetic_large_header(300)

    monkeypatch.setattr(scoring, 'native_mips_comparison', lambda *a, **k: True)
    monkeypatch.setattr(compiler, '_sandbox_mode', lambda inv: 'none')
    monkeypatch.setattr(compiler, '_wrap', lambda inv, stage, cmd: list(cmd))

    compile_calls = []

    def fake_compile(inv, hdr, src):
        compile_calls.append(len(hdr))
        return CompileResult(True, b'\x7fELF-identical', '', 'c')

    monkeypatch.setattr(compiler, 'compile_source', fake_compile)

    syms = SymbolTable([Symbol('f0', 0x80001000, 8, 'func')])

    class FakeNet:
        links = {}

        def project_row(self, slug):
            return {'id': 1, 'slug': slug, 'root': str(proj_root), 'arch': 'mips', 'config': '{"rom":{"file":"game.z64"},"segments":[]}'}

        def _function(self, name, slug):
            return {
                'id': 10,
                'name': name,
                'unit': 'u0',
                'rom_offset': 0x1000,
                'vram': 0x80001000,
                'meta': '{}',
                'best_source': 's32 f0(s32 a) { return a + g_used_global; }\n',
                'asm': 'lw $v0, g_asm_symbol($gp)\n',
            }

        def fork_slug(self, slug):
            return None

        def is_rom(self, proj):
            return True

        def console(self, proj):
            return types.SimpleNamespace(name='N64', rust_desktop_judge=True)

        def _rom_target(self, fn):
            return match.RomTarget(fn['name'], 0x80001000, b'\x03\xe0\x00\x08\x00\x00\x00\x00', True)

        def _target_obj(self, fn, proj):
            return FunctionObj(fn['name'], 'mips', True, b'\x03\xe0\x00\x08\x00\x00\x00\x00', [])

        def _context(self, project_id, unit):
            return {'header': big_header, 'version': 1}

        def symbols(self, project_id):
            return syms

        def cfg(self, proj):
            return json.loads(proj['config'])

    inv = types.SimpleNamespace(
        include_dirs=[],
        intrinsics='',
        cmd=['cc', '-I', '{include}', '{src}', '-o', '{obj}'],
        prelude='',
        source_extension='c',
        timeout=10,
        cplusplus=False,
        wsl=False,
        linux_vm=False,
    )
    monkeypatch.setattr(Network, '_invocation', staticmethod(lambda proj, fn: ({}, inv)))
    net = FakeNet()

    plan_path, stage = deep_judge_plan.prepare(net, 'demo', 'f0')
    try:
        plan = json.loads(Path(plan_path).read_text())
        staged = (Path(plan['include']) / 'context.h').read_text()
        assert len(staged) < len(big_header) * 0.25
        assert 'g_used_global' in staged
        assert 'g_asm_symbol' in staged
        assert 'unused_func_0000' not in staged
        assert len(compile_calls) == 2
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    # Second prepare reuses cached verification (still 2 compile calls).
    plan_path2, stage2 = deep_judge_plan.prepare(net, 'demo', 'f0')
    try:
        assert len(compile_calls) == 2
    finally:
        shutil.rmtree(stage2, ignore_errors=True)


def test_real_kmc_gcc_large_context_byte_identical_and_faster(tmp_path):
    """Real KMC GCC benchmark on a >100 KB `context.h`: trimming is fast, byte-identical, and speeds up compiles."""
    if not toolchains.installed('gcc-2.7.2-kmc'):
        pytest.skip('the N64 KMC compiler (gcc-2.7.2-kmc) is not installed')

    from decompnet.project import compiler_config

    context_trim.clear_cache()
    inv = compiler_config(tmp_path, {'compiler': {'toolchain': 'gcc-2.7.2-kmc', 'flags': ['-O2', '-mips2'], 'timeout': 20}})
    large_header = _synthetic_large_header(2000)
    assert len(large_header) > 100_000

    source = (
        's32 test_fn(struct Vec3f *v, s32 a) {\n'
        '    s32 r = add_bias(a) + g_used_global;\n'
        '    if (v != 0) {\n'
        '        r += (s32)v->x;\n'
        '    }\n'
        '    return r;\n'
        '}\n'
    )

    t_trim0 = time.perf_counter()
    trimmed = context_trim.trim_header(large_header, seed_texts=(source,), extra_identifiers=('test_fn',))
    trim_ms = (time.perf_counter() - t_trim0) * 1000.0
    assert trim_ms < 50.0, f'trim_header took {trim_ms:.2f} ms on {len(large_header)} bytes'
    assert len(trimmed) < len(large_header) * 0.05

    # Disable compile cache identity so each compile actually invokes KMC GCC.
    import dataclasses
    uncached_inv = dataclasses.replace(inv, identity=None)

    verified = context_trim.verified_header(
        uncached_inv,
        large_header,
        project_id=99,
        fn_id=1,
        fn_name='test_fn',
        best_source=source,
    )
    assert verified == trimmed

    full_res = compiler._compile_here(uncached_inv, large_header, source)
    trim_res = compiler._compile_here(uncached_inv, trimmed, source)
    assert full_res.ok and trim_res.ok
    assert context_trim._objects_match(full_res.obj, trim_res.obj)

    # Measure repeated compiles (5 iterations each) to confirm real speedup.
    n_iters = 5
    t0 = time.perf_counter()
    for _ in range(n_iters):
        res = compiler._compile_here(uncached_inv, large_header, source)
        assert res.ok and context_trim._objects_match(res.obj, full_res.obj)
    full_s = time.perf_counter() - t0

    t1 = time.perf_counter()
    for _ in range(n_iters):
        res = compiler._compile_here(uncached_inv, trimmed, source)
        assert res.ok and context_trim._objects_match(res.obj, full_res.obj)
    trim_s = time.perf_counter() - t1

    assert trim_s < full_s, f'expected trimmed ({trim_s:.3f}s) < full ({full_s:.3f}s)'
