/* Lending idle computers of yours over a tailnet (lend.py): this computer as the host that gets help, and as an idle
   computer that helps. Everything goes through /api/lend*; the server owns the state, so a reload shows it again. */
let lendRequest = 0, lendTimer = null;
const lendDraft = { peer: null, other: '', code: '' };  // what was chosen or typed, kept across the panel's refreshes
function lendWorkers(workers) {
  if (!workers.length) return '<p class="small muted">No computer has paired yet.</p>';
  return `<ul class="small">${workers.map(w => `<li><b>${esc(w.name)}</b>: ${w.connected ? `connected, ${w.slots} slot${w.slots === 1 ? '' : 's'}` : 'not connected now'}</li>`).join('')}</ul>`;
}
async function renderLend() {
  const request = ++lendRequest, root = $('lendPanel');
  if (!root) return;
  clearTimeout(lendTimer);
  try {
    const state = await api('/api/lend');
    if (request !== lendRequest || $('lendPanel') !== root) return;
    const open = root.querySelector('details')?.open ?? false;
    const { host, pairs, lending } = state;
    const connected = host.workers.filter(w => w.connected).length;
    root.innerHTML = `<details class="panel settings-disclosure"${open ? ' open' : ''}><summary class="panel-head"><h2>Lend computers</h2>
      <span class="disclosure-context muted small">${host.running ? `${connected} helping you` : ''}${host.running && lending.running ? ' · ' : ''}${lending.running ? 'lending this computer' : ''}</span></summary><div class="pad">
      <p class="muted small">Idle computers on your Tailscale network can compile and score the Deep Permuter's search batches for the one you work on. They never change your project: you still rejudge every winner here.</p>
      <h3>Get help from your other computers</h3>
      <div class="row"><button type="button" class="${host.running ? '' : 'primary '}small-btn" id="lendHostToggle">${host.running ? 'Stop accepting helpers' : 'Accept helpers'}</button>
        <button type="button" class="small-btn" id="lendCode"${host.running ? '' : ' disabled'}>Make a pairing code</button></div>
      <div id="lendCodeBox" class="small"></div>
      ${host.running ? `<p class="small muted">Helpers pair with <span class="mono">${esc(host.address)}</span>, reachable only on your tailnet.</p>${lendWorkers(host.workers)}` : ''}
      <h3>Lend this computer</h3>
      ${pairs.map(p => `<div class="row"><span class="mono small">${esc(p.server)}</span><span class="muted small">as ${esc(p.name)}</span>
        <button type="button" class="small-btn" data-lend="${lending.server === p.server ? 'stop' : 'start'}" data-server="${esc(p.server)}">${lending.server === p.server ? 'Stop lending' : 'Start lending'}</button>
        <button type="button" class="small-btn" data-lend="remove" data-server="${esc(p.server)}" aria-label="Forget the pairing with ${esc(p.server)}">Forget</button></div>`).join('') || '<p class="small muted">Not paired with any computer yet.</p>'}
      <div class="field"><span>Computer to help</span><span class="pick-row"><select id="lendPeer" aria-label="Computer to help"><option value="">Looking for your computers…</option></select>
        <button type="button" class="small-btn" id="lendPeerRefresh">Refresh</button></span></div>
      <label class="field" id="lendServerField" hidden><span>Its name on your tailnet</span><input id="lendServer" class="mono" placeholder="studio" autocomplete="off" spellcheck="false"></label>
      <p class="small muted" id="lendPeerNote">Your other computers that are online. A computer signed in to the same Tailscale account as this one needs nothing else.</p>
      <label class="field" id="lendCodeField"${lendDraft.code ? '' : ' hidden'}><span>Pairing code</span><input id="lendCodeInput" class="mono" placeholder="ABCDE-23456" autocomplete="off" value="${esc(lendDraft.code)}"></label>
      <div class="row"><button type="button" class="primary small-btn" id="lendPair">Connect and lend this computer</button></div>
      <pre id="lendLog" class="joblog" hidden></pre></div></details>`;
    const log = $('lendLog');
    let busy = false;
    async function act(label, controls, work) {
      if (busy) return;
      busy = true;
      const finish = beginWork(log, label, controls, 'Done.');
      log.hidden = false;
      showJobError(log, '');
      try { await work(); await renderLend(); }
      catch (error) { if ($('lendPanel') === root) showJobError(log, error.message); }
      finally { busy = false; finish(); }
    }
    const post = (path, body) => api(path, { method: 'POST', body });
    $('lendHostToggle').onclick = () => act(host.running ? 'Stopping' : 'Starting the helper server', [$('lendHostToggle'), $('lendCode')],
      () => post('/api/lend/host', { action: host.running ? 'stop' : 'start' }));
    $('lendCode').onclick = () => act('Making a pairing code', [$('lendCode')], async () => {
      const made = await post('/api/lend/host', { action: 'code' });
      $('lendCodeBox').innerHTML = `<p>On the other computer, pair with <span class="mono">${esc(made.address)}</span> and this code (only needed from a computer that isn't signed in to the same Tailscale account; it works once, for ten minutes):</p>${cmdBox(made.code)}`;
      wireCopies($('lendCodeBox'));
    });
    const select = $('lendPeer');
    const chosen = () => select.value || $('lendServer').value.trim();
    select.onchange = () => { lendDraft.peer = select.value; $('lendServerField').hidden = select.value !== ''; };
    $('lendServer').oninput = () => { lendDraft.other = $('lendServer').value; };
    $('lendCodeInput').oninput = () => { lendDraft.code = $('lendCodeInput').value; };
    $('lendServer').value = lendDraft.other;
    async function loadPeers() {
      const note = $('lendPeerNote'), refresh = $('lendPeerRefresh');
      select.disabled = refresh.disabled = true;
      try {
        const found = await api('/api/lend/peers');
        if ($('lendPanel') !== root) return;
        select.innerHTML = found.peers.map(p => `<option value="${esc(p.address)}">${esc(p.name)} · ${p.accepting ? 'accepting helpers' : 'not accepting helpers'}</option>`).join('')
          + '<option value="">Other computer…</option>';
        const keep = lendDraft.peer !== null && [...select.options].some(o => o.value === lendDraft.peer);
        select.value = keep ? lendDraft.peer : (found.peers[0]?.address ?? '');  // accepting computers come first
        note.textContent = !found.tailscale ? "Tailscale isn't running on this computer. Start it, or type a computer's name under Other computer."
          : !found.peers.length ? 'No other computer of yours is online on the tailnet. Choose Other computer to type a name.'
          : found.peers.some(p => p.accepting) ? 'Your other computers that are online. A computer signed in to the same Tailscale account as this one needs nothing else.'
          : 'None of your online computers is accepting helpers yet: click Accept helpers on the one you work on.';
      } catch (error) {
        if ($('lendPanel') !== root) return;
        select.innerHTML = '<option value="">Other computer…</option>';
        note.textContent = `Couldn't look for your computers (${error.message}). Type a name under Other computer.`;
      } finally {
        if ($('lendPanel') === root) { select.disabled = refresh.disabled = false; select.onchange(); }
      }
    }
    $('lendPeerRefresh').onclick = loadPeers;
    loadPeers();
    $('lendPair').onclick = () => act('Connecting', [$('lendPair'), select, $('lendServer'), $('lendCodeInput')], async () => {
      const server = chosen();
      if (!server) throw new Error("Choose a computer, or type its name under Other computer.");
      try {
        await post('/api/lend/pair', { server, code: $('lendCodeInput').value.trim(), start: true });
        lendDraft.code = '';
      } catch (error) {
        // a computer of another account: show the code box and say why, keeping what was chosen
        if (/pairing code/i.test(error.message)) { $('lendCodeField').hidden = false; $('lendCodeInput').focus(); }
        throw error;
      }
    });
    root.querySelectorAll('[data-lend]').forEach(button => {
      const server = button.dataset.server, what = button.dataset.lend;
      button.onclick = () => act(what === 'start' ? 'Starting to lend' : what === 'stop' ? 'Stopping' : 'Forgetting the pairing', [button],
        () => what === 'remove' ? post('/api/lend/pair', { remove: server }) : post('/api/lend/lending', { action: what, server }));
    });
    if (host.running) lendTimer = setTimeout(() => { if ($('lendPanel') === root && !root.querySelector('input:focus, select:focus')) renderLend(); }, 10000);
  } catch (error) { if (request === lendRequest && $('lendPanel') === root) { root.textContent = ''; showJobError(root, error.message); } }
}
