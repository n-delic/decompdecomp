// The driver invokes the three original phases through romdev's synchronous spawn hook.
// Each phase has a private Emscripten filesystem. Only the driver's working files cross it.
const tools = ['cpp', 'cc1', 'as'];
const flags = ['-G0', '-mips3', '-mgp32', '-mfp32', '-O2'];

function transferFiles(from, to, directory) {
  for (const name of from.readdir(directory)) {
    if (name === '.' || name === '..') continue;
    const path = directory + name;
    if (from.isFile(from.stat(path).mode)) to.writeFile(path, from.readFile(path));
  }
}

async function loadBinary(url) {
  const response = await fetch(url);
  if (!response.ok) throw new Error('The compiler could not be loaded.');
  return new Uint8Array(await response.arrayBuffer());
}

export async function compile(source, load = loadBinary) {
  const diagnostics = [];
  const print = line => diagnostics.push(line);
  let assembly;
  const phases = new Map();

  const romdevSpawn = (file, argv, parent, { pipeIn, pipeOut }) => {
    const name = file.split('/').at(-1);
    const phase = phases.get(name);
    if (!phase || pipeIn || pipeOut) throw new Error('Unexpected compiler phase ' + name);
    for (const dir of ['/', '/tmp/']) transferFiles(parent.FS, phase.FS, dir);
    // The driver deletes its temporary assembly after running as.
    const args = argv.slice(1);
    if (name === 'as') assembly = phase.FS.readFile(args.at(-1), { encoding: 'utf8' });
    const status = phase.callMain(args);
    for (const dir of ['/', '/tmp/']) transferFiles(phase.FS, parent.FS, dir);
    return status << 8;
  };

  await Promise.all([...tools, 'gcc'].map(async name => {
    const url = new URL('./vendor/' + name + '.wasm', import.meta.url);
    const [{ default: create }, wasmBinary] = await Promise.all([
      import('./vendor/' + name + '.mjs'), load(url),
    ]);
    phases.set(name, await create({ thisProgram: name, wasmBinary, print, printErr: print, romdevSpawn }));
  }));

  const driver = phases.get('gcc');
  driver.FS.mkdir('/tools');
  for (const name of tools) driver.FS.writeFile('/tools/' + name, '', { mode: 0o755 });
  driver.FS.writeFile('/input.c', source);
  const status = driver.callMain(['-B/tools/', '-c', ...flags, 'input.c', '-o', 'input.o']);
  if (status !== 0) return { diagnostics, ok: false };
  return { assembly, diagnostics, ok: true, object: driver.FS.readFile('input.o') };
}
