/* Locations belong to one compiled source snapshot, not to the next edit. */
let editorSourceMapping = null;
/* What the compiler refused, by line of the C in the editor. The judge compiles the editor's C as func.<ext> behind
   a `#line 1`, so a message that names that file gives the editor's own line: GCC and SN (`func.c:12:`), IDO
   (`func.c, line 12:`), Visual C++ (`func.c(12) :`) and CodeWarrior (a `File:` line, the numbered source line, then
   the message). A project-mode unit is compiled as its own file under its own name, whose lines are not the
   editor's, so nothing is marked there and the message stays below the editor (ROADMAP.md). */
let editorCompileErrors = null;
function compileErrorLines(text) {
  const found = new Map(), add = (line, message) => {
    if (line < 1) return;
    if (!found.has(line)) found.set(line, []);
    if (message && !found.get(line).includes(message)) found.get(line).push(message);
  };
  let cwLine = 0, cwWaits = false;
  for (const raw of String(text || "").split("\n")) {
    const m = /\bfunc\.\w+(?::(\d+)(?::\d+)?:|, line (\d+):|\((\d+)\)\s*:)\s*(.*)$/.exec(raw);
    if (m) { add(Number(m[1] || m[2] || m[3]), m[4].trim()); continue; }
    if (/^#\s+File:/.test(raw)) { cwLine = /\bfunc\.\w+\s*$/.test(raw) ? -1 : 0; cwWaits = false; continue; }
    if (!cwLine) continue;
    const numbered = /^#\s+(\d+):/.exec(raw), message = /^#\s+(\S.*)$/.exec(raw);
    if (numbered) { cwLine = Number(numbered[1]); cwWaits = false; }
    else if (/^#\s+(Error|Warning):/.test(raw)) cwWaits = cwLine > 0;
    else if (cwWaits && message && !/^-+$/.test(message[1])) { add(cwLine, message[1].trim()); cwWaits = false; }
  }
  return found;
}
function editorErrorLines(source) {
  return editorCompileErrors?.source === source ? editorCompileErrors.lines : new Map();
}
function setEditorCompileErrors(data) {
  editorCompileErrors = data ? { source: data.source, lines: compileErrorLines(data.text) } : null;
  paintEditor();
  const first = editorCompileErrors && [...editorCompileErrors.lines.keys()].sort((a, b) => a - b)[0];
  if (!first) return;
  // Bring the first refused line into view; the gutter and overlay follow the textarea's scroll event.
  const ta = $('fnEdit'), top = (first - 1) * 20;
  if (top < ta.scrollTop || top > ta.scrollTop + ta.clientHeight - 60) ta.scrollTop = Math.max(0, top - 60);
}
function sourceLineMarkup(source) {
  const mapped = editorSourceMapping?.source === source ? editorSourceMapping.source_map?.lines || [] : [];
  const lines = new Map(mapped.map(entry => [entry.line, entry]));
  const errors = editorErrorLines(source);
  return highlightC(source).split('\n').map((text, index) => {
    const entry = lines.get(index + 1);
    return `<span class="source-line${errors.has(index + 1) ? ' source-error' : entry ? ` source-${entry.severity === 'operand' ? 'operand' : 'different'}` : ''}">${text || ' '}</span>`;
  }).join('\n');
}
function paintSourceGutter() {
  const ta = $('fnEdit'), gutter = $('fnGutter'), note = $('fnSourceMapNote');
  const info = editorSourceMapping?.source_map;
  const fresh = editorSourceMapping?.source === ta.value;
  const mapped = new Map((fresh ? info?.lines || [] : []).map(entry => [entry.line, entry]));
  const errors = editorErrorLines(ta.value);
  gutter.innerHTML = ta.value.split('\n').map((_, index) => {
    const line = index + 1, entry = mapped.get(line);
    if (errors.has(line)) return `<button type="button" data-error-line="${line}" class="source-error" aria-label="C line ${line}: the compiler refused it">✕ ${line}</button>`;
    return entry ? `<button type="button" data-source-line="${line}" class="source-${entry.severity === 'operand' ? 'operand' : 'different'}" aria-label="C line ${line}: ${entry.instructions.length} differing instructions">${entry.severity === 'operand' ? '≠' : '!'} ${line}</button>` : `<span>${line}</span>`;
  }).join('');
  gutter.style.transform = `translateY(${-ta.scrollTop}px)`;
  note.textContent = errors.size ? `The compiler refused ${errors.size === 1 ? 'the marked line' : `${errors.size} marked lines`}. Click a marked line number for its message.` : info ? (!fresh ? 'Source changed since this comparison. Compile again to refresh line highlights.' :
    `${info.available ? 'Red: different/extra/moved instruction. Yellow: operands differ. Click a marked line number for details. ' : ''}${info.note}${info.unmapped ? ` ${info.unmapped} differences have no C location.` : ''}`) : 'Compile and compare to show source-line associations when debug information is available.';
  gutter.querySelectorAll('[data-error-line]').forEach(button => { button.onclick = () => {
    const line = Number(button.dataset.errorLine), messages = editorErrorLines($('fnEdit').value).get(line);
    if (!messages) return;
    dialog(`C line ${line} · compiler ${messages.length === 1 ? 'message' : 'messages'}`,
      messages.map(message => `<pre class="code">${esc(message || 'The compiler stopped at this line.')}</pre>`).join('') +
      `<p class="small muted">The compiler's full output is under the editor.</p>`);
  }; });
  gutter.querySelectorAll('[data-source-line]').forEach(button => { button.onclick = () => {
    const line = Number(button.dataset.sourceLine), entry = mapped.get(line);
    if (!entry || editorSourceMapping?.source !== $('fnEdit').value) return;
    dialog(`C line ${line} · ${entry.instructions.length} differing instructions`,
      `<p class="small muted">Compiler association under optimization; this does not prove this line caused the difference.</p>` +
      entry.instructions.map(ins => `<section class="source-instruction source-${['r','s','i'].includes(ins.marker) ? 'operand' : 'different'}"><p>${esc(MARK_TEXT[ins.marker] || 'Instruction differs')}</p><span class="small muted">TARGET</span><pre class="code">${esc(ins.target || '— no instruction —')}</pre><span class="small muted">COMPILED</span><pre class="code">${esc(ins.compiled || '— no instruction —')}</pre></section>`).join(''));
  }; });
}
function setEditorSourceMapping(data) {
  editorSourceMapping = data || null;
  paintEditor();
}
