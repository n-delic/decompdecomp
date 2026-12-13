const get = id => document.getElementById(id);
const source = get('source');
const button = get('compile');
const assembly = get('assembly');
const download = get('download');
const status = get('status');
const diagnostics = get('diagnostics');
const activity = get('activity');
const reference = get('reference');
const comparison = get('comparison');
const referenceGroup = get('reference-group');
let objectURL;
let compiledObject;

async function compareObject() {
  comparison.textContent = '';
  const file = reference.files[0];
  const object = compiledObject;
  if (!file || !object) return;
  if (file.size !== object.length) {
    comparison.textContent = 'Size differs (' + file.size + ' reference bytes, ' + object.length + ' compiled).';
    return;
  }
  try {
    const bytes = new Uint8Array(await file.arrayBuffer());
    if (reference.files[0] !== file || compiledObject !== object) return;
    const difference = bytes.findIndex((byte, index) => object[index] !== byte);
    comparison.textContent = difference === -1
      ? 'Objects match byte for byte.'
      : 'First difference at byte 0x' + difference.toString(16).toUpperCase() + '.';
  } catch {
    if (reference.files[0] === file && compiledObject === object) {
      comparison.textContent = 'Could not read the reference object.';
    }
  }
}

reference.addEventListener('change', compareObject);

function runCompiler(text) {
  return new Promise((resolve, reject) => {
    const worker = new Worker(new URL('./worker.mjs', import.meta.url), { type: 'module' });
    const finish = (callback, value) => {
      clearTimeout(timeout);
      worker.terminate();
      callback(value);
    };
    const timeout = setTimeout(() => finish(reject, new Error('Compilation timed out.')), 30_000);
    worker.onmessage = ({ data }) => finish(resolve, data);
    worker.onerror = () => finish(reject, new Error('The compiler could not start.'));
    worker.postMessage(text);
  });
}

button.disabled = false;
button.addEventListener('click', async () => {
  if (objectURL) URL.revokeObjectURL(objectURL);
  objectURL = undefined;
  compiledObject = undefined;
  referenceGroup.hidden = true;
  download.hidden = true;
  download.removeAttribute('href');
  assembly.textContent = '';
  diagnostics.hidden = true;
  if (!source.value.trim()) {
    status.textContent = 'Enter C source to compile.';
    source.focus();
    return;
  }
  button.disabled = true;
  activity.hidden = false;
  status.textContent = 'Compiling…';
  try {
    const result = await runCompiler(source.value);
    diagnostics.textContent = result.diagnostics.join('\n');
    diagnostics.hidden = !diagnostics.textContent;
    if (!result.ok) {
      status.textContent = 'Compilation failed.';
      return;
    }
    assembly.textContent = result.assembly;
    objectURL = URL.createObjectURL(new Blob([result.object], { type: 'application/octet-stream' }));
    download.href = objectURL;
    download.hidden = false;
    compiledObject = result.object;
    referenceGroup.hidden = false;
    await compareObject();
    status.textContent = 'Compiled ' + result.object.byteLength + ' bytes of ELF.';
  } catch (error) {
    status.textContent = error.message;
  } finally {
    activity.hidden = true;
    button.disabled = false;
  }
});
