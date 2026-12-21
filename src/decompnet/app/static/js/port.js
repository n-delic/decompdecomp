/* The Porting tab (docs/PORTING.md): what still stands between a game and a PC port, as a checklist of steps, each
   with how far along it is and the button that does it. Read-only; asked for only while the tab is open. */
let portEpoch = 0;
let portRenderedSlug = null;
let lastPortReport = null;
let portBuild = {slug: null, mode: "compatibility", runtime: "wasm", exportable: true};

function portBuildRequest() {
  const {mode, runtime} = portBuild.slug === S.slug ? portBuild : {mode: "compatibility", runtime: "wasm", exportable: true};
  return {build_mode: mode, runtime};
}

function portBuildAvailable() {
  return !!portBuildRequest().runtime;
}

function updatePortBuildActions() {
  $("portPlay").disabled = !!playJob || !portBuildAvailable();
  if ($("portBeside")) $("portBeside").disabled = !!playJob || !portBuildAvailable();
  if (exportState?.slug === S.slug) renderExportControls(exportState);
}

function portRadio(group, option, value, onChange) {
  const disabled = option.playable === false;
  const label = document.createElement("label");
  label.className = "port-runtime" + (disabled ? " unavailable" : "");
  const radio = document.createElement("input");
  radio.type = "radio"; radio.name = group; radio.value = option.id;
  radio.disabled = disabled; radio.checked = option.id === value;
  radio.addEventListener("change", () => { if (radio.checked && !radio.disabled) onChange(option.id); });
  const text = document.createElement("span");
  const name = document.createElement("b"); name.textContent = option.name;
  const summary = document.createElement("span"); summary.className = "small muted"; summary.textContent = option.summary;
  text.append(name, summary);
  if (option.status) {
    const status = document.createElement("span"); status.className = "small port-runtime-status";
    status.textContent = option.status;
    text.append(status);
  }
  label.append(radio, text);
  return label;
}

function renderPortBuildChoices(modes) {
  const panel = $("portBuildChoices"), pickers = $("portBuildPickers");
  panel.hidden = !modes.length;
  if (!modes.length) {
    pickers.replaceChildren();
    updatePortBuildActions();
    return;
  }
  if (!modes.some((mode) => mode.id === portBuild.mode)) portBuild.mode = modes[0].id;
  const modePicker = document.createElement("fieldset"); modePicker.className = "port-runtimes";
  const modeLegend = document.createElement("legend"); modeLegend.textContent = "Build mode";
  modePicker.append(modeLegend);
  const runtimePicker = document.createElement("fieldset"); runtimePicker.className = "port-runtimes";
  const runtimeLegend = document.createElement("legend"); runtimeLegend.textContent = "Runtime";
  function renderRuntimePicker() {
    const options = modes.find((mode) => mode.id === portBuild.mode).runtimes;
    if (!options.some((r) => r.id === portBuild.runtime && r.playable)) {
      portBuild.runtime = options.find((r) => r.playable)?.id ?? null;
    }
    portBuild.exportable = options.some((r) => r.id === portBuild.runtime && (r.exportable ?? r.playable));
    runtimePicker.replaceChildren(runtimeLegend, ...options.map((r) => {
      const needs = r.missing.length ? `Needs ${r.missing.join(", ")}.` : "";
      const status = r.playable ? (r.exportable === false ? "Available for desktop Play." : "Available for Play and Export.")
        : [r.built ? "" : "Planned for this build mode.", needs].filter(Boolean).join(" ");
      return portRadio("portRuntime", {...r, status}, portBuild.runtime, (id) => {
        portBuild.runtime = id;
        portBuild.exportable = r.exportable ?? r.playable;
        updatePortBuildActions();
      });
    }));
    updatePortBuildActions();
  }
  for (const mode of modes) {
    modePicker.append(portRadio("portBuildMode", mode, portBuild.mode, (id) => {
      portBuild.mode = id;
      renderRuntimePicker();
      if (lastPortReport) {
        updatePortStageEmphasis();
        renderPortNextAction(lastPortReport);
      }
    }));
  }
  pickers.replaceChildren(modePicker, runtimePicker);
  renderRuntimePicker();
}

function portRow(label, value) {
  const row = document.createElement("li");
  const name = document.createElement("span"); name.className = "muted"; name.textContent = label + ": ";
  const text = document.createElement("span"); text.textContent = value;
  row.append(name, text);
  return row;
}

function renderPortReadiness(report) {
  const code = report.code;
  $("portKit").textContent = report.kit ? `Kit: ${report.kit.name}. ${report.kit.summary}`
    : `${report.console} has no port kit yet; the counts below don't depend on one.`;
  const facts = $("portFacts");
  facts.replaceChildren(
    portRow("Functions", `${code.total.toLocaleString()}, ${code.c.toLocaleString()} in C`),
    portRow("Library code", `${code.replaced} the kit replaces, ${code.native} compiled as it is, `
      + `${code.glue || 0} the port's glue supplies, ${code.library_other} other`),
    portRow("The game's own without C", `${code.game_asm} in assembly, ${code.open} not matched`
      + (code.unread ? `, ${code.unread} matched without readable C` : "")),
    portRow("Data reached by address", report.data.checked === false ? report.limitations.data : `${report.data.symbols.toLocaleString()} symbols`
      + (report.data.units ? ` (${report.data.units.toLocaleString()} data units already in C)` : "")),
    portRow("Addresses written as numbers", `${report.addresses.literals} in ${report.addresses.functions} functions`),
    portRow("ROM outside code", report.rom_data.available === false ? "not measured for this source project" : `${report.rom_data.bytes.toLocaleString()} bytes`
      + (report.rom_data.scanned ? `, ${report.rom_data.unshaped.toLocaleString()} of them not yet recognised by ROM Explorer`
        : ", not yet scanned by ROM Explorer")));
  if (report.source) facts.append(portRow("Project source", `${report.source.files} unit files read`
    + (report.source.inferred ? `, ${report.source.inferred} paths inferred from unit names` : "")
    + "; function bodies inspected without recompiling"));
  if (report.graphics.length) facts.append(portRow("Graphics microcode", report.graphics.map((g) =>
    `${g.name}${g.variant ? "." + g.variant : ""} ${g.version} (${g.support})`).join(", ")));
  if (report.audio.library) facts.append(portRow("Audio", report.audio.need));
  const pc = report.pc;
  facts.append(portRow("Compiled for a PC", report.limitations?.compiles || (!pc ? "not yet: Compile for PC lists what a port build refuses"
    : `${(pc.ok + pc.warned).toLocaleString()} of ${pc.total.toLocaleString()} functions compile, ${pc.failed} don't`
      + `, ${pc.warned} cast pointers to 32-bit integers (${new Date(pc.checked_at * 1000).toLocaleString()})`)));
  for (const k of pc ? pc.kinds : []) facts.append(portRow(`  ${k.kind}`, `${k.functions}: ${k.about}. `
    + k.examples.join(", ") + (k.functions > k.examples.length ? ", ..." : "")));
  const link = report.link;
  if (link) {
    facts.append(portRow("Linked for a PC", `${link.undefined.toLocaleString()} symbols needed and defined nowhere`
      + (link.provided ? `, ${link.provided} more the kit provides` : "")
      + (link.duplicates.length ? `, ${link.duplicates.length} defined twice` : "")
      + (link.zeroed ? `; ${link.zeroed.toLocaleString()} pieces of zeroed memory defined in port/src` : "")
      + (link.unread ? ` (${link.unread} functions don't compile yet, so what they need isn't known)` : "")));
    for (const g of link.groups) facts.append(portRow(`  ${g.kind}`, `${g.symbols} (needed by ${g.users} functions): `
      + `${g.about}. ` + g.examples.join(", ") + (g.symbols > g.examples.length ? ", ..." : "")));
    if (link.duplicates.length) facts.append(portRow("  defined twice", link.duplicates.slice(0, 8)
      .map((d) => `${d.name} (${d.in.join(", ")})`).join("; ")));
  }
  const calls = report.calls;
  if (calls && calls.calls) {
    facts.append(portRow("Matched but suspicious", `${calls.calls.toLocaleString()} calls in `
      + `${calls.functions.toLocaleString()} functions disagree with the function they call (last WebAssembly build)`));
    for (const k of calls.kinds) facts.append(portRow(`  ${k.about}`, `${k.calls} calls in ${k.functions} functions: `
      + `${k.why}. ` + k.examples.join(", ") + (k.calls > k.examples.length ? ", ..." : "")));
  }
  const behaviour = report.behaviour;
  if (behaviour) {
    facts.append(portRow("Behaves like the original", `${behaviour.same.toLocaleString()} the same`
      + (behaviour.return_addresses ? ` (${behaviour.return_addresses} storing a return address C doesn't have)` : "")
      + ", "
      + `${behaviour.differs} differ, ${behaviour.not_reached.toLocaleString()} not reached, ${behaviour.errors} couldn't `
      + `run (each matched function's first call in ${behaviour.settings.vis} VIs; `
      + `${new Date(behaviour.at * 1000).toLocaleString()})`));
    if (behaviour.examples.length) facts.append(portRow("  differ", behaviour.examples.join("; ")
      + (behaviour.differs > behaviour.examples.length ? "; ..." : "")));
  }
  const recomp = report.recomp;
  if (recomp) {
    facts.append(portRow("Recompiled (N64Recomp)", `${recomp.functions.toLocaleString()} of the split's functions and `
      + `${recomp.found} it doesn't list, as C in ${recomp.files} files: ${recomp.stubs} set aside as stubs, `
      + `${recomp.runtime} for the runtime to provide, `
      + (recomp.errors ? `${recomp.errors} compile error${recomp.errors === 1 ? "" : "s"}` : "the C compiles")
      + ` (${new Date(recomp.at * 1000).toLocaleString()})`));
    for (const error of recomp.error_examples || []) facts.append(portRow("  compile error", error));
    if (recomp.stub_examples.length) facts.append(portRow("  set aside", recomp.stub_examples.join(", ")
      + (recomp.stubs > recomp.stub_examples.length ? ", ..." : "")));
    if (recomp.found_examples.length) facts.append(portRow("  not in the split", recomp.found_examples.join(", ")
      + (recomp.found > recomp.found_examples.length ? ", ..." : "")));
  }
  const shift = report.shiftability;
  if (shift && shift.total) {
    facts.append(portRow("Survives size changes", `${shift.passed} of ${shift.total} shifted builds pass`
      + (shift.failed ? `, ${shift.failed} failed` : "")
      + ` (+0x${(shift.settings?.delta || 0).toString(16).toUpperCase()} bytes; `
      + `${new Date(shift.at * 1000).toLocaleString()})`));
  }
  const assets = report.assets;
  if (assets) facts.append(portRow("Asset map", `${assets.resources} resources, `
    + Object.entries(assets.groups).map(([g, b]) => `${g} ${b.toLocaleString()} bytes`).join(", ")
    + (assets.unknown ? `; ${assets.unknown.toLocaleString()} bytes ROM Explorer can't name yet` : "")
    + (assets.written ? ` (written to ${assets.folder})` : ", not written yet")
    + (assets.extracted && assets.extracted.current
      ? `; extracted: ${assets.extracted.mapped} of ${assets.extracted.total} are the ROM's bytes` : "")));
  lastPortReport = report;
  renderPortBuildChoices(report.build_modes || []);
  renderPortSteps(report);
  renderPortNextAction(report);
  renderScreenshotSheet(report);
  renderPlaythrough(report);
  renderRecompileDiscoveries(report.recomp);
  portRenderedSlug = S.slug;
  attachPlay(report.play);
  if (report.pictures_available && picturesOptionsSlug !== S.slug) { picturesOptionsSlug = S.slug; loadPictureOptions(S.slug); }
  renderTraceCard(report);
  const todo = $("portBlockers");
  todo.replaceChildren(...report.blockers.map((b) => { const li = document.createElement("li"); li.textContent = b; return li; }));
  $("portReady").textContent = report.ready ? "Nothing found in the way of a port." : "Next, in order";
}

/* A log with what beginWork and showJobError put before it (its status line, progress bar and error), moved
   together: a refresh that moved the log alone left a running build's bar in the step list it replaced. The log
   moves in its frame (base.js, frameJoblog): moving the pre alone left its Copy button behind in an empty frame. */
const withWork = (log) => [log._workStatus, log._workBar, log._errorBox, log._frame || log].filter(Boolean);

const pct = (part, whole) => (whole > 0 ? Math.max(0, Math.min(100, Math.round(100 * part / whole))) : null);

function recompileStep(report) {
  const result = report.recomp;
  const success = result?.succeeded != null;
  const share = success && result.total > 0 ? Math.floor(100 * result.succeeded / result.total) : null;
  return {
    title: "Recompile It", stage: "play", eta: "~10s", pct: share, diagnostic: true,
    emptyMeter: report.recomp_available && !success,
    count: success ? `${result.succeeded.toLocaleString()} of ${result.total.toLocaleString()} functions recompiled successfully`
      : result ? "Run N64Recomp again to measure how many functions recompile successfully." : "",
    status: recompileRun?.slug === S.slug ? (recompileRun.adding ? "Adding functions…" : "Recompiling…")
      : null,
    unavailable: !report.recomp_available,
    detail: report.recomp_available
      ? "Run N64Recomp early to check how the ROM was split. It translates ROM instructions to C and looks for "
        + "functions the split missed. Review any functions it sets aside and any generated C that fails to compile."
      : report.mode === "project" ? "This project starts from source files. Recompilation needs an imported ROM."
        : "This console needs a supported static recompiler to check its ROM split.",
    summary: result ? `${result.found} functions found outside the split · ${result.stubs} set aside · ${result.errors} compile error${result.errors === 1 ? "" : "s"}. See the full report for examples.` : "",
    buttons: report.recomp_available ? ["portRecompile", "portRecompileStop"] : [],
    logs: report.recomp_available ? ["portRecompileLog", "portDiscoveries"] : [],
  };
}

/* The steps, from the report: each {title, pct (null: done or not, no share to show), detail, buttons and logs (the
   panel's own elements, moved into the step)}. */
// Fix calls by old names has work only where the link check found a call to a renamed function or to a static one;
// it stays while it runs, so a refresh doesn't drop its button mid-job.
function needsRenamedCalls(link) {
  return !!link?.groups?.some((g) => g.kind === "renamed" || g.kind === "static") || !!$("portRenameCalls")?.disabled;
}

const PORT_STAGES = [
  { id: "play", title: "1. Play & Test Now", note: "Build and run the game in compatibility mode" },
  { id: "verify", title: "2. Verify Accuracy", note: "Compare runtime rendering, behaviour, state, and sound against the console" },
  { id: "shift", title: "3. Shiftability & Modding", note: "Confirm the game survives code and data size changes" },
  { id: "direct", title: "4. Direct 64-bit Native Port", note: "Required for a native 64-bit C port (libultraship / Torch); optional for compatibility mode" },
];

function portSteps(report) {
  const code = report.code, pc = report.pc, link = report.link, assets = report.assets, calls = report.calls;
  const behaviour = report.behaviour, compared = behaviour ? behaviour.same + behaviour.differs : 0, pictures = report.pictures;
  const state = report.state, sound = report.sound, scan = report.render_scan, shift = report.shiftability, order = report.byte_order;
  const library = code.replaced + code.native + (code.glue || 0);
  const remainingCount = (code.game_asm || 0) + (code.open || 0);
  const remainingLabel = code.game_asm && code.open ? `${code.game_asm} still in assembly, ${code.open} not matched yet`
    : code.game_asm ? `${code.game_asm} still in assembly` : code.open ? `${code.open} not matched yet` : "";
  const hasRemainingNames = !!((report.names?.open?.length || 0) + (report.names?.game_asm?.length || 0));
  const romStale = !!report.rom_data?.stale;

  const steps = [
    // Stage 1: Play & Test Now
    recompileStep(report),
    { title: "Play it", stage: "play", eta: "~1–3 min first build", pct: null, play: true,
      detail: "Play your last save using the selected build mode and runtime. Building also unlocks Calls agree and runtime checks.",
      buttons: ["portPlay", "portBeside", "portStop"],
      logs: ["portPlayLog"] },
    { title: "Calls agree with what they call", stage: "play", eta: "~30s", pct: calls ? pct(code.total - calls.functions, code.total) : null,
      detail: calls ? ((calls.calls ? `${calls.calls.toLocaleString()} calls in ${calls.functions.toLocaleString()} `
        + "functions match but disagree with the function they call: a port can behave differently there"
        : "every call agrees with the function it calls")
        + (calls.unmatched_calls ? ` (${calls.unmatched_calls.toLocaleString()} more to ${(calls.unmatched_callees || 0).toLocaleString()} unmatched functions, resolved as they are matched)` : ""))
        : "after Play builds the game",
      drawer: calls?.callees?.length ? {label: `${calls.calls.toLocaleString()} calls`,
        title: "Show the functions their callers disagree with, and why Make calls agree kept their C", open: () => openPortCallees(calls.callees)} : null,
      help: {title: "What it means for calls to disagree", html: CALLS_HELP},
      buttons: calls && calls.calls ? ["portFixCalls"] : [], logs: ["portFixCallsLog"] },

    // Stage 2: Verify Accuracy
    ...(report.mode === "project" ? [] : [{ title: "Draws without faults", stage: "verify", eta: "~20–60s",
      pct: scan ? (scan.frames ? pct(scan.frames - scan.flagged, scan.frames) : 0) : null,
      detail: !scan ? "not scanned yet: Scan for rendering faults runs the game with a scripted controller and looks through its frames"
        : !scan.frames ? `0 frames drawn in ${scan.settings.seconds} seconds: the port may have stalled at boot or needs a longer run`
          + (scan.stopped ? `; stopped early: ${scan.stopped}` : "")
        : `${scan.flagged.toLocaleString()} of ${scan.frames.toLocaleString()} frames look wrong (every ${scan.settings.every}th frame of `
          + `${scan.settings.seconds} seconds)` + (scan.stopped ? `; the game stopped early: ${scan.stopped}` : ""),
      scanFlagged: scan?.runs || 0,
      buttons: ["portScan", "portScanStop", "portScanSettings"], logs: ["portScanLog"] }]),
    { title: "Pictures match the console", stage: "verify", eta: "~1–3 min", pct: pictures ? pct(pictures.same, pictures.compared) : null,
      detail: !report.pictures_available ? "needs a reversing emulator for this console"
        : !pictures ? "not checked yet: Check pictures draws the console's frames and the port's from memory and compares them"
        : `${pictures.same.toLocaleString()} of ${pictures.compared.toLocaleString()} pictures match (${pictures.exact} identical, `
          + `${pictures.shifted} within ${pictures.settings.tolerance} px)` + (pictures.differ ? `, ${pictures.differ} differ` : ""),
      drawer: pictures?.differing?.length ? {label: `${pictures.differ} differ`,
        title: "Show the pictures that differ: the console's, the port's and their difference", open: () => openPortPictures(pictures)} : null,
      buttons: report.pictures_available ? ["portPictures", "portPicturesStop", "portPicturesSettings"] : [],
      logs: ["portPicturesLog"] },
    { title: "Behaves like the original", stage: "verify", eta: "~1–3 min", pct: compared ? pct(behaviour.same, compared) : null,
      detail: !report.behaviour_available ? "needs a reversing emulator and a static recompiler for this console"
        : !behaviour ? "not checked yet: Check behaviour runs each matched function's first call both ways"
        : `${behaviour.same.toLocaleString()} of ${compared.toLocaleString()} functions the game reached behave the same`
          + (behaviour.differs ? `, ${behaviour.differs} differ` : "")
          + `; ${behaviour.not_reached.toLocaleString()} not reached in ${behaviour.settings.vis} VIs`,
      buttons: report.behaviour_available ? ["portBehaviour", "portBehaviourStop", "portBehaviourSettings"] : [],
      logs: ["portBehaviourLog"] },
    { title: "Game state matches the console", stage: "verify", eta: "~1–3 min", pct: state ? pct(state.frames - state.differing_frames, state.frames) : null,
      detail: !report.pictures_available ? "needs a reversing emulator for this console"
        : !state ? "not checked yet: Check state reads the structs you name from the console's memory and the port's at the same frames and names the first that differs"
        : state.first ? state.sentence + ` (${state.differences.toLocaleString()} differences in ${state.differing_frames} of ${state.frames} frames)`
        : `the ${state.frames} frames read hold the same state`,
      drawer: state?.list?.length ? {label: `${state.differences.toLocaleString()} differ`,
        title: "Show every field that differs, first frame first", open: () => openPortState(state)} : null,
      buttons: report.pictures_available ? ["portState", "portStateStop", "portStateSettings"] : [],
      logs: ["portStateLog"] },
    { title: "Sound matches the console", stage: "verify", eta: "~1–3 min", pct: sound?.sounding ? pct(sound.same, sound.sounding) : sound ? 100 : null,
      detail: !report.pictures_available ? "needs a reversing emulator for this console"
        : !sound ? "not checked yet: Check sound logs the sound both sides play through the same controller script and compares them quarter second by quarter second"
        : sound.first ? sound.sentence + ` (${sound.differences.toLocaleString()} differences in ${sound.sounding.toLocaleString()} quarter seconds that sound)`
        : `the ${sound.sounding.toLocaleString()} quarter seconds that sound agree (${Math.round(sound.seconds)} seconds compared)`,
      drawer: sound?.list?.length ? {label: `${sound.differences.toLocaleString()} differ`,
        title: "Show every moment the sound differs, and listen to the console and the port side by side", open: () => openPortSound(sound)} : null,
      buttons: report.pictures_available ? ["portSound", "portSoundStop", "portSoundSettings"] : [],
      logs: ["portSoundLog"] },
    ...(report.mode === "project" ? [] : [{ title: "Reads agree with the console's byte order", stage: "verify", eta: "~1–3 min",
      pct: order ? (order.lines ? null : 100) : null,
      detail: !order ? "not checked yet: Check byte order plays an instrumented build and lists the reads that see bytes written at another size"
        : order.lines ? `${order.reads.toLocaleString()} reads on ${order.lines.toLocaleString()} lines saw different bytes than the console's`
        : "no read saw bytes written at another size",
      drawer: order?.lines ? {label: `${order.lines.toLocaleString()} lines`,
        title: "Show the lines that read bytes written at another size, and the lines that wrote them", open: () => openPortByteOrder(order)} : null,
      buttons: ["portByteOrder", "portByteOrderStop", "portByteOrderSettings"],
      logs: ["portByteOrderLog"] }]),

    // Stage 3: Shiftability & Modding
    { title: "No addresses written as numbers", stage: "shift", pct: report.addresses.literals ? pct(code.total - report.addresses.functions, code.total) : 100,
      detail: report.addresses.literals ? `${report.addresses.literals} in ${report.addresses.functions} functions` : "none left",
      drawer: report.addresses.literals && report.addresses.examples?.length ? {
        label: `${report.addresses.functions} functions`,
        title: "Show functions that write raw numeric addresses",
        open: () => openPortAddresses(report.addresses),
      } : null },
    ...(report.mode === "project" ? [] : [{ title: "Survives size changes", stage: "shift", eta: "~1–3 min",
      pct: shift && shift.total ? pct(shift.passed, shift.total) : null,
      detail: !report.shiftability_available ? "needs a rebuildable ROM export and a reversing emulator for this console"
        : !shift || !shift.total ? "not checked yet: Check shiftability pads .text, .data, .rodata, .bss and ROM offsets one at a time and checks whether the ROM still runs and draws the same frames"
        : `${shift.passed} of ${shift.total} shifted builds pass`
          + (shift.failed ? ` (${shift.probes.filter((p) => !p.passed).map((p) => `${p.section === "port_data" ? "port data" : "." + p.section}: ${p.status.replace("_", " ")}`).join(", ")})` : "")
          + ` (+0x${(shift.settings?.delta || 0).toString(16).toUpperCase()} bytes)`,
      drawer: shift?.probes?.length ? {label: `${shift.passed}/${shift.total} probes`,
        title: "Show each shifted section's result, pinned symbols, and any differing frames",
        open: () => openPortShiftability(shift)} : null,
      buttons: report.shiftability_available ? ["portShiftability", "portShiftabilityStop", "portShiftabilitySettings"] : [],
      logs: ["portShiftabilityLog"] }]),

    // Stage 4: Direct 64-bit Native Port
    { title: "The game's code in C", stage: "direct", pct: pct(code.c, code.total),
      detail: `${code.c.toLocaleString()} of ${code.total.toLocaleString()} functions`
        + (remainingLabel ? `; ${remainingLabel}` : ""),
      drawer: remainingCount && hasRemainingNames ? {
        label: remainingLabel,
        title: "Show functions still in assembly or not matched yet",
        open: () => openPortRemainingCode(report.names),
      } : null },
    { title: "Library code accounted for", stage: "direct", pct: pct(library, library + code.library_other),
      detail: `${code.replaced} the kit replaces, ${code.native} compiled as it is, ${code.glue || 0} from the port's glue`
        + (code.library_other ? `, ${code.library_other} other` : "") },
    { title: "The game's data as C", stage: "direct", eta: "~30s", pct: report.data.units != null && report.data.symbols ? pct(report.data.units, report.data.symbols) : null,
      detail: `${(report.data.units || 0).toLocaleString()} data units in C, for ${report.data.symbols.toLocaleString()} symbols the code reaches`,
      buttons: ["portDrafts"], logs: ["portDraftLog"] },
    { title: "Compiles for a PC", stage: "direct", eta: "~20s", pct: pc ? pct(pc.ok + pc.warned, pc.total) : 0,
      detail: pc ? `${(pc.ok + pc.warned).toLocaleString()} of ${pc.total.toLocaleString()} functions compile, ${pc.failed} don't`
        : "not tried yet", drawer: pc?.failures?.length ? {label: `${pc.failures.length.toLocaleString()} don't`,
          title: "Show the functions that don't compile, with their first error", open: () => openPortFailures(pc.failures)} : null,
        buttons: ["portCompile"], logs: ["portCompileLog"] },
    { title: "Links for a PC", stage: "direct", pct: link ? (link.undefined || link.duplicates.length ? null : 100) : 0,
      detail: link ? `${link.undefined.toLocaleString()} symbols needed and defined nowhere`
        + (link.duplicates.length ? `, ${link.duplicates.length} defined twice` : "") : "after Compile for PC",
      buttons: needsRenamedCalls(link) ? ["portRenameCalls"] : [], logs: ["portRenameLog"] },
    { title: "Assets extracted", stage: "direct", eta: "~5s", pct: assets ? (assets.extracted && assets.extracted.current ? pct(assets.extracted.mapped, assets.extracted.total)
        : assets.written ? 50 : 0) : 0,
      detail: (assets ? `${assets.resources} resources mapped` + (assets.extracted && assets.extracted.current
        ? `, ${assets.extracted.mapped} of ${assets.extracted.total} extracted` : assets.written ? ", not extracted yet" : ", map not written yet")
        : "map not written yet") + (romStale ? " (ROM Explorer scan is older than the current layout)" : ""),
      buttons: ["portAssets", "portExtract", ...(romStale ? ["portOpenRomExplorer"] : [])], logs: ["portAssetsLog", "portExtractLog"] },
  ];

  if (report.mode === "project") {
    const limits = report.limitations;
    const byTitle = (t) => steps.find((x) => x.title === t);
    const codeStep = byTitle("The game's code in C");
    const libStep = byTitle("Library code accounted for");
    const addrStep = byTitle("No addresses written as numbers");
    const callStep = byTitle("Calls agree with what they call");
    if (libStep && limits.library) libStep.detail += ` ${limits.library}`;
    if (codeStep) {
      codeStep.detail += code.unread ? `; ${code.unread} matched without readable C/C++` : "";
      if (!code.total) codeStep.detail = "Finish setup and choose Check again to measure the project's functions.";
    }
    for (const [title, key] of [["The game's data as C", "data"], ["Compiles for a PC", "compiles"], ["Links for a PC", "links"],
        ["Assets extracted", "assets"], ["Play it", "play"]]) {
      const step = byTitle(title);
      if (!step) continue;
      step.pct = null;
      step.detail = limits[key];
      step.buttons = [];
      step.logs = [];
      step.unavailable = true;
    }
    if (addrStep) {
      addrStep.detail = `${report.addresses.literals} in ${report.addresses.functions} inspected functions. ${limits.addresses}`;
      if (code.unread || !code.total || report.addresses.checked === false) addrStep.pct = null;
    }
    if (callStep) callStep.detail = "Call checks need a project port build.";
  }
  return steps;
}

// What "calls disagree" means, with an example, in the shared side drawer (the ? beside the step's title).
const CALLS_HELP = `<p>A call <b>disagrees</b> when the C of the function being called says one thing and the function calling it
assumes another. Take two functions in a game:</p>
<pre>// the function being called, as the game's matched C has it
void getScore(void *arg0) {
    ...
}

// a function that calls it
void showHud(void) {
    int s = getScore(player);   // takes a result, passes one argument
}</pre>
<p><code>getScore</code> is declared <code>void</code>, so it returns nothing. <code>showHud</code> still uses its result as if it
were an <code>int</code>.</p>
<h4>Why the game still works on the console</h4>
<p>On the N64's MIPS processor a function's result is left in a register (<code>$v0</code>) and arguments travel in other
registers. The original code really did return a value in <code>$v0</code>; the decompiled C just has the wrong return type.
The compiler builds the same bytes either way, so the function still matches.</p>
<h4>Why it breaks in a port</h4>
<p>A modern compiler for a PC or the browser reads the C as written. A <code>void</code> function returns nothing, so
<code>showHud</code> gets garbage instead of the score. The browser build bridges this by copying <code>$v0</code> as MIPS did,
but that is a workaround. The same happens with arguments:</p>
<ul><li><b>Too few or too many:</b> <code>showHud</code> calls <code>getScore(player, 3)</code> but <code>getScore</code> is declared
with one argument.</li><li><b>Wrong size:</b> one side says <code>u8</code> and the other <code>s32</code>.</li></ul>
<h4>What Make calls agree does</h4>
<p>It fixes the called function's definition to match how everyone calls it:</p>
<pre>s32 getScore(void *arg0) {
    return computeScore(arg0);   // its last call's value is the result
}</pre>
<p>That compiles to the same bytes on the console, so the match is kept. Where the console's compiler would build different
bytes, the new C goes behind <code>#ifdef PORT</code> with the old C in the <code>#else</code>. The count in this step is how
many calls like this still disagree.</p>`;

// A list of functions in the shared side drawer, one row each with a link to the function, its details and a sortable
// table (AGENTS.md: a count that needs action opens this). `cols` are {label, get(row), num?}; the first is the link.
function openPortTable(title, intro, rows, cols) {
  let key = 0, dir = 1;
  const body = dialog(title, `<p class="small muted"></p><table class="compiler-table port-failure-table"><thead><tr></tr></thead><tbody></tbody></table>`, "port-table");
  body.querySelector("p").textContent = intro;
  const draw = () => {
    const col = cols[key], value = (r) => col.get(r);
    const sorted = [...rows].sort((x, y) => {
      const a = value(x), b = value(y);
      if (a === "" || a == null) return 1;
      if (b === "" || b == null) return -1;
      return (col.num ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true})) * dir;
    });
    body.querySelector("tr").replaceChildren(...cols.map((c, i) => {
      const th = document.createElement("th"); th.scope = "col";
      th.setAttribute("aria-sort", i === key ? (dir > 0 ? "ascending" : "descending") : "none");
      const sort = document.createElement("button"); sort.type = "button"; sort.className = "ghost small-btn";
      sort.textContent = c.label + (i === key ? (dir > 0 ? " ▲" : " ▼") : "");
      sort.onclick = () => { dir = i === key ? -dir : (c.num ? -1 : 1); key = i; draw(); };
      th.append(sort); return th;
    }));
    body.querySelector("tbody").replaceChildren(...sorted.map((r) => {
      const tr = document.createElement("tr");
      cols.forEach((c, i) => {
        const td = document.createElement("td");
        if (i === 0 && !c.plain) {  // a function's name opens it; `plain` is for a first column that names no function
          const link = document.createElement("button"); link.type = "button"; link.className = "ghost small-btn mono";
          link.textContent = c.get(r); link.onclick = () => { closeDialog(); openFn(c.get(r)); };
          td.append(link);
        } else { td.className = "small"; td.textContent = c.get(r) ?? ""; }
        tr.append(td);
      });
      return tr;
    }));
  };
  draw();
}

// The functions a PC compile refuses: their error kinds and the first error clang gave.
function openPortFailures(failures) {
  openPortTable(`${failures.length.toLocaleString()} functions that don't compile for a PC`,
    "Compile for PC refuses these. Open a function to see its C and fix it; the first error is shown here.", failures, [
      {label: "Function", get: (f) => f.name},
      {label: "Kind", get: (f) => f.kinds.join(", ") || "error"},
      {label: "First error", get: (f) => f.message ? `${f.file || "line"}${f.file ? ":" : " "}${f.line}: ${f.message}` : ""}]);
}

// The lines that read bytes another line wrote at a different size (port/byte_order.py): a PC reads them differently.
function openPortByteOrder(order) {
  const rows = order.findings.map((f) => ({...f, place: `${f.file}:${f.line}`,
    wrote: f.writers.map((w) => `${w.file}:${w.line} (${w.size}-byte)`).join(", ")}));
  openPortTable(`${order.lines.toLocaleString()} lines that read a different value on a PC`,
    "The console is big-endian and a PC little-endian, so bytes written at one size and read at another differ. "
    + "Each line shows how often it read such bytes, the frame it first did, and the lines that wrote them. Fix a read by "
    + "putting the PC's version behind #ifdef PORT, the original under #else." + (order.truncated ? ` The ${order.truncated} least frequent are not listed.` : ""), rows, [
      {label: "Reading line", get: (r) => r.place, plain: true},
      {label: "Size", get: (r) => r.size, num: true},
      {label: "Reads", get: (r) => r.count, num: true},
      {label: "First frame", get: (r) => r.first_frame, num: true},
      {label: "Written by", get: (r) => r.wrote}]);
}

// The functions whose definitions their callers disagree with, and why Make calls agree left each one's C alone.
function openPortCallees(callees) {
  openPortTable(`${callees.length.toLocaleString()} functions their callers disagree with`,
    "Each function's definition differs from how its callers call it. Make calls agree rewrites them where the console "
    + "build still matches; the reason shown is why it kept a function's C. Open one to change its C by hand.", callees, [
      {label: "Function", get: (c) => c.name},
      {label: "Calls", get: (c) => c.calls, num: true},
      {label: "Callers", get: (c) => c.callers, num: true},
      {label: "Disagreement", get: (c) => c.kinds.join(", ")},
      {label: "Why its C was kept", get: (c) => c.refused || "not tried yet since the last build"}]);
}

// Functions that write raw numeric addresses instead of symbol references.
function openPortAddresses(addresses) {
  const rows = (addresses.examples || []).map((name) => ({ name }));
  openPortTable(`${addresses.functions.toLocaleString()} functions writing addresses as numbers`,
    `These functions contain ${addresses.literals.toLocaleString()} hardcoded numeric addresses. Replace each with a symbol so the port and mods can shift memory safely.`,
    rows, [{ label: "Function", get: (r) => r.name }]);
}

// Functions that still need C for a full direct port (unmatched or assembly).
function openPortRemainingCode(names) {
  const rows = [
    ...(names?.open || []).map((name) => ({ name, kind: "not matched" })),
    ...(names?.game_asm || []).map((name) => ({ name, kind: "assembly" })),
  ];
  openPortTable(`${rows.length.toLocaleString()} functions without C`,
    "Open a function to match it or write C behind #ifdef PORT for a direct 64-bit native port.",
    rows, [{ label: "Function", get: (r) => r.name }, { label: "State", get: (r) => r.kind }]);
}

function recommendedPortAction(report) {
  if (!report || report.mode === "project") return null;
  const mode = portBuild.mode || "compatibility";
  if (mode === "direct") {
    if (!report.pc) return { title: "Compile for PC", why: "Check which functions compile cleanly for a 64-bit PC.", button: "portCompile" };
    if (needsRenamedCalls(report.link)) return { title: "Fix calls by old names", why: "Update callers still using pre-polish function names.", button: "portRenameCalls" };
    if (report.data?.symbols && !(report.data?.units > 0)) return { title: "Write data as C from the code", why: "Lift referenced data symbols into typed C units.", button: "portDrafts" };
    if (!report.assets?.extracted?.current) return { title: "Extract with Torch", why: "Build the asset archive needed by a direct native port.", button: "portExtract" };
    return null;
  }
  if (report.recomp_available && !report.recomp) return { title: "Run N64Recomp", why: "Check the ROM split early and generate fallback C for unmatched functions (~10s).", button: "portRecompile" };
  if (!report.calls && portBuildAvailable()) return { title: "Build & Play", why: "Build the compatibility port to play it now and unlock call & runtime checks.", button: "portPlay" };
  if (report.calls?.calls) return { title: "Make calls agree", why: `${report.calls.calls.toLocaleString()} calls disagree with their callee's C signature.`, button: "portFixCalls" };
  if (!report.render_scan) return { title: "Scan for rendering faults", why: "Run a quick automated smoke test of the port's rendering.", button: "portScan" };
  if (report.pictures_available && !report.pictures) return { title: "Check pictures", why: "Compare the port's rendered frames pixel-for-pixel against the console emulator.", button: "portPictures" };
  if (report.shiftability_available && !report.shiftability) return { title: "Check shiftability", why: "Verify the game survives code and data size changes.", button: "portShiftability" };
  return null;
}

function renderPortNextAction(report) {
  const banner = $("portNextAction");
  if (!banner) return;
  const next = recommendedPortAction(report);
  if (!next || !$(next.button)) { banner.hidden = true; banner.replaceChildren(); return; }
  banner.hidden = false;
  const text = document.createElement("div");
  const title = document.createElement("b"); title.textContent = `Recommended next step: ${next.title}`;
  const why = document.createElement("p"); why.className = "small muted"; why.textContent = next.why;
  text.append(title, why);
  const go = document.createElement("button"); go.type = "button"; go.className = "primary small-btn";
  go.textContent = next.title;
  go.onclick = () => { const target = $(next.button); if (target && !target.disabled) target.click(); };
  banner.replaceChildren(text, go);
}

function updatePortStageEmphasis() {
  const list = $("portSteps");
  if (!list) return;
  const compat = (portBuild.mode || "compatibility") === "compatibility";
  for (const child of list.children) {
    if (child.dataset?.stage === "direct") child.classList.toggle("secondary", compat);
  }
}

function renderPortSteps(report, steps = portSteps(report)) {
  const list = $("portSteps");
  if (!list) return;
  const parked = $("portParked");
  for (const id of ["portDrafts", "portCompile", "portRenameCalls", "portFixCalls", "portAssets", "portExtract", "portOpenRomExplorer", "portPlay", "portBeside", "portStop",
    "portBehaviour", "portBehaviourStop", "portBehaviourSettings", "portScan", "portScanStop", "portScanSettings", "portPictures", "portPicturesStop", "portPicturesSettings", "portByteOrder", "portByteOrderStop", "portByteOrderSettings", "portState", "portStateStop", "portStateSettings", "portSound", "portSoundStop", "portSoundSettings", "portShiftability", "portShiftabilityStop", "portShiftabilitySettings", "portRecompile", "portRecompileStop"]) {
    if (parked && $(id)) parked.append($(id));  // back where they wait, then into their step
  }
  for (const id of ["portDraftLog", "portCompileLog", "portRenameLog", "portFixCallsLog", "portAssetsLog", "portExtractLog", "portPlayLog",
    "portBehaviourLog", "portScanLog", "portPicturesLog", "portByteOrderLog", "portStateLog", "portSoundLog", "portShiftabilityLog", "portRecompileLog", "portDiscoveries"]) {
    if (parked && $(id)) parked.append(...withWork($(id)));
  }
  const shown = steps.filter((s) => !s.diagnostic && s.pct != null);
  const totalSteps = report.mode === "project" ? steps.filter((s) => !s.diagnostic).length : shown.length;
  const overall = totalSteps ? Math.round(shown.reduce((a, s) => a + s.pct, 0) / totalSteps) : 0;
  $("portOverall").textContent = overall + "%";
  $("portOverallBar").style.width = overall + "%";

  const nodes = [];
  let lastStage = null;
  const compat = (portBuild.mode || "compatibility") === "compatibility";
  steps.forEach((step, i) => {
    if (steps.length > 1 && step.stage && step.stage !== lastStage) {
      lastStage = step.stage;
      const meta = PORT_STAGES.find((s) => s.id === step.stage);
      if (meta) {
        const heading = document.createElement("li");
        heading.className = "port-stage-head";
        heading.setAttribute("role", "presentation");
        heading.dataset.stage = meta.id;
        const wrap = document.createElement("div");
        const h3 = document.createElement("h3"); h3.textContent = meta.title;
        const note = document.createElement("span"); note.className = "small muted"; note.textContent = meta.note;
        wrap.append(h3, note);
        heading.append(wrap);
        nodes.push(heading);
      }
    }
    const row = document.createElement("li");
    const state = step.play ? "play" : step.pct === 100 ? "done" : step.pct > 0 ? "part" : "todo";
    row.className = "port-step " + state + (step.stage === "direct" && compat ? " secondary" : "");
    if (step.stage) row.dataset.stage = step.stage;
    const mark = document.createElement("span"); mark.className = "port-mark";
    mark.textContent = String(i + 1);
    const body = document.createElement("div"); body.className = "port-body";
    const head = document.createElement("div"); head.className = "port-step-head";
    const title = document.createElement("b"); title.textContent = step.title;
    const share = document.createElement("span"); share.className = "port-pct";
    if (step.diagnostic) share.id = "portRecompileState";
    share.textContent = step.status || (step.unavailable ? "not checked" : step.pct == null ? (step.play ? "" : "to do") : step.pct + "%");
    if (step.help) {  // a ? beside the title explains the step in the side drawer
      const help = document.createElement("button"); help.type = "button"; help.className = "port-help";
      help.textContent = "?"; help.setAttribute("aria-label", step.help.title); help.title = step.help.title;
      help.onclick = () => dialog(step.help.title, step.help.html, "port-help");
      title.append(" ", help);
    }
    head.append(title, share);
    const detail = document.createElement("p"); detail.className = "small muted"; detail.textContent = step.detail;
    if (step.drawer && step.detail.includes(step.drawer.label)) {  // the count opens the list in the side drawer
      const open = document.createElement("button"); open.type = "button"; open.className = "link-btn";
      open.textContent = step.drawer.label;
      open.title = step.drawer.title;
      open.onclick = step.drawer.open;
      const [before, ...after] = step.detail.split(step.drawer.label);
      detail.replaceChildren(before, open, after.join(step.drawer.label));
    }
    if (step.scanFlagged) {  // the count opens the frames
      const open = document.createElement("button"); open.type = "button"; open.className = "link-btn";
      open.textContent = `${step.scanFlagged.toLocaleString()} findings`;
      open.title = "Show each run of flagged frames with its picture and graphics task";
      open.onclick = () => openRenderFaults();
      detail.append(" ", open);
    }
    body.append(head);
    if (step.pct != null || step.emptyMeter) {
      const meter = document.createElement("div"); meter.className = "meter";
      if (step.count && step.pct != null) {
        meter.setAttribute("role", "meter");
        meter.setAttribute("aria-label", "Successfully recompiled functions");
        meter.setAttribute("aria-valuenow", String(step.pct));
        meter.setAttribute("aria-valuetext", step.count);
      } else if (step.emptyMeter) meter.setAttribute("aria-hidden", "true");
      const fill = document.createElement("i"); fill.style.width = (step.pct ?? 0) + "%"; meter.append(fill);
      body.append(meter);
    }
    if (step.count) {
      const count = document.createElement("p"); count.className = "small muted";
      count.textContent = step.count;
      body.append(count);
    }
    body.append(detail);
    if (step.summary) {
      const summary = document.createElement("p");
      summary.className = "small muted";
      summary.textContent = step.summary;
      body.append(summary);
    }
    const actions = document.createElement("div"); actions.className = "row port-actions";
    for (const id of step.buttons || []) if ($(id)) actions.append($(id));
    if (actions.children.length) {
      if (step.eta) {
        const eta = document.createElement("span"); eta.className = "port-eta"; eta.textContent = step.eta;
        actions.append(eta);
      }
      body.append(actions);
    }
    for (const id of step.logs || []) if ($(id)) body.append(...withWork($(id)));
    row.append(mark, body);
    nodes.push(row);
  });
  list.replaceChildren(...nodes);
}

async function loadPortReadiness() {
  if (!$("portPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug, epoch = ++portEpoch, log = $("portWork");
  loadDevBoot();
  loadInspectorEditor();
  loadSelftest();
  wirePictureOptions();
  if (portBuild.slug !== slug) {
    portBuild = {slug, mode: "compatibility", runtime: "wasm", exportable: true};
    $("portBuildChoices").hidden = true;
  }
  showJobError(log, "");
  const exportOptions = loadPortExportOptions(slug);
  const recompileStatus = loadRecompileStatus(slug, epoch);
  const finish = beginWork(log, "Reading the project", [$("portReload")], "Read.");
  try {
    // Draw the last saved report at once, then replace it with the fresh one.
    try {
      const saved = await api("/api/port-readiness?cached=1&slug=" + encodeURIComponent(slug));
      if (!saved.cache_miss && epoch === portEpoch && S.slug === slug) renderPortReadiness(saved);
    } catch (_) { /* no saved copy is not an error */ }
    const report = await api("/api/port-readiness?slug=" + encodeURIComponent(slug));
    if (epoch === portEpoch && S.slug === slug) renderPortReadiness(report);
  } catch (error) {
    if (epoch === portEpoch) showJobError(log, error.message);
  } finally { finish(); }
  await Promise.all([exportOptions, recompileStatus]);
}

let recompileRun = null;
let recompileSlug = null;
let recompileReview = null;

function renderRecompileDiscoveries(report) {
  const rows = report?.discoveries || [], panel = $("portDiscoveries");
  panel.hidden = !rows.length;
  const prior = recompileReview;
  const sameReport = prior?.slug === S.slug && prior.revision === report?.at;
  const selected = sameReport ? prior.selected : new Set();
  const previews = sameReport ? prior.previews : new Map();
  const state = recompileReview = {slug: S.slug, revision: report?.at, selected, previews, inputs: []};
  const busy = recompileRun?.slug === S.slug;
  const list = $("portDiscoveryList");
  const fragment = document.createDocumentFragment();
  const hex = (address) => address == null ? "Unavailable" : "0x" + address.toString(16).toUpperCase();
  const eligible = new Set();
  for (const row of rows) {
    const item = document.createElement("li");
    if (row.blocked) item.className = "blocked";
    const label = document.createElement("label");
    const input = document.createElement("input");
    input.type = "checkbox";
    input.disabled = !!busy || !!row.blocked;
    input.checked = !row.blocked && selected.has(row.vram);
    if (!row.blocked) {
      eligible.add(row.vram);
      state.inputs.push(input);
    }
    input.onchange = () => {
      if (input.checked) selected.add(row.vram);
      else selected.delete(row.vram);
      updateRecompileSelection();
    };
    const name = document.createElement("code"); name.textContent = row.name;
    label.append(input, name);
    const range = document.createElement("span"); range.className = "small muted";
    range.textContent = `${hex(row.vram)} · ROM ${hex(row.rom)} · ${row.size.toLocaleString()} bytes`;
    const evidence = document.createElement("p"); evidence.className = "small muted";
    evidence.textContent = row.why + (row.blocked ? ` · Can't be added: ${row.blocked}` : "")
      + (row.outside_range ? " · Outside the split's declared code ranges: adding it files these bytes as code." : "");
    item.append(label, range, evidence);
    if (row.unit) item.append(recompilePreview(state, row));
    fragment.append(item);
  }
  for (const address of selected) if (!eligible.has(address)) selected.delete(address);
  state.eligible = eligible;
  const blocked = rows.length - eligible.size;
  $("portDiscoverySummary").textContent = `${eligible.size.toLocaleString()} can be added`
    + (blocked ? ` · ${blocked.toLocaleString()} can't (the reason is on each row)` : "") + ".";
  $("portDiscoveryTitle").textContent = rows.length ? `Missing functions (${rows.length.toLocaleString()})` : "Missing functions";
  list.replaceChildren(fragment);
  updateRecompileSelection();
}

function recompilePreview(state, row) {
  const detail = document.createElement("details");
  const summary = document.createElement("summary");
  summary.textContent = "Review assembly";
  const log = document.createElement("pre");
  log.className = "joblog";
  detail.append(summary, log);
  const saved = state.previews.get(row.vram) || {};
  state.previews.set(row.vram, saved);
  detail.open = !!saved.open;
  let loading = false;
  async function load() {
    if (loading) return;
    if (saved.assembly) { log.textContent = saved.assembly; return; }
    showJobError(log, "");
    const finish = beginWork(log, "Reading assembly", [], "");
    loading = true;
    try {
      const url = `/api/recompile?slug=${encodeURIComponent(state.slug)}&preview=${row.vram}&revision=${state.revision}`;
      saved.request ??= api(url);
      const {assembly} = await saved.request;
      saved.assembly = assembly;
      log.textContent = assembly;
    } catch (error) {
      showJobError(log, error.message);
    } finally {
      saved.request = null;
      loading = false;
      finish();
    }
  }
  detail.ontoggle = () => {
    if (recompileReview !== state) return;
    saved.open = detail.open;
    if (detail.open) load();
  };
  if (detail.open) load();
  return detail;
}

function updateRecompileSelection() {
  const state = recompileReview, button = $("portDiscoveryAdd");
  const busy = recompileRun?.slug === S.slug;
  const count = state?.slug === S.slug ? state.selected.size : 0;
  const all = $("portDiscoveryAll"), eligible = state?.slug === S.slug ? state.eligible?.size || 0 : 0;
  all.disabled = !!busy || !eligible;
  all.checked = !!eligible && count === eligible;
  all.indeterminate = count > 0 && count < eligible;
  button.disabled = !!busy || !count;
  button.textContent = count ? `Add selected to split (${count.toLocaleString()})` : "Add selected to split";
  if (state?.slug === S.slug) for (const input of state.inputs) input.disabled = !!busy;
}


async function loadRecompileStatus(slug, epoch) {
  const log = $("portRecompileLog");
  if (recompileSlug !== slug) {
    recompileRun?.finish();
    recompileRun = null;
    recompileSlug = slug;
    renderRecompileDiscoveries(null);
    $("portRecompileStop").hidden = true;
    log.textContent = "";
    log.hidden = true;
    showJobError(log, "");
    if (log._workStatus) log._workStatus.textContent = "";
  }
  try {
    const status = await api("/api/recompile?slug=" + encodeURIComponent(slug));
    if (S.slug !== slug || epoch !== portEpoch) return;
    if (portRenderedSlug !== slug) {
      portRenderedSlug = null;
      renderPortSteps(status, [recompileStep(status)]);
    }
    if (status.job && !recompileRun) runRecompile(status.job);
  } catch (error) {
    if (S.slug === slug && epoch === portEpoch) showJobError(log, error.message);
  }
}

async function runRecompile(existing = null, selection = null) {
  if (recompileRun) return;
  const slug = S.slug, log = $("portRecompileLog"), stop = $("portRecompileStop");
  log.hidden = false; log.textContent = ""; log._showJobProgress = true;
  showJobError(log, "");
  const adding = !!selection || existing?.kind === "recompile-review";
  const finish = beginWork(log, adding ? "Adding functions to the split" : "Checking the ROM split with N64Recomp",
    [$("portRecompile")], adding ? "Reviewed functions added." : "ROM split checked.");
  const run = recompileRun = {slug, id: existing?.id, finish, adding};
  updateRecompileSelection();
  const active = () => recompileRun === run && S.slug === slug;
  const state = $("portRecompileState");
  if (state) state.textContent = adding ? "Adding functions…" : "Recompiling…";
  stop.hidden = false; stop.disabled = !existing; stop.textContent = adding ? "Stop adding functions" : "Stop recompiling";
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  let completed = false;
  try {
    if (!existing) {
      const {job} = await api("/api/recompile", {method: "POST", body: {slug, ...selection}});
      if (!active()) return;
      run.id = job;
      stop.disabled = false;
    }
    completed = !!await followJob(run.id, log, null, active);
  } catch (error) {
    if (active()) showJobError(log, error.message);
  } finally {
    if (recompileRun === run) {
      recompileRun = null;
      finish();
      updateRecompileSelection();
      stop.hidden = true;
      const current = $("portRecompileState");
      if (current) current.textContent = completed ? "Checked" : "Review the log";
    }
  }
  if (completed && S.slug === slug) await loadPortReadiness();
}

async function stopRecompile() {
  const run = recompileRun, stop = $("portRecompileStop");
  if (!run?.id || run.slug !== S.slug || stop.disabled) return;
  stop.disabled = true;
  stop.textContent = run.adding ? "Stopping…" : "Stopping recompilation…";
  try {
    await api("/api/job/cancel", {method: "POST", body: {id: run.id}});
  } catch (error) {
    if (recompileRun !== run || S.slug !== run.slug) return;
    showJobError($("portRecompileLog"), error.message);
    stop.disabled = false;
    stop.textContent = run.adding ? "Stop adding functions" : "Stop recompiling";
  }
}

async function draftPortData() {
  const slug = S.slug, log = $("portDraftLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Drafting the game's data from its code", [$("portDrafts"), $("portReload")],
                           "Data drafted.");
  try {
    const { job } = await api("/api/data-drafts", { method: "POST", body: { slug } });
    await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}

async function compileForPc() {
  const slug = S.slug, log = $("portCompileLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Compiling the game's C for a PC", [$("portCompile"), $("portReload")], "Compiled.");
  try {
    const { job } = await api("/api/pc-compile", { method: "POST", body: { slug } });
    await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}

async function writeAssetMap() {
  const slug = S.slug, log = $("portAssetsLog");
  log.hidden = false;
  showJobError(log, "");
  const finish = beginWork(log, "Writing the asset map", [$("portAssets"), $("portReload")], "Written.");
  try {
    const result = await api("/api/asset-map", { method: "POST", body: { slug } });
    log.textContent = `${result.resources} resources (${result.bytes.toLocaleString()} bytes) written to ${result.path}: `
      + result.files.join(", ");
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}

async function extractAssets() {
  const slug = S.slug, log = $("portExtractLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Extracting the assets with Torch", [$("portExtract"), $("portAssets"), $("portReload")],
                           "Extracted.");
  try {
    const { job } = await api("/api/asset-extract", { method: "POST", body: { slug } });
    await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}
