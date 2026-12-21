'use strict';
// The function editor: C colouring that knows comments, strings and directives; indent keys; and compiler errors
// marked on the lines the compiler named, for the source that was compiled.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('src/decompnet/app/static/js/function.js', 'utf8');
const gutterSource = fs.readFileSync('src/decompnet/app/static/js/source-mismatches.js', 'utf8');
const esc = s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;').replaceAll('>', '&gt;').replaceAll('"', '&quot;');

const ctx = vm.createContext({esc});
vm.runInContext(source.slice(source.indexOf('const C_WORDS'), source.indexOf('// Keep large call graphs readable')) +
  source.slice(source.indexOf('const EDITOR_INDENT'), source.indexOf('let editorTabLeaves')), ctx);
const hl = text => vm.runInContext(`highlightC(${JSON.stringify(text)})`, ctx);
const key = (...args) => JSON.parse(vm.runInContext(`JSON.stringify(editorKey(...${JSON.stringify(args)}))`, ctx));

// Colouring: one closed set of spans per line.
assert.equal(hl('*ptr = 3;'), '*ptr = <span class="num">3</span>;', 'a dereference is not a comment');
assert.equal(hl('int a; // int 5'), '<span class="kw">int</span> a; <span class="cm">// int 5</span>');
const block = hl('x = 1; /* int\n * 2 if\n */ return 0x1F;').split('\n');
assert.equal(block[0], 'x = <span class="num">1</span>; <span class="cm">/* int</span>');
assert.equal(block[1], '<span class="cm"> * 2 if</span>');
assert.equal(block[2], '<span class="cm"> */</span> <span class="kw">return</span> <span class="num">0x1F</span>;');
assert.equal(hl('s = "a \\" 5 // no"; c = \'"\';'),
  's = <span class="str">&quot;a \\&quot; 5 // no&quot;</span>; c = <span class="str">\'&quot;\'</span>;');
assert.equal(hl('#define N 4 /* four */'), '<span class="pp">#define N 4 </span><span class="cm">/* four */</span>');
assert.equal(hl('a < b && c > 1'), 'a &lt; b &amp;&amp; c &gt; <span class="num">1</span>', 'operators are escaped once');
for (const text of ['', 'if (x) {\n\n}', 'a /* b', '"open'])
  assert.equal(hl(text).split('\n').length, text.split('\n').length, 'lines are kept one for one');

// Keys.
const apply = (value, edit) => value.slice(0, edit.from) + edit.text + value.slice(edit.to);
let v = 'if (x) {';
assert.equal(apply(v, key(v, 8, 8, 'Enter', false)), 'if (x) {\n    ', 'Enter indents after a brace');
v = '    a = 1;';
assert.equal(apply(v, key(v, 10, 10, 'Enter', false)), '    a = 1;\n    ', 'Enter keeps the indentation');
assert.equal(apply('ab', key('ab', 1, 1, 'Tab', false)), 'a    b');
v = 'a\n\nb\nc';
let edit = key(v, 0, 4, 'Tab', false);
assert.equal(apply(v, edit), '    a\n\n    b\nc', 'Tab indents each selected line, not empty ones or the line after');
assert.deepEqual([edit.start, edit.end], [4, 12]);
v = '    a\n  b\n\tc\nd';
edit = key(v, 6, 13, 'Tab', true);
assert.equal(apply(v, edit), '    a\nb\nc\nd', 'Shift+Tab outdents the selected lines by up to one level');
assert.deepEqual([edit.start, edit.end], [6, 10]);
edit = key('d', 1, 1, 'Tab', true);
assert.equal(apply('d', edit), 'd', 'nothing to outdent changes nothing');
assert.equal(key('a', 0, 0, 'x', false), null);
assert.match(source, /if \(e\.key === "Escape"\) \{ editorTabLeaves = true; return; \}/, 'Escape lets Tab leave the editor');

// Compiler errors.
const nodes = {fnEdit: {value: 'int f(void) {\n  return y;\n}', scrollTop: 0, clientHeight: 400}, fnSourceMapNote: {},
  fnGutter: {style: {}, querySelectorAll(selector) {
    const name = selector.slice(1, -1);
    return (this[name] = [...this.innerHTML.matchAll(new RegExp(`${name}="(\\d+)"`, 'g'))]
      .map(m => ({dataset: {errorLine: m[1], sourceLine: m[1]}})));
  }}};
let popup = null;
const g = vm.createContext({$: id => nodes[id], esc, highlightC: s => esc(s), MARK_TEXT: {},
  dialog: (title, body) => { popup = {title, body}; }, paintEditor: () => g.paintSourceGutter()});
vm.runInContext(gutterSource, g);
const lines = text => JSON.parse(vm.runInContext(`JSON.stringify(Object.fromEntries(compileErrorLines(${JSON.stringify(text)})))`, g));
assert.deepEqual(lines("func.c: In function 'f':\nfunc.c:2: `y' undeclared\nfunc.c:2:10: error: again\ncontext.h:9: warning: x"),
  {2: ["`y' undeclared", 'error: again']}, 'GCC, and never a header\'s line');
assert.deepEqual(lines('cfe: Error: func.c, line 3: Syntax Error'), {3: ['Syntax Error']}, 'IDO');
assert.deepEqual(lines("func.c(7) : error C2065: 'y' : undeclared identifier"), {7: ["error C2065: 'y' : undeclared identifier"]}, 'Visual C++');
assert.deepEqual(lines("#    File: func.c\n# ---------\n#      12:  int x = y;\n#   Error:           ^\n#   undefined identifier 'y'\n#    File: other.c\n#      4: z\n#   Error: ^\n#   no"),
  {12: ["undefined identifier 'y'"]}, 'CodeWarrior, only for the editor\'s file');
assert.deepEqual(lines('src/unit.c:5: error: project-mode file'), {}, 'another file\'s lines are not the editor\'s');

g.setEditorCompileErrors({source: nodes.fnEdit.value, text: 'func.c:2: <b>`y\' undeclared'});
assert.match(nodes.fnGutter.innerHTML, /data-error-line="2" class="source-error" aria-label="C line 2: the compiler refused it">✕ 2</);
assert.equal((g.sourceLineMarkup(nodes.fnEdit.value).match(/source-error/g) || []).length, 1);
assert.match(nodes.fnSourceMapNote.textContent, /refused the marked line/);
nodes.fnGutter['data-error-line'][0].onclick();
assert.match(popup.title, /C line 2/);
assert.ok(popup.body.includes('&lt;b&gt;') && !popup.body.includes('<b>'), 'the message is escaped');
nodes.fnEdit.value += '\n';
g.paintSourceGutter();
assert.ok(!nodes.fnGutter.innerHTML.includes('source-error'), 'an edit clears the marks: they belong to what was compiled');
assert.ok(!g.sourceLineMarkup(nodes.fnEdit.value).includes('source-error'));
nodes.fnEdit.value = Array(80).fill('x;').join('\n');
g.setEditorCompileErrors({source: nodes.fnEdit.value, text: 'func.c:70: bad'});
assert.equal(nodes.fnEdit.scrollTop, 69 * 20 - 60, 'the first refused line is scrolled into view');
g.setEditorCompileErrors(null);
assert.ok(!nodes.fnGutter.innerHTML.includes('source-error'), 'a compile that works clears them');
assert.match(source, /setEditorCompileErrors\(r\.matched \|\| r\.score != null \? null : \{ source: submittedSource, text: r\.text \}\)/);
