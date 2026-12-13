import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join, resolve } from 'node:path';
import test from 'node:test';
import { compile } from '../public/kmc/compiler.mjs';

const fixtures = [
  'int clamp(int x, int lo, int hi) { return x < lo ? lo : x > hi ? hi : x; }\n',
  '#define SCALE 3\nextern int step(int);\nint sum(int *a, int n) { int i, s = 0; for (i = 0; i < n; ++i) s += step(a[i]) * SCALE; return s; }\n',
  'double f(double x) { return x * 3.141592653589793 + 1.25; }\n',
  'const char greeting[] = "N64";\nint lookup(int x) { switch (x) { case 1: return 50; case 2: return 11; case 3: return 27; case 4: return -9; default: return x; } }\n',
];

test('compiles C to big-endian MIPS ELF and reports a syntax error', async () => {
  const result = await compile(fixtures[0], readFile);
  assert.equal(result.ok, true, result.diagnostics.join('\n'));
  assert.match(result.assembly, /\bclamp:/);
  assert.deepEqual([...result.object.slice(0, 6)], [0x7f, 69, 76, 70, 1, 2]);
  assert.deepEqual([...result.object.slice(16, 20)], [0, 1, 0, 8]);
  const failed = await compile('int broken( {', readFile);
  assert.equal(failed.ok, false);
  assert.match(failed.diagnostics.join('\n'), /parse error/);
});

test('the browser and desktop KMC objects agree', { skip: !process.env.KMC_TOOLCHAIN }, async () => {
  const toolchain = resolve(process.env.KMC_TOOLCHAIN);
  const cwd = await mkdtemp(join(tmpdir(), 'kmc-wasm-'));
  try {
    for (const source of fixtures) {
      await writeFile(join(cwd, 'input.c'), source);
      execFileSync(join(toolchain, 'gcc'), [
        '-B' + toolchain + '/', '-c', '-G0', '-mips3', '-mgp32', '-mfp32', '-O2', 'input.c', '-o', 'input.o',
      ], { cwd });
      const result = await compile(source, readFile);
      assert.equal(result.ok, true, result.diagnostics.join('\n'));
      assert.deepEqual(Buffer.from(result.object), await readFile(join(cwd, 'input.o')), source);
    }
  } finally {
    await rm(cwd, { recursive: true, force: true });
  }
});
