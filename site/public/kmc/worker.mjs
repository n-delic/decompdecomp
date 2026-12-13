import { compile } from './compiler.mjs';

self.onmessage = async ({ data: source }) => {
  try {
    const result = await compile(source);
    self.postMessage(result, result.ok ? [result.object.buffer] : []);
  } catch (error) {
    self.postMessage({ ok: false, diagnostics: [error.message] });
  }
};
