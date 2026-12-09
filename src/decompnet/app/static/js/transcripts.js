/* Markdown is escaped first: transcript content can never introduce HTML or script URLs. */
function transcriptMarkdown(text) {
  const escape = value => String(value).replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;");
  const inline = text => {
    const codes = [];
    let safe = escape(text).replace(/(`+)(.*?)\1(?!`)/g, (_, fence, code) => { if (code.startsWith(" ") && code.endsWith(" ")) code = code.slice(1, -1); codes.push(`<code>${code}</code>`); return `\u0000${codes.length - 1}\u0000`; });
    safe = safe.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+|mailto:[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener noreferrer">$1</a>')
      .replace(/\*\*([^*]+)\*\*/g, '<strong>$1</strong>').replace(/\*([^*]+)\*/g, '<em>$1</em>');
    return safe.replace(/\u0000(\d+)\u0000/g, (_, index) => codes[Number(index)] || "");
  };
  const lines = text.split("\n"), blocks = [];
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    if (!line.trim()) { i++; continue; }
    const fence = line.match(/^\s*(`{3,}|~{3,})([\w+-]*)/);
    if (fence) {
      const code = []; i++;
      while (i < lines.length && !lines[i].trim().startsWith(fence[1])) code.push(lines[i++]);
      if (i < lines.length) i++;
      blocks.push(`<pre><code>${escape(code.join("\n"))}</code></pre>`); continue;
    }
    const heading = line.match(/^(#{1,6})\s+(.+)$/);
    if (heading) { const level = Math.min(6, heading[1].length + 1); blocks.push(`<h${level}>${inline(heading[2])}</h${level}>`); i++; continue; }
    if (/^\s*(?:---+|\*\*\*+)\s*$/.test(line)) { blocks.push('<hr>'); i++; continue; }
    if (/^\s*>/.test(line)) {
      const quote = [];
      while (i < lines.length && /^\s*>/.test(lines[i])) quote.push(lines[i++].replace(/^\s*> ?/, ""));
      blocks.push(`<blockquote>${transcriptMarkdown(quote.join("\n"))}</blockquote>`); continue;
    }
    const list = line.match(/^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/);
    if (list) {
      const tag = list[2] ? 'ol' : 'ul', items = [];
      while (i < lines.length) {
        const item = lines[i].match(/^\s*(?:([-+*])|(\d+)[.)])\s+(.+)$/);
        if (!item || Boolean(item[2]) !== Boolean(list[2])) break;
        items.push(`<li>${inline(item[3])}</li>`); i++;
      }
      blocks.push(`<${tag}>${items.join("")}</${tag}>`); continue;
    }
    if (line.includes('|') && i + 1 < lines.length && /^\s*\|?\s*:?-{3,}:?\s*(\|\s*:?-{3,}:?\s*)+\|?\s*$/.test(lines[i + 1])) {
      const cells = row => {
        const parts = [''];
        for (const char of row.trim().replace(/^\||\|$/g, '')) {
          const last = parts.length - 1;
          if (char === '|' && parts[last].endsWith('\\')) parts[last] = parts[last].slice(0, -1) + '|';
          else if (char === '|') parts.push('');
          else parts[last] += char;
        }
        return parts;
      };
      const head = cells(line).map(c => `<th>${inline(c.trim())}</th>`).join(''); i += 2;
      const rows = [];
      while (i < lines.length && lines[i].includes('|') && lines[i].trim()) rows.push(`<tr>${cells(lines[i++]).map(c => `<td>${inline(c.trim())}</td>`).join('')}</tr>`);
      blocks.push(`<div class="transcript-md-table"><table><thead><tr>${head}</tr></thead><tbody>${rows.join('')}</tbody></table></div>`); continue;
    }
    blocks.push(`<p>${inline(line)}</p>`); i++;
  }
  return blocks.join("\n");
}
function transcriptToolResponse(text) {
  let response;
  try { response = JSON.parse(text); } catch { return null; }
  if (!response || typeof response !== "object" || typeof response.name !== "string") return null;
  const content = response.content ?? response.error;
  if (typeof content !== "string") return null;
  const body = document.createElement("div"); body.className = "transcript-markdown";
  body.innerHTML = transcriptMarkdown(content);
  return {body, name:response.name};
}
/* Only explicit IDs (or an unambiguous legacy name) link concurrent tool exchanges. */
function transcriptToolPayload(text) {
  try {
    const value = JSON.parse(text), name = value?.name || value?.function?.name;
    return typeof name === 'string' && name.trim() ? {...value, name} : null;
  } catch { return null; }
}
function transcriptToolTitle(request) {
  let args = request.arguments ?? request.function?.arguments ?? {};
  if (typeof args === 'string') { try { args = JSON.parse(args); } catch { return request.name; } }
  const rawEntries = args && typeof args === 'object' ? Object.entries(args) : [];
  const entries = rawEntries.filter(([, value]) => value !== null && value !== undefined && value !== '');
  const chosen = entries.length ? entries : rawEntries;
  const preview = chosen.slice(0, 4).map(([key, value]) => {
    let text = Array.isArray(value) ? `[${value.length} items]` : value && typeof value === 'object' ? `{${Object.keys(value).length} fields}` : JSON.stringify(value);
    text = String(text).replace(/\s+/g, ' ');
    if (text.length > 48) text = text.slice(0, 47) + '…';
    return `${key}=${text}`;
  }).join(', ') + (chosen.length > 4 ? ', …' : '');
  return `${request.name}(${preview.length > 140 ? preview.slice(0, 139) + '…' : preview})`;
}
/* Older malformed catalogs retain the raw transcript text. */
function transcriptToolCatalog(text) {
  let tools;
  try { tools = JSON.parse(text); } catch { return null; }
  if (!Array.isArray(tools) || !tools.length || !tools.every(t => t && typeof t === 'object' && typeof (t.function || t).name === 'string')) return null;
  return toolCatalog(tools);
}
function transcriptSnippet(text, max = 88) {
  const oneLine = String(text || '').replace(/\s+/g, ' ').trim();
  return oneLine.length > max ? oneLine.slice(0, max - 1) + '…' : oneLine;
}
function transcriptCompactCount(n) {
  const num = Number(n || 0);
  if (num >= 1_000_000) return `${(num / 1_000_000).toFixed(1)}M`;
  if (num >= 10_000) return `${Math.round(num / 1000)}K`;
  if (num >= 1_000) return `${(num / 1000).toFixed(1)}K`;
  return num.toLocaleString();
}
function transcriptImageFiles(text, tool = null) {
  const files = [];
  const add = rel => {
    const clean = String(rel || '').replace(/^\/+/, '');
    if (!clean || clean.includes('..') || !clean.toLowerCase().endsWith('.png')) return;
    if (!files.includes(clean)) files.push(clean);
  };
  if (tool && typeof tool.image === 'string') add(tool.image);
  const body = tool && typeof tool.content === 'string' ? tool.content : String(text || '');
  if (!files.length) {
    for (const match of body.matchAll(/build\/screenshots\/([A-Za-z0-9_./-]+\.png)\b/gi)) add(match[1]);
  }
  return files;
}
function transcriptShotCaption(text) {
  const lines = String(text || '').split('\n').map(l => l.trim()).filter(Boolean);
  const framesLine = lines.find(l => l.startsWith('Frames '));
  const capturedLine = lines.find(l => l.startsWith('Captured '));
  if (framesLine) return framesLine;
  if (capturedLine) return capturedLine.replace(/\s+into\s+`?[^\s`]+`?\.?$/, '');
  return '';
}
/* Fetch transcripts only on request: full prompts and C must never ride along in the live poll. */
$("helperTranscript").onclick = async () => {
  const helper = S.logFor, slug = S.slug;
  if (!helper) return;
  const dialog = document.createElement("dialog");
  dialog.className = "transcript-dialog session-transcript";
  dialog.innerHTML = `<header class="transcript-header">
      <div class="transcript-header-left">
        <div class="transcript-header-icon" aria-hidden="true">
          <svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3z"/></svg>
        </div>
        <div class="transcript-header-main">
          <div class="transcript-title-row">
            <h2 data-helper-title>Session transcript</h2>
            <span data-helper-status class="transcript-status-pill" data-state="unknown">Loading…</span>
          </div>
          <div class="transcript-header-sub">
            <span data-helper-subtitle class="transcript-subtitle">Agent activity</span>
            <span class="transcript-sep" aria-hidden="true">·</span>
            <span data-usage class="transcript-usage-text"></span>
            <span class="transcript-sep" aria-hidden="true">·</span>
            <span data-event-count class="transcript-event-count"></span>
          </div>
        </div>
      </div>
      <div class="transcript-header-actions">
        <label class="transcript-live-pill"><input data-live type="checkbox" checked><span class="transcript-live-dot" aria-hidden="true"></span><span>Live</span></label>
        <button data-close type="button" class="transcript-close-btn" aria-label="Close session transcript">Close</button>
      </div>
    </header>
    <div class="transcript-toolbar">
      <label class="transcript-session-picker"><span>Session</span><select aria-label="Session"></select></label>
      <div class="transcript-toolbar-actions">
        <button data-copy-session type="button" class="transcript-action-btn">Copy</button>
        <button data-export type="button" class="transcript-action-btn">Export</button>
        <button data-older type="button" class="transcript-action-btn">Older</button>
        <button data-refresh type="button" class="transcript-action-btn">Refresh</button>
      </div>
    </div>
    <p data-export-status class="transcript-export-status small muted" role="status"></p>
    <div data-stream class="transcript-stream">
      <div data-events class="transcript-chat"></div>
      <button data-more type="button" class="ghost transcript-more-btn" hidden>Load more messages</button>
      <details class="transcript-coverage"><summary>What this transcript includes</summary><p class="small muted">App prompts, exposed replies, your messages and full app tool exchanges recorded while transcripts were enabled. CLI internal system prompts, hidden reasoning, shell output and context compaction are not captured. API requests include the context actually sent. Credentials are redacted. Earlier sessions cannot be reconstructed.</p></details>
    </div>
    <form data-composer class="transcript-composer">
      <div class="transcript-composer-box">
        <textarea data-message-input rows="1" placeholder="Message this agent…" aria-label="Message to agent"></textarea>
        <button data-send type="button" class="transcript-send-btn" aria-label="Send message">
          <svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 19V5"/><path d="M5 12l7-7 7 7"/></svg>
          <span>Send</span>
        </button>
      </div>
      <div class="transcript-composer-footer">
        <span data-composer-hint class="transcript-composer-hint">Delivered on the agent's next turn or tool call</span>
        <div class="transcript-composer-right">
          <span data-pending-badge class="transcript-pending-badge" hidden></span>
          <span class="transcript-composer-keys">Enter to send · Shift+Enter for new line</span>
        </div>
      </div>
      <p data-send-status class="transcript-send-status small" role="status"></p>
    </form>`;
  document.body.append(dialog);
  const select = dialog.querySelector("select"), events = dialog.querySelector("[data-events]");
  const stream = dialog.querySelector("[data-stream]");
  const older = dialog.querySelector("[data-older]"), more = dialog.querySelector("[data-more]");
  const refresh = dialog.querySelector("[data-refresh]");
  const headerTitle = dialog.querySelector("[data-helper-title]");
  const statusPill = dialog.querySelector("[data-helper-status]");
  const subtitle = dialog.querySelector("[data-helper-subtitle]");
  const composerHint = dialog.querySelector("[data-composer-hint]");
  const pendingBadge = dialog.querySelector("[data-pending-badge]");
  const messageInput = dialog.querySelector("[data-message-input]");
  const sendBtn = dialog.querySelector("[data-send]");
  const sendStatus = dialog.querySelector("[data-send-status]");
  let session = 0, after = 0, oldest = 0, eventCount = 0, loading = 0, generation = 0, sending = false, timer;
  const pendingTools = new Map(), imageCache = new Map();
  let usageGroup = null, usageUpdates = 0, agentLabel = "Agent";
  const endpoint = () => `/api/transcript?slug=${encodeURIComponent(slug)}&helper=${encodeURIComponent(helper)}`;

  function openImageLightbox(url, caption) {
    const box = document.createElement("dialog");
    box.className = "transcript-lightbox";
    const close = document.createElement("button");
    close.type = "button"; close.className = "transcript-close-btn transcript-lightbox-close"; close.textContent = "Close";
    const img = document.createElement("img");
    img.src = url; img.alt = caption || "Playthrough screenshot";
    const cap = document.createElement("p");
    cap.className = "transcript-lightbox-caption"; cap.textContent = caption || "";
    box.append(close, img, cap);
    close.onclick = () => box.close();
    box.addEventListener("click", event => { if (event.target === box) box.close(); });
    box.addEventListener("close", () => box.remove(), {once: true});
    document.body.append(box);
    box.showModal();
  }

  function buildImageCard(file, caption) {
    const figure = document.createElement("figure");
    figure.className = "transcript-shot-card";
    const status = document.createElement("div");
    status.className = "transcript-shot-loading";
    status.textContent = "Loading screenshot…";
    const img = document.createElement("img");
    img.className = "transcript-shot-img";
    img.alt = caption || file;
    img.hidden = true;
    const cap = document.createElement("figcaption");
    cap.className = "transcript-shot-caption";
    const capText = document.createElement("span");
    capText.textContent = caption || file;
    const zoomHint = document.createElement("span");
    zoomHint.className = "transcript-shot-zoom";
    zoomHint.textContent = "Click to zoom";
    cap.append(capText, zoomHint);
    figure.append(status, img, cap);

    let promise = imageCache.get(file);
    if (!promise) {
      promise = api(`/api/transcript/image?slug=${encodeURIComponent(slug)}&file=${encodeURIComponent(file)}`);
      imageCache.set(file, promise);
    }
    promise.then(res => {
      if (!res?.url) throw new Error("Missing image");
      img.src = res.url;
      img.hidden = false;
      status.hidden = true;
      img.onclick = () => openImageLightbox(res.url, caption || file);
    }).catch(() => {
      status.textContent = "Screenshot preview unavailable";
      zoomHint.hidden = true;
    });
    return figure;
  }

  function makeCopyButton(text) {
    const copy = document.createElement("button");
    copy.type = "button";
    copy.className = "transcript-copy-btn";
    copy.textContent = "Copy";
    copy.onclick = async () => { copy.textContent = await copyText(text) ? "Copied" : "Copy failed — try again"; };
    return copy;
  }

  function updateHelperMeta(result) {
    const state = result.helper_state || (result.session && !result.session.ended_at ? "working" : "");
    const label = result.helper_label || result.session?.model || result.session?.kind || "";
    const model = result.helper_model || result.session?.model || "";
    const pending = Number(result.pending_messages || 0);
    if (label) {
      agentLabel = label;
      headerTitle.textContent = label;
    }
    const stateText = {
      working: "Working",
      starting: "Starting",
      waiting: "Waiting",
      paused: "Paused",
      stopped: "Stopped",
    }[state] || (result.session?.ended_at ? "Completed" : "Idle");
    statusPill.textContent = stateText;
    statusPill.setAttribute("data-state", state || "idle");
    subtitle.textContent = model || result.helper_kind || "Session transcript";
    if (state === "working" || state === "starting") {
      composerHint.textContent = "Live · delivered on the agent's next turn or tool call";
    } else if (state === "waiting") {
      composerHint.textContent = "Waiting · queued until the agent resumes";
    } else if (state === "paused" || state === "stopped") {
      composerHint.textContent = "Stopped · queued for the next session";
    } else {
      composerHint.textContent = "Delivered on the agent's next turn or tool call";
    }
    pendingBadge.hidden = !pending;
    if (pending) pendingBadge.textContent = `${pending} queued`;
  }

  function buildChatMessage(entry, role) {
    const article = document.createElement("article");
    article.className = `transcript-msg transcript-msg-${role}`;
    if (role === "assistant") {
      const avatar = document.createElement("div");
      avatar.className = "transcript-avatar transcript-avatar-assistant";
      avatar.innerHTML = '<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 3l1.9 5.8a2 2 0 0 0 1.3 1.3L21 12l-5.8 1.9a2 2 0 0 0-1.3 1.3L12 21l-1.9-5.8a2 2 0 0 0-1.3-1.3L3 12l5.8-1.9a2 2 0 0 0 1.3-1.3z"/></svg>';
      article.append(avatar);
    }
    const col = document.createElement("div");
    col.className = "transcript-msg-col";
    const head = document.createElement("div");
    head.className = "transcript-msg-head";
    const sender = document.createElement("span");
    sender.className = "transcript-msg-sender";
    sender.textContent = role === "user" ? "You" : agentLabel;
    const time = document.createElement("time");
    time.textContent = clock(entry.created_at);
    const copy = makeCopyButton(entry.text);
    head.append(sender, time, copy);
    const bubble = document.createElement("div");
    bubble.className = "transcript-bubble transcript-markdown";
    bubble.innerHTML = transcriptMarkdown(entry.text);
    col.append(head, bubble);
    article.append(col);
    return article;
  }

  function showEvents(result, reset) {
    if (reset) { events.replaceChildren(); after = 0; eventCount = 0; pendingTools.clear(); usageGroup = null; usageUpdates = 0; }
    if (!eventCount && result.events.length) events.textContent = '';
    for (const entry of result.events) {
      const checking = entry.kind.startsWith("connection_check_");
      const phaseKind = checking ? entry.kind.replace("connection_check_", "") : entry.kind;
      const kind = checking && phaseKind === "tools" ? "tool_definitions" : phaseKind;

      if (kind === "text") {
        events.append(buildChatMessage(entry, "assistant"));
        for (const file of transcriptImageFiles(entry.text)) {
          events.append(buildImageCard(file, file));
        }
        after = entry.id; eventCount++;
        continue;
      }
      if (kind === "user_message") {
        events.append(buildChatMessage(entry, "user"));
        after = entry.id; eventCount++;
        continue;
      }

      const details = document.createElement("details"), summary = document.createElement("summary");
      const labels = {termination: "Session ended", prompt: "Initial prompt", instructions: "App instructions", tool_definitions: "Tool definitions",
        tool_request: "Tool request", tool_response: "Tool response", api_request: "API request (actual context)",
        handoff: "Session handoff", think: "Thought process", usage: "Usage update (not sent to model)", info: "Info", error: "Error"};
      const isSystem = kind === "info" || kind === "termination";
      const isMeta = ["prompt", "instructions", "tool_definitions", "api_request", "handoff"].includes(kind);
      let cls = "transcript-event";
      if (kind === "error") cls += " transcript-event-error";
      else if (kind === "think") cls += " transcript-event-think";
      else if (isSystem) cls += " transcript-event-system";
      else if (isMeta) cls += " transcript-event-meta";
      details.className = cls;
      details.open = kind === "error";

      const label = document.createElement("span"), time = document.createElement("time"), size = document.createElement("span");
      label.className = "transcript-event-label";
      label.textContent = labels[kind] || kind;
      const tool = ['tool_request', 'tool_response'].includes(kind) ? transcriptToolPayload(entry.text) : null;
      if (kind === 'tool_request' && tool) label.textContent = `${checking ? "Connection check (app only)" : "Tool"} · ${transcriptToolTitle(tool)}`;
      else if (isSystem && entry.text) label.textContent = `${labels[kind] || kind} · ${transcriptSnippet(entry.text)}`;
      time.textContent = clock(entry.created_at);
      size.className = "transcript-event-size";
      size.textContent = isSystem ? '' : `${transcriptCompactCount(entry.text.length)} chars`;
      summary.append(label, time, size);

      const pre = document.createElement("pre"); pre.textContent = entry.text;
      const copy = makeCopyButton(entry.text);
      let response = kind === "tool_response" ? transcriptToolResponse(entry.text) : null;
      if (kind === "handoff") {
        try {
          const handoff = JSON.parse(entry.text);
          const lines = ['Historical continuation facts. Check current candidates and claims.'];
          for (const fn of handoff.functions || []) {
            lines.push(`### ${fn.name}`, `Best historical score: ${fn.best_score ?? 'unscored'}`, fn.history || '', ...(fn.notes || []));
          }
          if (handoff.last_reply) lines.push('### Last recorded reply', handoff.last_reply);
          response = transcriptToolResponse(JSON.stringify({name: 'session_handoff', content: lines.join('\n\n')}));
        } catch { /* Retain raw legacy or incomplete handoff data. */ }
      }
      const catalog = kind === "tool_definitions" ? transcriptToolCatalog(entry.text) : null;
      if (kind === "think") {
        const mdBody = document.createElement("div");
        mdBody.className = "transcript-markdown transcript-think-body";
        mdBody.innerHTML = transcriptMarkdown(entry.text);
        const actions = document.createElement("div");
        actions.className = "transcript-card-footer";
        actions.append(copy);
        details.append(summary, mdBody, actions);
      } else if (response) {
        const raw = document.createElement("details"), rawLabel = document.createElement("summary");
        raw.className = "transcript-tool-raw"; rawLabel.textContent = "Raw JSON";
        raw.append(rawLabel, pre);
        const actions = document.createElement("div");
        actions.className = "transcript-card-footer";
        actions.append(raw, copy);
        details.append(summary, response.body, actions);
        label.textContent = kind === "handoff" ? "Session handoff" : `Tool response · ${response.name}`;
      } else if (catalog) {
        const raw = document.createElement("details"), rawLabel = document.createElement("summary");
        raw.className = "transcript-tool-raw"; rawLabel.textContent = "Full tool definitions (JSON)";
        raw.append(rawLabel, pre);
        const actions = document.createElement("div");
        actions.className = "transcript-card-footer";
        actions.append(raw, copy);
        details.append(summary, catalog, actions);
        label.textContent = `${checking ? "Connection check · tools (not sent to model)" : "Tools exposed to agent"} · ${catalog.children.length - 1}`;
      } else details.append(summary, pre, copy);

      let parent = null;
      if (tool) {
        const key = tool.call_id ? `id:${tool.call_id}` : `name:${tool.name}`;
        if (kind === 'tool_request') {
          details.className += ' transcript-tool-exchange transcript-tool-pending';
          const args = document.createElement('details'), argsLabel = document.createElement('summary');
          args.className = 'transcript-tool-arguments'; argsLabel.textContent = 'Request arguments';
          args.append(argsLabel, pre, copy); details.replaceChildren(); details.append(summary, args);
          size.textContent = 'running…';
          const waiting = pendingTools.get(key) || [];
          waiting.push({details, size, name:tool.name, length:entry.text.length}); pendingTools.set(key, waiting);
        } else {
          const waiting = pendingTools.get(key) || [];
          if (waiting.length === 1 && waiting[0].name === tool.name) {
            parent = waiting[0]; pendingTools.delete(key);
            label.textContent = tool.error ? 'Response · error' : 'Response';
            details.className += ' transcript-tool-result';
            details.open = true;
            parent.details.append(details);
            parent.details.className = parent.details.className.replace(' transcript-tool-pending', '');
            if (tool.error) { parent.details.className += ' transcript-event-error'; details.open = true; }
            else parent.details.className += ' transcript-tool-ok';
            parent.size.textContent = tool.error ? 'error' : '';
          }
        }
      }
      if (kind === 'score_improvement') {
        try {
          const change = JSON.parse(entry.text);
          label.textContent = change.score_before == null ? `${change.name} · initial score ${change.score}` : `${change.name} · score ${change.score_before} → ${change.score} · reduced by ${change.score_before - change.score}`;
          if (change.score === 0) label.textContent += ' · matched';
          details.className += ' transcript-score-improvement';
          size.textContent = '';
        } catch { /* Preserve raw evidence if a historical record is malformed. */ }
      }
      if (kind === 'usage') {
        if (!usageGroup) {
          usageGroup = document.createElement('details');
          usageGroup.className = 'transcript-event transcript-event-meta transcript-accounting';
          usageGroup.append(document.createElement('summary'));
          events.append(usageGroup);
        }
        usageGroup.firstElementChild.textContent = `Usage accounting (app only) · ${++usageUpdates} updates`;
        usageGroup.append(details);
      } else if (!parent) events.append(details);
      if (kind === 'tool_response' && tool && !tool.error) {
        const files = transcriptImageFiles(entry.text, tool);
        if (files.length) {
          const caption = transcriptShotCaption(tool.content || '');
          for (const file of files) events.append(buildImageCard(file, caption));
        }
      }
      after = entry.id; eventCount++;
    }
    dialog.querySelector("[data-event-count]").textContent = `${eventCount} events`;
    more.hidden = !result.more;
    if (!events.children.length) {
      const empty = document.createElement("p");
      empty.className = "transcript-empty muted";
      empty.textContent = "No transcript recorded for this session yet. Send a message below to guide this agent.";
      events.append(empty);
    }
    const row = result.session;
    const usageEl = dialog.querySelector("[data-usage]");
    if (row && (row.input_tokens || row.output_tokens || row.cache_read_tokens || row.cache_write_tokens)) {
      const parts = [];
      if (row.input_tokens) parts.push(`${transcriptCompactCount(row.input_tokens)} in`);
      if (row.cache_read_tokens) parts.push(`${transcriptCompactCount(row.cache_read_tokens)} cache read`);
      if (row.cache_write_tokens) parts.push(`${transcriptCompactCount(row.cache_write_tokens)} cache write`);
      if (row.output_tokens) parts.push(`${transcriptCompactCount(row.output_tokens)} out`);
      if (row.usd) parts.push(money(row.usd));
      usageEl.textContent = parts.join(" · ") + (row.usage_coverage === 'partial' ? ' (partial)' : '');
    } else if (row?.tokens) {
      usageEl.textContent = `${transcriptCompactCount(row.tokens)} tokens`;
    } else {
      usageEl.textContent = "No usage yet";
    }
  }

  function scrollToBottom() {
    if (stream && typeof stream.scrollHeight === "number") stream.scrollTop = stream.scrollHeight;
  }

  async function load(reset = true, old = false, silent = false) {
    const request = ++generation;
    loading++;
    const nearBottom = !stream || typeof stream.scrollHeight !== "number"
      || (stream.scrollHeight - (stream.scrollTop || 0) - (stream.clientHeight || 0) < 96);
    const finish = silent ? () => {} : beginWork(events, "Loading transcript", [select, older, more, refresh]);
    try {
      const result = await api(endpoint() + `&session=${old ? session : reset ? Number(select.value || 0) : session}&after=${reset ? 0 : after}&before=${old ? oldest : 0}`);
      if (!dialog.isConnected || request !== generation) return;
      updateHelperMeta(result);
      for (const row of result.sessions) {
        if ([...select.options].some((option) => option.value === String(row.id))) continue;
        const option = document.createElement("option"); option.value = row.id;
        option.textContent = `${new Date(row.started_at * 1000).toLocaleString()} · ${row.model || row.kind} · ${({ok: "completed", investigated: "review submitted", rotated: "context rotation", early_finish: "continued", connection_retry: "retrying"})[row.outcome] || row.outcome || "running"}`;
        select.append(option);
      }
      if (result.sessions.length && (old || !oldest)) oldest = result.sessions.at(-1).id;
      if (!old) {
        session = result.session?.id || 0;
        select.value = String(session);
        showEvents(result, reset);
        if (reset || (silent && nearBottom)) scrollToBottom();
      }
      older.hidden = result.sessions.length < 30;
    } catch (error) { if (!silent) toast(esc(error.message), "err"); }
    finally { loading--; finish(); }
  }

  function resizeInput() {
    if (!messageInput.style) return;
    messageInput.style.height = "auto";
    messageInput.style.height = `${Math.min(140, Math.max(24, messageInput.scrollHeight || 24))}px`;
  }

  async function sendMessage() {
    const text = (messageInput.value || "").trim();
    if (!text || sending) return;
    sending = true;
    sendBtn.disabled = true;
    messageInput.disabled = true;
    sendStatus.textContent = "";
    try {
      const res = await api("/api/transcript/message", {method: "POST", body: {slug, helper, text}});
      messageInput.value = "";
      resizeInput();
      sendStatus.textContent = res.delivery === "live"
        ? "Sent — agent will see this on its next turn or tool call."
        : "Queued — agent will see this when its next session starts.";
      await load(!session, false, true);
      scrollToBottom();
    } catch (error) {
      sendStatus.textContent = error.message || "Could not send message.";
    } finally {
      sending = false;
      sendBtn.disabled = false;
      messageInput.disabled = false;
      if (typeof messageInput.focus === "function") messageInput.focus();
    }
  }

  sendBtn.onclick = () => sendMessage();
  messageInput.addEventListener("input", resizeInput);
  messageInput.addEventListener("keydown", (event) => {
    if (event.key === "Enter" && !event.shiftKey && !event.isComposing) {
      event.preventDefault();
      sendMessage();
    }
  });

  dialog.querySelector('[data-copy-session]').onclick = async () => {
    const button = dialog.querySelector('[data-copy-session]'), status = dialog.querySelector('[data-export-status]');
    if (!session) { status.textContent = 'No recorded session to copy.'; return; }
    const selected = session;
    const finish = beginWork(status, 'Copying whole session', [button]);
    try {
      const text = api(endpoint() + `&session=${selected}&whole=1`).then(result =>
        `Session transcript · ${slug} · agent ${helper}\n${JSON.stringify(result.session, null, 2)}\n\n` +
        result.events.map(entry => `--- ${new Date(entry.created_at * 1000).toISOString()} · ${entry.kind} ---\n${entry.text}`).join('\n\n'));
      status.textContent = await copyText(text) ? 'Whole session copied to clipboard.' : 'Copy failed. Try again or export all transcripts.';
    } catch (error) { status.textContent = error.message; }
    finally { finish(); }
  };
  dialog.querySelector('[data-export]').onclick = async () => {
    const button = dialog.querySelector('[data-export]'), status = dialog.querySelector('[data-export-status]');
    const finish = beginWork(status, 'Exporting all recorded sessions', [button]);
    try {
      const result = await api('/api/transcript', {method:'POST', body:{slug, helper}});
      status.textContent = `Saved ${result.sessions} sessions (${result.events} events): ${result.path}`;
    } catch (error) { status.textContent = error.message; }
    finally { finish(); }
  };
  select.onchange = () => load(); refresh.onclick = () => load();
  more.onclick = () => load(false); older.onclick = () => load(false, true);
  dialog.querySelector("[data-close]").onclick = () => dialog.close();
  dialog.addEventListener("close", () => { clearTimeout(timer); generation++; dialog.remove(); }, { once: true });
  async function poll() {
    if (!dialog.isConnected) return;
    if (dialog.querySelector('[data-live]').checked && !loading && !document.hidden) await load(false, false, true);
    if (dialog.isConnected) timer = setTimeout(poll, 2000);
  }
  dialog.showModal(); await load(); timer = setTimeout(poll, 2000);
};
