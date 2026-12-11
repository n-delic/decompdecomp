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

/* Check behaviour (app/behaviour.py): every matched function's first call through its recompiled and decompiled C.
   Long: its bar counts functions; Stop keeps what was checked; a check running when the panel is drawn again is
   followed, not started again (report.play.behaviour_job). */
let behaviourJob = null;

async function checkBehaviour(existing = null) {
  if (behaviourJob) return;
  const slug = S.slug, log = $("portBehaviourLog"), stop = $("portBehaviourStop");
  behaviourJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Checking each matched function against the original", [$("portBehaviour")],
                           "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const vis = Number($("portBehaviourVis").value) || 3600, input = $("portBehaviourInput").value || "";
    let result = existing ? { job: existing.id }
      : await api("/api/behaviour-check", { method: "POST", body: { slug, vis, input } });
    if (result.job) { behaviourJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    behaviourJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopBehaviour() {
  const stop = $("portBehaviourStop");
  if (!behaviourJob || behaviourJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: behaviourJob } }); }
  catch (error) { showJobError($("portBehaviourLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

// The frames Scan for rendering faults flagged, in the shared side drawer: the picture, why it was flagged and the graphics
// task it came after (tools/n64_frame_compare.py --frames draws that task on the console's side). Columns sort by heading.
async function openRenderFaults() {
  const slug = S.slug;
  let saved;
  try { saved = await api("/api/render-scan?slug=" + encodeURIComponent(slug)); }
  catch (error) { toast(error.message); return; }
  if (S.slug !== slug) return;
  const found = saved.findings || [];
  let key = "frame", dir = 1;
  const body = dialog(`${found.length.toLocaleString()} findings in the scan`,
    `<p class="small muted">Frames the port showed that can't be right; a screen that stays broken is one row, from its first frame to
     its last. To see what the console draws there, run the reversing emulator to the first frame's retrace with the same
     controller script: <code>python tools/n64_frame_compare.py ROM --port GAME --vis RETRACE --input @SCRIPT --out DIR</code>
     (the console's picture is the reference; the task is the graphics task that frame came after).${saved.stopped ? ` The game stopped early: ${saved.stopped}.` : ""}</p>
     <table class="compiler-table port-failure-table"><thead><tr></tr></thead><tbody></tbody></table>`, "port-failures");
  const cols = [["frame", "Frames"], ["retrace", "Retrace"], ["task", "Graphics task"], ["why", "What's wrong"], ["picture", "Picture"]];
  const value = (f, k) => k === "why" ? f.details.join("; ") : k === "picture" ? (f.picture ? 1 : "") : f[k] ?? "";
  const draw = () => {
    const rows = [...found].sort((x, y) => {
      const a = value(x, key), b = value(y, key);
      if (a === "") return b === "" ? 0 : 1;
      if (b === "") return -1;
      return (typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true})) * dir;
    });
    body.querySelector("tr").replaceChildren(...cols.map(([k, label]) => {
      const th = document.createElement("th"); th.scope = "col";
      th.setAttribute("aria-sort", k === key ? (dir > 0 ? "ascending" : "descending") : "none");
      const sort = document.createElement("button"); sort.type = "button"; sort.className = "ghost small-btn";
      sort.textContent = label + (k === key ? (dir > 0 ? " ▲" : " ▼") : "");
      sort.onclick = () => { dir = k === key ? -dir : 1; key = k; draw(); };
      th.append(sort); return th;
    }));
    body.querySelector("tbody").replaceChildren(...rows.map((f) => {
      const tr = document.createElement("tr");
      const cells = [f.count > 1 ? `${f.frame}–${f.last} (${f.count})` : f.frame, f.retrace ?? "", f.task ?? "", f.details.join("; ")].map((text) => {
        const td = document.createElement("td"); td.className = "small"; td.textContent = text; return td;
      });
      const pic = document.createElement("td");
      if (f.picture) {
        const img = document.createElement("img"); img.src = f.picture; img.alt = `Frame ${f.frame}`; img.width = 160;
        pic.append(img);
      } else pic.textContent = "not kept";
      tr.append(...cells, pic); return tr;
    }));
  };
  draw();
}

/* Scan for rendering faults (port/render_scan.py): the game run headless with a scripted controller, its frames looked
   through. The bar counts the game's own time; Stop ends the run; a scan running when the panel is drawn again is
   followed, not started again (report.play.render_scan_job). */
let scanJob = null;

async function scanRenderFaults(existing = null) {
  if (scanJob) return;
  const slug = S.slug, log = $("portScanLog"), stop = $("portScanStop");
  scanJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop scanning";
  const finish = beginWork(log, "Scanning the game's frames for rendering faults", [$("portScan")], "Scanned.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, seconds: Number($("portScanSeconds").value) || 60, every: Number($("portScanEvery").value) || 6,
                   input: $("portScanInput").value || "" };
    const result = existing ? { job: existing.id } : await api("/api/render-scan", { method: "POST", body });
    if (result.job) { scanJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    scanJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopScan() {
  const stop = $("portScanStop");
  if (!scanJob || scanJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: scanJob } }); }
  catch (error) { showJobError($("portScanLog"), error.message); stop.disabled = false; stop.textContent = "Stop scanning"; }
}

/* Check pictures (app/picture_check.py): the port's pictures against the console's at chosen frames. Long: the console's
   run, then the port's; Stop keeps nothing of the run; a check running when the panel is drawn again is followed, not
   started again (report.play.pictures_job). */
let picturesJob = null;

/* The settings are kept per project (/api/picture-check/options): read when the panel is drawn, saved when one changes.
   A reply for a project the user has left is dropped. */
let picturesOptionsSlug = null;  // the project whose saved settings the fields show: read once, then the fields are the truth
const picturesFields = { tasks: "portPicturesTasks", input: "portPicturesInput", tolerance: "portPicturesTolerance", lockstep: "portPicturesLockstep", dev_boot: "portPicturesDevBoot" };

function picturesBody() {
  return { tasks: Number($("portPicturesTasks").value) || 6000, input: $("portPicturesInput").value || "",
           tolerance: Number($("portPicturesTolerance").value), lockstep: !!$("portPicturesLockstep")?.checked,
           dev_boot: !!$("portPicturesDevBoot")?.checked };
}

async function loadPictureOptions(slug) {
  try {
    const { options } = await api("/api/picture-check/options?slug=" + encodeURIComponent(slug));
    if (S.slug !== slug || !options) return;
    for (const [key, id] of Object.entries(picturesFields)) {
      const field = $(id);
      if (!field || options[key] === undefined) continue;
      if (field.type === "checkbox") field.checked = !!options[key]; else field.value = options[key];
    }
  } catch (error) { /* the defaults stay; a run still works */ }
}

async function savePictureOptions() {
  const slug = S.slug;
  try { await api("/api/picture-check/options", { method: "POST", body: { slug, ...picturesBody() } }); }
  catch (error) { toast(error.message); }
}

function wirePictureOptions() {
  for (const id of Object.values(picturesFields)) {
    const field = $(id);
    if (field && !field.dataset.saves) { field.dataset.saves = "1"; field.addEventListener("change", savePictureOptions); }
  }
}

async function checkPictures(existing = null) {
  if (picturesJob) return;
  const slug = S.slug, log = $("portPicturesLog"), stop = $("portPicturesStop");
  picturesJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's pictures with the console's", [$("portPictures")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, ...picturesBody() };
    const result = existing ? { job: existing.id } : await api("/api/picture-check", { method: "POST", body });
    if (result.job) { picturesJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    picturesJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopPictures() {
  const stop = $("portPicturesStop");
  if (!picturesJob || picturesJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: picturesJob } }); }
  catch (error) { showJobError($("portPicturesLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* The pictures that differ in the side drawer: each row opens its console | port | difference image. */
function openPortPictures(pictures) {
  const rows = pictures.differing.map((p) => `<tr><td>${p.task}</td><td>${p.differ_pct.toFixed(2)}%</td>`
    + `<td>${p.near_pct == null ? "—" : p.near_pct.toFixed(2) + "%"}</td>`
    + `<td><button class="ghost small-btn" type="button" data-picture="${esc(p.file)}">Show</button></td></tr>`).join("");
  const drawer = dialog("Pictures that differ",
    `<p class="small muted">Each image is the console's picture, the port's and their difference (brightened four times).</p>`
    + `<table class="data-table"><thead><tr><th scope="col">Frame</th><th scope="col">Pixels that differ</th>`
    + `<th scope="col">No match within ${pictures.settings.tolerance} px</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
    + `<div id="portPictureView"></div>`);
  const root = drawer;
  root.querySelectorAll("[data-picture]").forEach((button) => { button.onclick = async () => {
    button.disabled = true;
    try {
      const got = await api(`/api/picture-check/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(button.dataset.picture)}`);
      const view = root.querySelector("#portPictureView");
      view.innerHTML = `<img alt="the console's picture, the port's and their difference" style="max-width:100%;image-rendering:pixelated" src="${got.url}">`;
    } catch (error) { toast(error.message); } finally { button.disabled = false; }
  }; });
}

/* Renderer self-test (consoles/n64/render_selftest.py): one homemade picture through the port's renderer, a verdict per cell.
   A short job (a C compile and a draw): the card follows it, offers no Stop, and takes the last result from the server. */
const selftest = {slug: null, job: null, sort: "place", dir: 1, result: null};
const SELFTEST_COLUMNS = [["name", "Cell"], ["place", "Place"], ["expected", "Expected"], ["ok", "Result"]];

function selftestValue(cell, key) {
  if (key === "place") return cell.col < 0 ? 1e6 : cell.row * 100 + cell.col;
  if (key === "ok") return cell.ok ? 1 : 0;
  return cell[key];
}

function drawSelftest() {
  const result = selftest.result;
  $("selftestResult").hidden = !result;
  if (!result) return;
  const bad = result.cells.filter((cell) => !cell.ok).length;
  $("selftestSummary").textContent = bad ? `${bad} of ${result.cells.length} cells are wrong: the renderer no longer draws them as it should.`
    : `All ${result.cells.length} cells are right.`;
  $("selftestContext").textContent = bad ? `${bad} wrong` : "all cells right";
  $("selftestPicture").src = result.picture;
  const key = selftest.sort, dir = selftest.dir;
  const rows = [...result.cells].sort((x, y) => {
    const a = selftestValue(x, key), b = selftestValue(y, key);
    return (typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true})) * dir;
  });
  $("selftestHead").replaceChildren(...SELFTEST_COLUMNS.map(([k, label]) => {
    const th = document.createElement("th"); th.scope = "col";
    th.setAttribute("aria-sort", k === key ? (dir > 0 ? "ascending" : "descending") : "none");
    const button = document.createElement("button"); button.type = "button"; button.className = "table-sort";
    button.textContent = label + (k === key ? (dir > 0 ? " ↑" : " ↓") : " ↕");
    button.onclick = () => { selftest.dir = k === selftest.sort ? -selftest.dir : 1; selftest.sort = k; drawSelftest(); };
    th.append(button); return th;
  }));
  $("selftestRows").replaceChildren(...rows.map((cell) => {
    const tr = document.createElement("tr");
    tr.dataset.cell = cell.name;
    const place = cell.col < 0 ? "the rest of the grid" : `column ${cell.col}, row ${cell.row}`;
    for (const text of [cell.name, place, cell.expected, cell.ok ? "Right" : `Wrong: ${cell.detail}`]) {
      const td = document.createElement("td"); td.textContent = text; tr.append(td);
    }
    return tr;
  }));
}

async function loadSelftest() {
  if (!$("selftestPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let reply;
  try { reply = await api("/api/render-selftest?slug=" + encodeURIComponent(slug)); } catch (error) { reply = null; }
  if (S.slug !== slug) return;  // a reply for a project the user has left
  $("selftestPanel").hidden = !reply || !reply.available;
  if (!reply || !reply.available) return;
  if (selftest.slug !== slug) { selftest.slug = slug; selftest.result = null; }
  if (reply.last && !selftest.result) selftest.result = reply.last;
  drawSelftest();
  if (reply.job && !selftest.job) runSelftest(reply.job);
}

async function runSelftest(existing = null) {
  if (selftest.job) return;
  const slug = S.slug, log = $("selftestLog"), button = $("selftestRun");
  selftest.job = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Drawing the renderer's test picture", [button], "Drawn.");
  try {
    const started = existing ? {job: existing.id} : await api("/api/render-selftest", {method: "POST", body: {slug}});
    selftest.job = started.job;
    const result = await followJob(started.job, log, null, () => S.slug === slug);
    if (result && S.slug === slug) { selftest.slug = slug; selftest.result = result; drawSelftest(); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    selftest.job = null; finish();
  }
}

/* Check byte order (port/byte_order_build.py): the port built again with every multi-byte access recorded, played with a
   scripted controller. Long (a second build, then a slow run); Stop ends the run; a check running when the panel is
   drawn again is followed, not started again (report.play.byte_order_job). */
let byteOrderJob = null;

async function checkByteOrder(existing = null) {
  if (byteOrderJob) return;
  const slug = S.slug, log = $("portByteOrderLog"), stop = $("portByteOrderStop");
  byteOrderJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Checking the byte order of the game's reads", [$("portByteOrder")], "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, seconds: Number($("portByteOrderSeconds").value) || 60, input: $("portByteOrderInput").value || "" };
    const result = existing ? { job: existing.id } : await api("/api/byte-order-check", { method: "POST", body });
    if (result.job) { byteOrderJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    byteOrderJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopByteOrder() {
  const stop = $("portByteOrderStop");
  if (!byteOrderJob || byteOrderJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: byteOrderJob } }); }
  catch (error) { showJobError($("portByteOrderLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* Check state (app/state_check.py): the first frame, object and field where the port's structs differ from the console's. */
let stateJob = null;

async function checkState(existing = null) {
  if (stateJob) return;
  const slug = S.slug, log = $("portStateLog"), stop = $("portStateStop");
  stateJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's game state with the console's", [$("portState")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, tasks: Number($("portStateTasks").value) || 6000, input: $("portStateInput").value || "",
                   regions: $("portStateRegions").value || "", pointers: $("portStatePointers").checked,
                   dev_boot: !!$("portStateDevBoot")?.checked };
    const result = existing ? { job: existing.id } : await api("/api/state-check", { method: "POST", body });
    if (result.job) { stateJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    stateJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopState() {
  const stop = $("portStateStop");
  if (!stateJob || stateJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: stateJob } }); }
  catch (error) { showJobError($("portStateLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* The fields that differ in the side drawer, sortable: the first difference leads. */
function openPortState(state) {
  const cols = [["frame", "Frame"], ["key", "Struct and field"], ["address", "Address"], ["console", "Console"], ["port", "Port"]];
  const value = (d, k) => k === "address" ? d.address : d[k];
  let sort = ["frame", 1];
  const drawer = dialog("Game state that differs",
    `<p class="small muted">${esc(state.sentence || "")} Pointer fields are skipped unless the check was asked to compare them. `
    + `${state.list.length < state.differences ? `The first ${state.list.length} of ${state.differences.toLocaleString()} are listed. ` : ""}</p>`
    + `<table class="data-table"><thead><tr>${cols.map(([k, t]) => `<th scope="col" aria-sort="none"><button class="ghost small-btn" type="button" data-sort="${k}">${t}</button></th>`).join("")}</tr></thead><tbody></tbody></table>`
    + `<h3>Where each struct first goes wrong</h3><ul>${Object.entries(state.by_region).map(([name, r]) =>
      `<li>${esc(name)}${r.description ? ` <span class="small muted">— ${esc(r.description)}</span>` : ""}: frame ${r.first_frame}, ${r.differences.toLocaleString()} differences</li>`).join("")}</ul>`);
  const draw = () => {
    const rows = [...state.list].sort((a, b) => {
      const x = value(a, sort[0]), y = value(b, sort[0]);
      if (x == null) return 1; if (y == null) return -1;
      return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, {numeric: true})) * sort[1];
    });
    drawer.querySelector("tbody").innerHTML = rows.map((d) => `<tr><td>${d.frame}</td><td>${esc(d.key)}${d.description ? `<div class="small muted">${esc(d.description)}</div>` : ""}</td>`
      + `<td>0x${d.address.toString(16).toUpperCase().padStart(8, "0")}</td><td>${esc(d.console)}</td><td>${esc(d.port)}</td></tr>`).join("");
    drawer.querySelectorAll("th").forEach((th) => th.setAttribute("aria-sort", th.querySelector("[data-sort]").dataset.sort === sort[0] ? (sort[1] > 0 ? "ascending" : "descending") : "none"));
  };
  drawer.querySelectorAll("[data-sort]").forEach((b) => { b.onclick = () => { sort = [b.dataset.sort, sort[0] === b.dataset.sort ? -sort[1] : 1]; draw(); }; });
  draw();
}

/* Check sound (app/sound_check.py): the first moment where the port's sound differs from the console's, and a clip of each to hear. */
let soundJob = null;

async function checkSound(existing = null) {
  if (soundJob) return;
  const slug = S.slug, log = $("portSoundLog"), stop = $("portSoundStop");
  soundJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's sound with the console's", [$("portSound")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, tasks: Number($("portSoundTasks").value) || 6000, input: $("portSoundInput").value || "",
                   align: $("portSoundAlign").checked, dev_boot: !!$("portSoundDevBoot")?.checked };
    const result = existing ? { job: existing.id } : await api("/api/sound-check", { method: "POST", body });
    if (result.job) { soundJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    soundJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopSound() {
  const stop = $("portSoundStop");
  if (!soundJob || soundJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: soundJob } }); }
  catch (error) { showJobError($("portSoundLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

const SOUND_KINDS = { missing: "Port silent", extra: "Port plays, console silent", loudness: "Loudness", spectrum: "Spectrum",
  clipping: "Clipping", late: "Starts late", early: "Starts early", rate: "Sample rate" };

/* The moments the sound differs in the side drawer, sortable: the first leads. Listen loads the console's clip and the port's. */
function openPortSound(sound) {
  const cols = [["at", "At (s)"], ["kind", "Kind"], ["console_db", "Console (dBFS)"], ["port_db", "Port (dBFS)"], ["detail", "What differs"]];
  let sort = ["at", 1];
  const slug = S.slug;
  const kinds = Object.entries(sound.by_kind).map(([k, v]) => `<li>${esc(SOUND_KINDS[k] || k)}: ${v.count.toLocaleString()}, first at ${v.first_at.toFixed(2)} s</li>`).join("");
  const drawer = dialog("Sound that differs",
    `<p class="small muted">${esc(sound.sentence || "")} ${sound.list.length < sound.differences ? `The first ${sound.list.length} of ${sound.differences.toLocaleString()} are listed. ` : ""}`
    + `Listen plays the console's clip and the port's of the same moment, a second either side.</p>`
    + `<table class="data-table"><thead><tr>${cols.map(([k, t]) => `<th scope="col" aria-sort="none"><button class="ghost small-btn" type="button" data-sort="${k}">${t}</button></th>`).join("")}<th scope="col">Listen</th></tr></thead><tbody></tbody></table>`
    + `<h3>By kind</h3><ul>${kinds}</ul>`);
  const draw = () => {
    const rows = [...sound.list].sort((a, b) => {
      const x = a[sort[0]], y = b[sort[0]];
      if (x == null) return 1; if (y == null) return -1;
      return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, {numeric: true})) * sort[1];
    });
    drawer.querySelector("tbody").innerHTML = rows.map((d, i) => `<tr><td>${d.at.toFixed(2)}</td><td>${esc(SOUND_KINDS[d.kind] || d.kind)}</td>`
      + `<td>${d.console_db ?? ""}</td><td>${d.port_db ?? ""}</td><td>${esc(d.detail)}</td>`
      + `<td>${d.clip ? `<button class="ghost small-btn" type="button" data-listen="${d.clip}">Listen</button><span class="sound-clips"></span>` : ""}</td></tr>`).join("");
    drawer.querySelectorAll("th").forEach((th) => { const b = th.querySelector("[data-sort]"); if (b) th.setAttribute("aria-sort", b.dataset.sort === sort[0] ? (sort[1] > 0 ? "ascending" : "descending") : "none"); });
    drawer.querySelectorAll("[data-listen]").forEach((b) => { b.onclick = () => listenSound(slug, b); });
  };
  drawer.querySelectorAll("[data-sort]").forEach((b) => { b.onclick = () => { sort = [b.dataset.sort, sort[0] === b.dataset.sort ? -sort[1] : 1]; draw(); }; });
  draw();
}

async function listenSound(slug, button) {
  button.disabled = true; button.textContent = "Loading…";
  const holder = button.nextElementSibling;
  try {
    const urls = await Promise.all(["console", "port"].map((side) =>
      api(`/api/sound-check/clip?slug=${encodeURIComponent(slug)}&clip=${encodeURIComponent(button.dataset.listen)}&side=${side}`)));
    holder.replaceChildren(...urls.flatMap((u, i) => {
      const label = document.createElement("span"); label.textContent = i ? "Port " : "Console ";
      const audio = document.createElement("audio"); audio.controls = true; audio.src = u.url;
      return [label, audio];
    }));
    button.remove();
  } catch (error) { button.disabled = false; button.textContent = "Listen"; toast(error.message); }
}

/* Check shiftability (app/shiftability_check.py): rebuild with padded sections and compare emulator frames. */
let shiftabilityJob = null;

async function checkShiftability(existing = null) {
  if (shiftabilityJob) return;
  const slug = S.slug, log = $("portShiftabilityLog"), stop = $("portShiftabilityStop");
  shiftabilityJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Testing shifted ROM builds in the emulator", [$("portShiftability")], "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    let sections = ($("portShiftabilitySections").value || "text,data,rodata,bss,rom").trim();
    if ($("portShiftabilityPortData")?.checked && !sections.split(",").map((s) => s.trim().toLowerCase()).includes("port_data")) {
      sections = sections ? `${sections},port_data` : "port_data";
    }
    const body = {
      slug,
      delta: Number($("portShiftabilityDelta").value) || 4096,
      sections,
      tasks: Number($("portShiftabilityTasks").value) || 2000,
      input: $("portShiftabilityInput").value || "",
      tolerance: Number($("portShiftabilityTolerance").value),
      bisect: !!$("portShiftabilityBisect")?.checked,
    };
    const result = existing ? { job: existing.id } : await api("/api/shiftability-check", { method: "POST", body });
    if (result.job) { shiftabilityJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    shiftabilityJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopShiftability() {
  const stop = $("portShiftabilityStop");
  if (!shiftabilityJob || shiftabilityJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: shiftabilityJob } }); }
  catch (error) { showJobError($("portShiftabilityLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

function openPortShiftability(shift) {
  const fnLink = (name) => `<button class="ghost small-btn mono" type="button" data-shift-fn="${esc(name)}">${esc(name)}</button>`;
  const rows = (shift.probes || []).map((p) => {
    const firstDiff = (p.differing || []).find((d) => d.file);
    const diffBtn = firstDiff
      ? `<button class="ghost small-btn" type="button" data-shift-picture="${esc(firstDiff.file)}">Show diff</button>`
      : "";
    let pinnedCell = "0";
    if (p.pinned_count) {
      const items = (p.pinned || []).map((s) => {
        const label = s.is_function ? fnLink(s.name) : `<span class="mono">${esc(s.name)}</span>`;
        return `<li>${label} <span class="muted mono">${esc(s.address)}</span> <span class="muted">(${esc(s.kind)})</span></li>`;
      }).join("");
      pinnedCell = `<details><summary>${p.pinned_count} pinned</summary><ul class="small">${items}</ul></details>`;
    }
    const notes = [esc(p.detail || "")];
    const faults = (p.emulator?.faults || []).filter((f) => f.name);
    if (faults.length) {
      notes.push(`Fault: ${faults.slice(0, 3).map((f) => `${fnLink(f.name)} <span class="muted mono">${esc(f.offset || "")}</span>`).join(", ")}`);
    }
    if (p.bisect) {
      const who = p.bisect.symbol ? `${fnLink(p.bisect.symbol)} <span class="muted mono">(${esc(p.bisect.vram_hex)})</span>` : `<span class="mono">${esc(p.bisect.vram_hex)}</span>`;
      notes.push(`Bisect boundary: ${who} (${p.bisect.steps} steps)`);
    }
    const sectionLabel = p.section === "port_data" ? "port data" : `.${p.section}`;
    return `<tr><td class="mono">${esc(sectionLabel)}</td><td class="mono">+0x${(p.delta || 0).toString(16).toUpperCase()}</td>`
      + `<td>${esc((p.status || "").replace("_", " "))}</td><td>${pinnedCell}</td>`
      + `<td class="small">${notes.join("<br>")}</td><td>${diffBtn}</td></tr>`;
  }).join("");
  const drawer = dialog("Shiftability check",
    `<p class="small muted">Each probe inserts padding into one section (or between ROM segments for .rom), relinks the ROM, updates its boot checksum, and compares emulator frames against the original ROM.</p>`
    + `<table class="data-table"><thead><tr><th scope="col">Section</th><th scope="col">Shift</th>`
    + `<th scope="col">Result</th><th scope="col">Pinned</th><th scope="col">Details</th><th></th></tr></thead>`
    + `<tbody>${rows}</tbody></table><div id="portShiftPictureView"></div>`);
  drawer.querySelectorAll("[data-shift-fn]").forEach((button) => { button.onclick = () => {
    closeDialog(); openFn(button.dataset.shiftFn);
  }; });
  drawer.querySelectorAll("[data-shift-picture]").forEach((button) => { button.onclick = async () => {
    button.disabled = true;
    try {
      const got = await api(`/api/shiftability-check/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(button.dataset.shiftPicture)}`);
      const view = drawer.querySelector("#portShiftPictureView");
      view.innerHTML = `<img alt="original ROM, shifted ROM, and their difference" style="max-width:100%;image-rendering:pixelated" src="${got.url}">`;
    } catch (error) { toast(error.message); } finally { button.disabled = false; }
  }; });
}

/* Screenshot sheet (port/screenshot_sheet.py): capture a grid PNG of frames every N seconds. */
let screenshotSheetJob = null;
let screenshotSheetLoaded = { slug: null, at: null };

async function renderScreenshotSheet(report) {
  const panel = $("portSheetPanel");
  if (!panel) return;
  const available = !!report?.screenshot_sheet_available;
  panel.hidden = !available;
  if (!available) return;
  const sheet = report.screenshot_sheet;
  const ctx = $("portSheetContext"), preview = $("portSheetPreview"), dl = $("portSheetDownload");
  if (!sheet) {
    if (ctx) ctx.textContent = "Capture a contact sheet of frames from the port";
    if (preview) preview.hidden = true;
    if (dl) dl.hidden = true;
    screenshotSheetLoaded = { slug: S.slug, at: null };
    return;
  }
  const s = sheet.settings || {};
  if (ctx) ctx.textContent = `${sheet.tiles} frames (${sheet.cols}×${sheet.rows}, every ${s.interval}s)`;
  if ($("portSheetMeta")) {
    $("portSheetMeta").textContent = `${sheet.tiles} screenshots (${sheet.width}×${sheet.height}), every ${s.interval}s · ${new Date(sheet.at * 1000).toLocaleString()}`;
  }
  if (screenshotSheetLoaded.slug === S.slug && screenshotSheetLoaded.at === sheet.at) return;
  screenshotSheetLoaded = { slug: S.slug, at: sheet.at };
  const slug = S.slug;
  try {
    const got = await api(`/api/screenshot-sheet/image?slug=${encodeURIComponent(slug)}`);
    if (S.slug !== slug || !got?.url) return;
    if ($("portSheetImage")) $("portSheetImage").src = got.url;
    if (preview) preview.hidden = false;
    if (dl) { dl.href = got.url; dl.download = `${slug}_sheet.png`; dl.hidden = false; }
  } catch (_) { /* ignore if deleted between poll and load */ }
}

async function captureScreenshotSheet(existing = null) {
  if (screenshotSheetJob) return;
  const slug = S.slug, log = $("portSheetLog"), stop = $("portSheetStop");
  if (!log || !stop) return;
  screenshotSheetJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop capturing";
  const finish = beginWork(log, "Capturing screenshot sheet from the port", [$("portSheetRun")], "Captured.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = {
      slug,
      count: Number($("portSheetCount")?.value) || 12,
      interval: Number($("portSheetInterval")?.value) || 2,
      cols: Number($("portSheetCols")?.value) || 4,
      input: $("portSheetInput")?.value || "",
    };
    const result = existing ? { job: existing.id } : await api("/api/screenshot-sheet", { method: "POST", body });
    if (result.job) { screenshotSheetJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    screenshotSheetJob = null; finish();
    stop.hidden = true;
  }
  screenshotSheetLoaded = { slug: null, at: null };
  if (S.slug === slug) loadPortReadiness();
}

async function stopScreenshotSheet() {
  const stop = $("portSheetStop");
  if (!screenshotSheetJob || screenshotSheetJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: screenshotSheetJob } }); }
  catch (error) { showJobError($("portSheetLog"), error.message); stop.disabled = false; stop.textContent = "Stop capturing"; }
}

let activePlaythroughId = "default";
let playthroughNameMode = null;  // "rename" | "create" | null

function renderPlaythrough(report) {
  const panel = $("portPlaythroughPanel");
  if (!panel) return;
  const available = !!report?.playthrough_available;
  panel.hidden = !available;
  if (!available) return;
  const raw = report.playthrough || { inputs: "", milestones: [], notes: [], issues: [], playthroughs: [], complete: false };
  const all = raw.playthroughs || [];
  if (all.length && !all.some((p) => p.id === activePlaythroughId)) activePlaythroughId = all[0].id;
  const pt = all.find((p) => p.id === activePlaythroughId) || raw;
  const bar = $("portPlaythroughBar"), sel = $("portPlaythroughSelect");
  if (bar && sel) {
    bar.hidden = !all.length;
    sel.innerHTML = all.map((p) =>
      `<option value="${esc(p.id)}" ${p.id === pt.id ? "selected" : ""}>${esc(p.name)}${p.dev_boot ? " [dev boot]" : ""} (${plural((p.milestones || []).length, "milestone")})</option>`).join("");
  }
  const milestones = pt.milestones || [];
  const notes = pt.notes || [];
  const issues = pt.issues || [];
  const ctx = $("portPlaythroughContext"), list = $("portPlaythroughMilestones");
  const notesWrap = $("portPlaythroughNotesWrap"), notesList = $("portPlaythroughNotes");
  const issuesWrap = $("portPlaythroughIssuesWrap"), issuesList = $("portPlaythroughIssues");
  const wrap = $("portPlaythroughScriptWrap"), box = $("portPlaythroughScript");
  const apply = $("portPlaythroughApply"), reset = $("portPlaythroughReset");
  if (ctx) {
    const parts = [];
    if (all.length > 1) parts.push(`${all.length} playthroughs`);
    if (pt.dev_boot) parts.push("dev boot");
    if (milestones.length) parts.push(`${plural(milestones.length, "verified milestone")}${pt.complete ? " · complete" : pt.dead_end ? " · dead end" : ""}`);
    else if (pt.dead_end) parts.push("dead end");
    if (issues.length) parts.push(plural(issues.length, "visual issue"));
    if (!parts.length && notes.length) parts.push(plural(notes.length, "saved finding"));
    ctx.textContent = parts.length ? parts.join(" · ") : "No verified controller script yet";
  }
  const imgTag = (file) => {
    if (!file || !S.slug) return "";
    const url = `/api/playthrough/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(file)}`;
    return `<a href="${url}" target="_blank" rel="noopener" title="Open full screenshot"><img src="${url}" alt="" style="height:44px;border-radius:4px;vertical-align:middle;margin-right:8px;border:1px solid var(--line)"></a>`;
  };
  if (list) {
    list.hidden = !milestones.length;
    list.innerHTML = milestones.map((m) =>
      `<li style="margin:6px 0">${imgTag(m.screenshot)}<span class="mono dim">VI ${esc(String(m.vi))}</span> · <b>${esc(m.name)}</b>${m.final ? ` <span class="st polished">final</span>` : ""}${m.note ? ` — ${esc(m.note)}` : ""}</li>`).join("");
  }
  if (notesWrap && notesList) {
    notesWrap.hidden = !notes.length;
    notesList.innerHTML = notes.map((n) => `<li>${esc(n)}</li>`).join("");
  }
  if (issuesWrap && issuesList) {
    issuesWrap.hidden = !issues.length;
    issuesList.innerHTML = issues.map((iss) =>
      `<li style="margin:6px 0">${imgTag(iss.snapshot)}<span class="mono dim">VI ${esc(String(iss.vi || 0))}</span> · <span class="st">${esc(iss.severity || "medium")}</span> <b>${esc(iss.title || "")}</b> — ${esc(iss.description || "")}</li>`).join("");
  }
  const hasScript = !!(pt.inputs && pt.inputs.trim());
  if (wrap) wrap.hidden = !hasScript;
  if (box) box.value = pt.inputs || "";
  if (apply) apply.hidden = !hasScript;
  if (reset) reset.hidden = !hasScript && !milestones.length && !notes.length && !issues.length && !all.length;
  const activeRec = report?.play?.recording || null;
  const activeRep = report?.play?.replaying || null;
  const recBtn = $("portPlaythroughRecordBtn"), recStop = $("portPlaythroughRecordStop");
  const repBtn = $("portPlaythroughReplayBtn"), repStop = $("portPlaythroughReplayStop");
  const recActive = $("portPlaythroughRecordActive"), recForm = $("portPlaythroughRecordForm");
  if (recBtn) recBtn.hidden = !!activeRec || !!activeRep;
  if (recStop) recStop.hidden = !activeRec;
  if (repBtn) repBtn.hidden = !hasScript || !!activeRec || !!activeRep;
  if (repStop) repStop.hidden = !activeRep;
  if (recForm && (activeRec || activeRep)) recForm.hidden = true;
  if (recActive) {
    recActive.hidden = !activeRec && !activeRep;
    if (activeRec) {
      recActive.textContent = `● Recording into "${activeRec.name}" — play in the game window, then close it or click Stop & save recording.`;
    } else if (activeRep) {
      recActive.textContent = `▶ Replaying "${activeRep.name}" at 1× speed (read-only) — close the game window or click Stop replay when done.`;
    }
  }
}

function playthroughEndVi(pt) {
  let maxVi = 0;
  for (const part of String(pt?.inputs || "").split(",")) {
    const idx = part.indexOf(":");
    if (idx > 0) {
      const v = parseInt(part.slice(0, idx).trim(), 10);
      if (!Number.isNaN(v) && v > maxVi) maxVi = v;
    }
  }
  for (const m of pt?.milestones || []) {
    const v = parseInt(String(m?.vi ?? ""), 10);
    if (!Number.isNaN(v) && v > maxVi) maxVi = v;
  }
  return maxVi;
}

function updatePlaythroughRecordForm(preserveStart = false) {
  const modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName"), hint = $("portPlaythroughRecordHint");
  const presetSel = $("portPlaythroughRecordPreset"), startIn = $("portPlaythroughRecordStartVi");
  const devBootWrap = $("portPlaythroughRecordDevBootWrap"), devBootCb = $("portPlaythroughRecordDevBoot"), devBootLbl = $("portPlaythroughRecordDevBootLabel");
  if (!modeSel || !nameIn || !hint) return;
  const isCreate = modeSel.value === "create";
  const hasDevBoot = !!lastPortReport?.playthrough?.has_dev_boot;
  const devBootState = lastPortReport?.playthrough?.dev_boot_state || "";
  nameIn.hidden = !isCreate;
  if (devBootWrap) {
    devBootWrap.hidden = !(isCreate && hasDevBoot);
    if (devBootLbl) devBootLbl.textContent = devBootState ? `Start from dev boot (${devBootState})` : "Start from dev boot";
    if (!preserveStart && devBootCb) devBootCb.checked = false;
  }
  if (isCreate) {
    if (presetSel) presetSel.hidden = true;
    if (startIn && !preserveStart) startIn.value = "0";
    const sv = parseInt(startIn?.value || "0", 10) || 0;
    const usingBoot = hasDevBoot && !!devBootCb?.checked;
    hint.textContent = sv > 0
      ? `Fast-forwards to VI ${sv}${usingBoot ? " (from dev boot)" : ""}, then records your keyboard or gamepad inputs into a new playthrough.`
      : usingBoot
        ? "Starts from the project's dev boot and records your keyboard or gamepad inputs into a new playthrough."
        : "Starts from a fresh boot and records your keyboard or gamepad inputs into a new playthrough.";
    if (!preserveStart) nameIn.focus();
  } else {
    const all = lastPortReport?.playthrough?.playthroughs || [];
    const cur = all.find((p) => p.id === modeSel.value);
    const endVi = playthroughEndVi(cur);
    if (presetSel && !preserveStart) {
      const opts = [`<option value="0">Start (VI 0)</option>`];
      for (const m of cur?.milestones || []) {
        opts.push(`<option value="${esc(String(m.vi))}">Milestone: ${esc(m.name)} (VI ${esc(String(m.vi))})</option>`);
      }
      if (endVi > 0) opts.push(`<option value="${endVi}" selected>End of script (VI ${endVi})</option>`);
      presetSel.innerHTML = opts.join("");
      presetSel.hidden = opts.length <= 1;
      if (startIn) startIn.value = String(endVi);
    }
    const sv = parseInt(startIn?.value || "0", 10) || 0;
    const bootNote = cur?.dev_boot ? " (starts from dev boot)" : "";
    hint.textContent = sv > 0
      ? `Fast-forwards and replays saved inputs up to VI ${sv}${bootNote}, then hands control to you (press any button earlier to take over).`
      : `Starts from VI 0${bootNote} and records your keyboard or gamepad inputs into this playthrough.`;
  }
}

function openPlaythroughRecordForm() {
  const form = $("portPlaythroughRecordForm"), modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName");
  if (!form || !modeSel || !nameIn) return;
  const all = lastPortReport?.playthrough?.playthroughs || [];
  const opts = all.map((p) => `<option value="${esc(p.id)}" ${p.id === activePlaythroughId ? "selected" : ""}>Add to: ${esc(p.name)}</option>`);
  opts.push(`<option value="create"${all.length ? "" : " selected"}>+ Create new playthrough…</option>`);
  modeSel.innerHTML = opts.join("");
  nameIn.value = all.length ? "" : "Main playthrough";
  form.hidden = false;
  updatePlaythroughRecordForm(false);
}

async function submitPlaythroughRecordForm(e) {
  e.preventDefault();
  const slug = S.slug, modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName"), form = $("portPlaythroughRecordForm");
  const startIn = $("portPlaythroughRecordStartVi");
  if (!slug || !modeSel) return;
  const isCreate = modeSel.value === "create";
  const name = (nameIn?.value || "").trim();
  if (isCreate && name.length < 2) {
    toast("Give the new playthrough a name (at least 2 characters).", "err");
    nameIn?.focus();
    return;
  }
  const startVi = Math.max(0, parseInt(startIn?.value || "0", 10) || 0);
  const devBoot = isCreate && !!lastPortReport?.playthrough?.has_dev_boot && !!$("portPlaythroughRecordDevBoot")?.checked;
  const recPayload = isCreate
    ? { mode: "create", name, start_vi: startVi, ...(devBoot ? { dev_boot: true } : {}) }
    : { mode: "extend", id: modeSel.value, start_vi: startVi };
  if (form) form.hidden = true;
  await playGame(null, false, recPayload);
}

async function replayPlaythrough() {
  if (!S.slug) return;
  await playGame(null, false, null, { id: activePlaythroughId || "default" });
}

function startPlaythroughAgent() {
  LZ.task = "playthrough";
  LZ.playthroughSlug = null;
  LZ.playthroughId = activePlaythroughId || "default";
  showLaunch();
}

function openPlaythroughNameForm(mode) {
  playthroughNameMode = mode;
  const form = $("portPlaythroughNameForm"), input = $("portPlaythroughNameInput"), save = $("portPlaythroughNameSave");
  const devBootWrap = $("portPlaythroughNameDevBootWrap"), devBootCb = $("portPlaythroughNameDevBoot"), devBootLbl = $("portPlaythroughNameDevBootLabel");
  if (!form || !input) return;
  const all = lastPortReport?.playthrough?.playthroughs || [];
  const cur = all.find((p) => p.id === activePlaythroughId);
  input.value = mode === "rename" ? (cur?.name || "") : "";
  input.placeholder = mode === "rename" ? "New name for this playthrough" : "Name for new playthrough";
  if (save) save.textContent = mode === "rename" ? "Rename" : "Create";
  if (devBootWrap) {
    const hasDevBoot = !!lastPortReport?.playthrough?.has_dev_boot;
    const state = lastPortReport?.playthrough?.dev_boot_state || "";
    devBootWrap.hidden = !(mode === "create" && hasDevBoot);
    if (devBootLbl) devBootLbl.textContent = state ? `Start from dev boot (${state})` : "Start from dev boot";
    if (devBootCb) devBootCb.checked = false;
  }
  form.hidden = false;
  input.focus();
}

async function submitPlaythroughNameForm(e) {
  e.preventDefault();
  const slug = S.slug, input = $("portPlaythroughNameInput"), form = $("portPlaythroughNameForm");
  const name = (input?.value || "").trim();
  if (!slug || !name || !playthroughNameMode) return;
  try {
    const devBoot = playthroughNameMode === "create" && !!lastPortReport?.playthrough?.has_dev_boot && !!$("portPlaythroughNameDevBoot")?.checked;
    const body = playthroughNameMode === "rename"
      ? { slug, action: "rename", id: activePlaythroughId, name }
      : { slug, action: "create", name, ...(devBoot ? { dev_boot: true } : {}) };
    const res = await api("/api/playthrough", { method: "POST", body });
    if (res?.playthrough?.id) activePlaythroughId = res.playthrough.id;
    LZ.playthroughSlug = null;
    if (form) form.hidden = true;
    playthroughNameMode = null;
    toast(body.action === "rename" ? `Renamed playthrough to "${esc(name)}".` : `Created playthrough "${esc(name)}".`, "match");
    if (S.slug === slug) loadPortReadiness();
  } catch (error) {
    toast(esc(error.message), "err");
  }
}

function applyPlaythroughScript() {
  const script = ($("portPlaythroughScript")?.value || "").trim();
  if (!script) return;
  const targets = ["portSheetInput", "portScanInput", "portBehaviourInput", "portByteOrderInput", "traceInput"];
  let filled = 0;
  for (const id of targets) {
    const el = $(id);
    if (el) { el.value = script; filled++; }
  }
  toast(`Copied verified playthrough script into ${filled} porting check inputs.`, "match");
}

async function resetPlaythroughScript() {
  const slug = S.slug;
  if (!slug) return;
  try {
    await api(`/api/playthrough?slug=${encodeURIComponent(slug)}&id=${encodeURIComponent(activePlaythroughId || "default")}`, { method: "DELETE" });
    LZ.playthroughSlug = null;
    toast("Playthrough cleared.", "match");
    if (S.slug === slug) loadPortReadiness();
  } catch (error) {
    toast(esc(error.message), "err");
  }
}

async function fixRenamedCalls() {
  const slug = S.slug, log = $("portRenameLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Rewriting calls by old names", [$("portRenameCalls"), $("portReload")], "Done.");
  try {
    const { job } = await api("/api/rename-calls", { method: "POST", body: { slug } });
    await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}

async function fixDisagreeingCalls() {
  const slug = S.slug, log = $("portFixCallsLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Making functions agree with their callers", [$("portFixCalls"), $("portReload")], "Done.");
  let result = null;
  try {
    const { job } = await api("/api/fix-calls", { method: "POST", body: { slug } });
    result = await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (result?.summary && log._workStatus && log._workStatus.dataset.state === "done") {
    log._workStatus.textContent = result.summary;
  }
  if (S.slug === slug) loadPortReadiness();
}

/* Play: build the game for the PC and open it in the browser (port/wasm/play.py). The first build takes minutes,
   later ones only rebuild what changed; a game already running opens again at once. The bar counts the build's
   steps and each step's files; Stop cancels the build, then stops the game. A build still running when the panel
   is drawn again (another project, another window) is followed, not started again (report.play.job). */
let playJob = null;

function playStopLabel() {
  $("portStop").textContent = playJob ? "Stop the build" : "Stop the game";
}

async function playGame(existing = null, beside = false, recordPlaythrough = null, replayPlaythrough = null) {
  if (playJob || (!existing && !portBuildAvailable())) return;
  const slug = S.slug, log = $("portPlayLog");
  playJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Building the game for the PC", [$("portPlay"), $("portBeside")].filter(Boolean), "Playing.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  $("portStop").hidden = false; $("portStop").disabled = false; playStopLabel();
  let playing = false;
  try {
    const body = { slug, ...portBuildRequest(), ...(beside ? { compare: true } : {}),
      ...(recordPlaythrough ? { record_playthrough: recordPlaythrough } : {}),
      ...(replayPlaythrough ? { replay_playthrough: replayPlaythrough } : {}) };
    let result = existing ? { job: existing.id } : await api("/api/play", { method: "POST", body });
    if (result.job) { playJob = result.job; result = await followJob(result.job, log, null, () => S.slug === slug); }
    if (result?.native) {
      log.append("\nThe game opened in the RT64 window.");
      playing = true;
    } else if (result && result.url) {
      const link = document.createElement("a");
      link.href = result.url; link.target = "_blank"; link.rel = "noopener"; link.textContent = result.url;
      if (result.compare) log.append("\nThe port and the console run side by side in one page (the port on the left, the console on the right, one pad for both, the RAM that differs listed below). ");
      if (result.recording) {
        activePlaythroughId = result.recording.playthrough_id;
        LZ.playthroughSlug = null;
        log.append(`\nRecording inputs into "${result.recording.name}". Close the game window or click Stop & save recording when done.`);
      }
      if (result.replaying) {
        log.append(`\nReplaying "${result.replaying.name}" at 1× speed (read-only). Close the game window or click Stop replay when done.`);
      }
      if (result.window) log.append("\nThe game opened in its own window; closing it stops the game. Or play in the browser at ", link, ".");
      else { log.append("\nThe game runs at ", link, " (opened in your browser)."); window.open(result.url, "_blank", "noopener"); }
      playing = true;
    }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    playJob = null; finish();
    updatePortBuildActions();
    $("portStop").hidden = !playing; $("portStop").disabled = false; playStopLabel();
    if ((recordPlaythrough || replayPlaythrough) && S.slug === slug) loadPortReadiness();
  }
}

async function stopGame() {
  const slug = S.slug, stop = $("portStop"), recStop = $("portPlaythroughRecordStop"), repStop = $("portPlaythroughReplayStop");
  stop.disabled = true;
  if (recStop) recStop.disabled = true;
  if (repStop) repStop.disabled = true;
  if (playJob) {
    stop.textContent = "Stopping the build…";
    // the build ends at its next step or file, and playGame's finally gives the buttons back
    try { if (playJob !== "starting") await api("/api/job/cancel", { method: "POST", body: { id: playJob } }); }
    catch (error) { showJobError($("portPlayLog"), error.message); stop.disabled = false; playStopLabel(); }
    finally { if (recStop) recStop.disabled = false; if (repStop) repStop.disabled = false; }
    return;
  }
  stop.textContent = "Stopping the game…";
  try {
    const res = await api("/api/play", { method: "POST", body: { slug, stop: true } });
    stop.hidden = true;
    if (res?.recording) {
      LZ.playthroughSlug = null;
      if (res.recording.saved) {
        activePlaythroughId = res.recording.playthrough_id;
        toast(`Saved "${esc(res.recording.name)}" (${plural(res.recording.live_events, "input change")} up to VI ${res.recording.max_vi}).`, "match");
      } else {
        toast(esc(res.recording.reason || "No inputs were recorded."), "err");
      }
      if (S.slug === slug) loadPortReadiness();
    } else if (lastPortReport?.play?.replaying && S.slug === slug) {
      loadPortReadiness();
    }
  } catch (error) { showJobError($("portPlayLog"), error.message); }
  finally { stop.disabled = false; if (recStop) recStop.disabled = false; if (repStop) repStop.disabled = false; playStopLabel(); }
}

/* Export options belong to the project. The server owns the batch and continues it across navigation. */
const EXPORT_CHOICES = ["App", "Window", "Web", "WebSimd", "Ios", "Miyoo", "SteamDeck", "Retroid", "Android"];
const EXPORT_LABELS = { app: "Standalone app (browser)", window: "Standalone app (Mac window via SDL3)",
  web: "Website", ios: "iPhone / iPad", miyoo: "Miyoo Mini", steamdeck: "Steam Deck", retroid: "Retroid Pocket", android: "Android" };
let exportState = null;

function exportChoices() {
  return EXPORT_CHOICES.map((suffix) => $(`portExport${suffix}`));
}

function currentExport(state) {
  return state === exportState && S.slug === state.slug;
}

function renderExportControls(state) {
  const unavailable = !portBuildAvailable() || (portBuild.slug === S.slug && !portBuild.exportable);
  const busy = !!state.job || !state.ready || unavailable;
  $("portExportBuildHint").hidden = !unavailable;
  $("portExportWindowChoice").hidden = !state.mac;
  for (const input of exportChoices()) {
    input.checked = state.targets.includes(input.value);
    input.disabled = busy || (input.value === "window" && !state.mac)
      || (input.value === "simd" && !state.targets.includes("web"));
  }
  $("portExportStart").disabled = busy || state.saving || !exportChoices().some((input) => input.checked && !input.disabled);
}

async function loadPortExportOptions(slug) {
  const log = $("portExportLog"), panel = $("portExportPanel");
  if (exportState?.slug !== slug) {
    exportState?.finish?.();
    exportState = {slug, targets: [], ready: false, revision: 0, read: 0};
    panel.hidden = true;
    log.hidden = true;
    log.textContent = "";
    showJobError(log, "");
    if (log._workStatus) log._workStatus.textContent = "";
    $("portExportStatus").textContent = "";
    $("portExportStop").hidden = true;
    $("portExportNext").hidden = true;
    $("portExportNext").replaceChildren();
    renderExportControls(exportState);
  }
  const state = exportState, revision = state.revision, read = ++state.read;
  try {
    const options = await api("/api/port-export-options?slug=" + encodeURIComponent(slug));
    if (!currentExport(state) || state.revision !== revision || state.read !== read || state.saving) return;
    if (state.loadError) $("portExportStatus").textContent = "";
    state.loadError = false;
    state.targets = options.targets || [];
    state.ready = true;
    state.mac = options.mac;
    panel.hidden = !options.available;
    if (typeof loadTouchControls === "function") loadTouchControls(slug, options.available);  // touch.js
    if (typeof loadPortOptions === "function") loadPortOptions(slug, options.available);  // port-options.js
    renderExportControls(state);
    if (options.job && !state.job) exportGame(options.job);
  } catch (error) {
    if (!currentExport(state) || state.revision !== revision || state.read !== read) return;
    state.loadError = true;
    $("portExportStatus").textContent = `Could not load export options. Refresh to retry. ${error.message}`;
    panel.hidden = false;
  }
}

async function saveExportTargets() {
  const state = exportState;
  if (!state || !currentExport(state) || state.job || !state.ready) return;
  let saved = state.targets;
  const status = $("portExportStatus");
  state.targets = exportChoices().filter((input) => input.checked).map((input) => input.value)
    .filter((value, _, targets) => value !== "simd" || targets.includes("web"));
  state.revision++;
  if (state.saving) { renderExportControls(state); return; }
  state.saving = true;
  status.textContent = "Saving export selections…";
  renderExportControls(state);
  try {
    // Keep changes in click order even if the user ticks another target before the first save returns.
    while (saved !== state.targets) {
      const pending = state.targets;
      const {targets} = await api("/api/port-export-options", {
        method: "POST", body: {slug: state.slug, targets: pending},
      });
      saved = targets;
      if (state.targets === pending) state.targets = targets;
    }
    if (currentExport(state)) status.textContent = "Export selections saved.";
  } catch (error) {
    state.targets = saved;
    if (currentExport(state)) status.textContent = `Could not save export selections. Try again. ${error.message}`;
  } finally {
    state.saving = false;
    state.revision++;
    if (currentExport(state)) renderExportControls(state);
  }
}

function showExportResults(state, results) {
  const box = $("portExportNext"), log = $("portExportLog");
  for (const result of results) {
    const label = EXPORT_LABELS[result.kind];
    log.append(`\nExported ${label} to ${result.path}.`);
    const entry = document.createElement("section");
    const head = document.createElement("b"); head.textContent = label;
    const show = document.createElement("button");
    show.className = "ghost small-btn"; show.type = "button"; show.textContent = "Show folder";
    show.setAttribute("aria-label", `Show folder for ${label}`);
    show.onclick = () => showExport(state, result.kind, show);
    const actions = document.createElement("div"); actions.className = "row port-actions";
    actions.append(head, show);
    entry.append(actions);
    if (result.instructions?.length) {
      const list = document.createElement("ol");
      for (const step of result.instructions) {
        const li = document.createElement("li"); li.textContent = step; list.append(li);
      }
      entry.append(list);
    }
    box.append(entry);
  }
  box.hidden = !results.length;
}

async function exportGame(existing = null) {
  const state = exportState, start = $("portExportStart");
  if (!state || !currentExport(state) || state.job || (!existing && start.disabled)) return;
  const log = $("portExportLog"), stop = $("portExportStop"), next = $("portExportNext");
  const targets = exportChoices().filter((input) => input.checked && !input.disabled).map((input) => input.value);
  const active = () => currentExport(state);
  state.revision++;
  state.job = existing?.id || "starting";
  renderExportControls(state);
  log.hidden = false; log.textContent = ""; log._showJobProgress = true;
  showJobError(log, "");
  next.replaceChildren(); next.hidden = true;
  stop.hidden = false; stop.disabled = !existing; stop.textContent = "Stop the export";
  state.finish = beginWork(log, "Exporting selected targets", [], "Exported selected targets.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    if (!existing) {
      const result = await api("/api/play-export", {method: "POST", body: {slug: state.slug, targets, ...portBuildRequest()}});
      if (!active()) return;
      state.job = result.job;
      stop.disabled = false;
    }
    const result = await followJob(state.job, log, null, active);
    if (!active() || !result) return;
    showExportResults(state, result.exports || (result.path ? [result] : []));
    if (result.failures?.length) showJobError(log, result.failures.join("\n"));
  } catch (error) {
    if (active()) showJobError(log, error.message);
  } finally {
    state.job = null;
    state.revision++;
    if (state === exportState) {
      state.finish();
      state.finish = null;
      stop.hidden = true;
      renderExportControls(state);
    }
  }
}

async function stopExport() {
  const state = exportState, stop = $("portExportStop");
  if (!state?.job || stop.disabled || !currentExport(state)) return;
  stop.disabled = true;
  stop.textContent = "Stopping the export…";
  try { await api("/api/job/cancel", {method: "POST", body: {id: state.job}}); }
  catch (error) {
    if (!currentExport(state) || !state.job) return;
    showJobError($("portExportLog"), error.message);
    stop.disabled = false; stop.textContent = "Stop the export";
  }
}

async function showExport(state, kind, button) {
  if (!currentExport(state)) return;
  button.disabled = true;
  try {
    const result = await api("/api/play-export", {method: "POST", body: {slug: state.slug, kind, show: true}});
    if (currentExport(state) && result?.ok === false) showJobError($("portExportLog"), result.message);
  } catch (error) {
    if (currentExport(state)) showJobError($("portExportLog"), error.message);
  } finally { button.disabled = false; }
}

/* Reattach to the project's running Play or behaviour job from the readiness report. */
function attachPlay(play) {
  if (!play) return;
  if (play.behaviour_job && !behaviourJob) checkBehaviour(play.behaviour_job);
  if (play.render_scan_job && !scanJob) scanRenderFaults(play.render_scan_job);
  if (play.pictures_job && !picturesJob) checkPictures(play.pictures_job);
  if (play.render_selftest_job && !selftest.job) runSelftest(play.render_selftest_job);
  if (play.byte_order_job && !byteOrderJob) checkByteOrder(play.byte_order_job);
  if (play.state_job && !stateJob) checkState(play.state_job);
  if (play.sound_job && !soundJob) checkSound(play.sound_job);
  if (play.shiftability_job && !shiftabilityJob) checkShiftability(play.shiftability_job);
  if (play.screenshot_sheet_job && !screenshotSheetJob) captureScreenshotSheet(play.screenshot_sheet_job);
  if (playJob) return;
  if (play.job) { playGame(play.job); return; }
  $("portStop").hidden = !play.url; playStopLabel();
}

/* Inspector watch list (docs/PORTING.md, "The inspector"): what the browser build's F3 overlay watches, edited here and
   kept per project (/api/port-inspector). Every change is saved at once; a struct's fields can be read from the code. */
const inspectorEdit = {slug: null, config: null, sort: "name", descending: false, busy: false, fields: null, types: []};
function inspectorHex(n) { return "0x" + (n >>> 0).toString(16).toUpperCase().padStart(8, "0"); }
function inspectorAddress(a) { return typeof a === "number" ? inspectorHex(a) : String(a); }
function inspectorStatus(text, bad = false) {
  const box = $("inspectorStatus"); if (!box) return;
  box.textContent = text; box.classList.toggle("error", !!bad);
}
function inspectorBusy(busy) {
  inspectorEdit.busy = busy;
  for (const id of ["inspectorAdd", "inspectorGuess"]) if ($(id)) $(id).disabled = busy;
  for (const b of document.querySelectorAll ? document.querySelectorAll("#inspectorRows button") : []) b.disabled = busy;
}
function inspectorSorted(watch) {
  const key = inspectorEdit.sort, dir = inspectorEdit.descending ? -1 : 1;
  const value = (w) => key === "name" ? w.name.toLowerCase() : key === "type" ? w.type
    : key === "address" ? (typeof w.address === "number" ? w.address : null)
    : key === "count" ? (w.count || 1) : (w.fields || []).length;
  return watch.map((w, index) => ({w, index})).sort((a, b) => {
    const x = value(a.w), y = value(b.w);
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;  // a symbol not yet resolved goes last
    return (x < y ? -1 : x > y ? 1 : 0) * dir;
  });
}
function drawInspectorEditor() {
  const config = inspectorEdit.config; if (!config || !$("inspectorRows")) return;
  const watch = config.watch || [];
  $("inspectorContext").textContent = watch.length ? `${watch.length} watched` : "Variables and structs the browser build shows live";
  $("inspectorTable").hidden = !watch.length; $("inspectorEmpty").hidden = !!watch.length;
  $("inspectorEnabled").checked = config.enabled !== false;
  const th = (key) => document.querySelector ? document.querySelector(`#inspectorTable [data-sort="${key}"]`) : null;
  for (const key of ["name", "address", "type", "count", "fields"]) {
    const button = th(key); if (!button) continue;
    const head = button.parentElement || button;
    head.setAttribute("aria-sort", inspectorEdit.sort === key ? (inspectorEdit.descending ? "descending" : "ascending") : "none");
    button.textContent = {name: "Name", address: "Address", type: "Type", count: "Items", fields: "Fields"}[key]
      + (inspectorEdit.sort === key ? (inspectorEdit.descending ? " ↓" : " ↑") : "");
  }
  const rows = inspectorSorted(watch).map(({w, index}) => {
    const row = document.createElement("tr");
    const cell = (text) => { const td = document.createElement("td"); td.textContent = text; return td; };
    row.append(cell(w.name), cell(inspectorAddress(w.address)), cell(w.type), cell(String(w.count || 1)),
      cell((w.fields || []).length ? String(w.fields.length) : ""));
    const act = document.createElement("td"), remove = document.createElement("button");
    remove.type = "button"; remove.className = "ghost small-btn"; remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${w.name} from the watch list`);
    remove.onclick = () => removeWatched(index);
    act.append(remove); row.append(act);
    return row;
  });
  $("inspectorRows").replaceChildren(...rows);
}
async function loadInspectorEditor() {
  if (!$("inspectorPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let reply;
  try { reply = await api("/api/port-inspector?slug=" + encodeURIComponent(slug)); } catch (error) { reply = null; }
  if (S.slug !== slug || !reply || !reply.config) { if (S.slug === slug) $("inspectorPanel").hidden = !reply || !reply.config; return; }
  if (inspectorEdit.busy && inspectorEdit.slug === slug) return;  // a save is in flight: its answer is the newer list
  if (inspectorEdit.slug !== slug) inspectorEdit.fields = null;
  inspectorEdit.slug = slug; inspectorEdit.config = reply.config;
  $("inspectorPanel").hidden = false;
  if (reply.types && $("inspectorType") && !$("inspectorType").children.length) {
    inspectorEdit.types = reply.types;
    $("inspectorType").replaceChildren(...reply.types.map((t) => { const o = document.createElement("option"); o.value = o.textContent = t; return o; }));
    $("inspectorType").value = "u32";
  }
  drawInspectorEditor();
}
async function saveInspector(config, done) {
  const slug = S.slug;
  inspectorBusy(true); inspectorStatus("Saving the watch list…");
  let saved = false;
  try {
    const reply = await api("/api/port-inspector", {method: "POST", body: {slug, config}});
    if (S.slug !== slug) return;
    inspectorEdit.config = reply.config; inspectorStatus(done || "Saved. The next browser build carries it."); saved = true;
  } catch (error) { if (S.slug === slug) inspectorStatus(error.message, true); }
  finally { inspectorBusy(false); drawInspectorEditor(); }
  return saved;
}
function removeWatched(index) {
  const config = inspectorEdit.config; if (!config || inspectorEdit.busy) return;
  const gone = config.watch[index];
  saveInspector({...config, watch: config.watch.filter((_, i) => i !== index)}, `Removed ${gone.name}.`);
}
function addWatched() {
  const config = inspectorEdit.config; if (!config || inspectorEdit.busy) return;
  const text = $("inspectorAddress").value.trim();
  if (!text) { inspectorStatus("Type a symbol's name or an address like 0x80123450.", true); $("inspectorAddress").focus(); return; }
  const entry = {name: text, address: text, type: $("inspectorType").value || "u32"};
  const count = parseInt($("inspectorCount").value, 10), stride = parseInt($("inspectorStride").value, 10);
  if (count > 1) entry.count = count;
  if (stride > 0) entry.stride = stride;
  if (inspectorEdit.fields && inspectorEdit.fields.length) entry.fields = inspectorEdit.fields;
  return saveInspector({...config, watch: [...config.watch, entry]}, `Added ${text}.`).then((saved) => {
    if (saved) {  // an error keeps the box so it can be corrected
      $("inspectorAddress").value = ""; inspectorEdit.fields = null; $("inspectorFields").textContent = "";
    }
  });
}
async function guessInspectorFields() {
  const slug = S.slug, button = $("inspectorGuess");
  const argument = $("inspectorArgument").value.trim() || ($("inspectorFunction").value.trim() ? "arg0" : $("inspectorAddress").value.trim());
  if (!argument) { $("inspectorFields").textContent = "Name a global in the box above, or a function and which pointer."; return; }
  button.disabled = true; $("inspectorFields").textContent = "Reading the game's code…";
  try {
    const reply = await api("/api/port-inspector-layout", {method: "POST", body: {slug, function: $("inspectorFunction").value.trim(), argument}});
    if (S.slug !== slug) return;
    inspectorEdit.fields = reply.layout.fields; $("inspectorFields").classList.remove("error");
    $("inspectorFields").textContent = `${reply.layout.fields.length} fields of ${reply.layout.what} (${reply.layout.size} bytes seen): `
      + reply.layout.fields.map((f) => `+0x${f.offset.toString(16).toUpperCase()} ${f.type}`).join(", ") + ". They go with the next entry added.";
  } catch (error) { inspectorEdit.fields = null; if (S.slug === slug) { $("inspectorFields").textContent = error.message; $("inspectorFields").classList.add("error"); } }
  finally { button.disabled = inspectorEdit.busy; }
}
let inspectorSearchTimer = null;
function searchInspectorSymbols() {
  clearTimeout(inspectorSearchTimer);
  inspectorSearchTimer = setTimeout(async () => {
    const slug = S.slug, text = $("inspectorAddress").value.trim();
    if (text.length < 2 || /^0x/i.test(text)) return;
    try {
      const reply = await api(`/api/port-inspector?slug=${encodeURIComponent(slug)}&symbols=${encodeURIComponent(text)}`);
      if (S.slug !== slug || !reply.symbols) return;
      $("inspectorSymbols").replaceChildren(...reply.symbols.map(([name, address]) => {
        const o = document.createElement("option"); o.value = name; o.label = inspectorHex(address); return o;
      }));
    } catch (error) { /* the box still takes a typed name or address */ }
  }, 200);
}
function wireInspectorEditor() {
  $("inspectorAdd").onclick = addWatched;
  $("inspectorGuess").onclick = guessInspectorFields;
  $("inspectorAddress").oninput = searchInspectorSymbols;
  $("inspectorEnabled").onchange = () => { if (inspectorEdit.config && !inspectorEdit.busy) saveInspector({...inspectorEdit.config, enabled: $("inspectorEnabled").checked}); };
  for (const button of document.querySelectorAll ? document.querySelectorAll("#inspectorTable [data-sort]") : []) {
    button.onclick = () => {
      const key = button.dataset.sort;
      inspectorEdit.descending = inspectorEdit.sort === key ? !inspectorEdit.descending : false; inspectorEdit.sort = key;
      drawInspectorEditor();
    };
  }
}

/* Dev boot (docs/PORTING.md): start the port in a recorded state. The panel shows what is recorded, starts the agent
   that finds it (the header's launcher, task "boot"), tests it again as a background job and plays with it. */
let devBootJob = null;
function devBootBusy(busy) {
  for (const id of ["devBootFind", "devBootTest", "devBootPlay", "devBootBeside", "devBootForget"]) if ($(id)) $(id).disabled = busy || $(id).dataset.off === "1";
  $("devBootStop").hidden = !busy; $("devBootStop").disabled = false;
}

async function loadDevBoot(existing = null) {
  if (!$("devBootPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let saved;
  try { saved = await api("/api/dev-boot?slug=" + encodeURIComponent(slug)); } catch (error) { saved = null; }
  if (S.slug !== slug || !saved) return;
  $("devBootPanel").hidden = !saved.available;
  const recipe = saved.recipe;
  $("devBootContext").textContent = recipe ? `Reaches ${recipe.state} by retrace ${recipe.reach.vi}` : "Not found yet";
  $("devBootState").textContent = recipe
    ? `Recorded: ${recipe.redirect ? `calls to ${recipe.redirect.from} go to ${recipe.redirect.to}; ` : ""}${recipe.writes.length} setting${recipe.writes.length === 1 ? "" : "s"} written; ${recipe.reach.checks.length} word${recipe.reach.checks.length === 1 ? "" : "s"} of RAM show ${recipe.state}.${recipe.note ? " " + recipe.note : ""}`
    : "No dev boot is recorded for this game. Find the dev boot starts an agent that looks for one.";
  for (const [id, off] of [["devBootTest", !recipe], ["devBootPlay", !recipe], ["devBootBeside", !recipe], ["devBootForget", !recipe], ["devBootFind", !!recipe]]) {
    $(id).dataset.off = off ? "1" : "0"; $(id).disabled = off || !!devBootJob;
  }
  const tries = saved.tries || [];
  $("devBootDetails").hidden = !recipe && !tries.length;
  $("devBootRecipe").textContent = [recipe ? "Recorded recipe:\n" + JSON.stringify(recipe, null, 1) : "",
    ...tries.map((t, i) => `Try ${i + 1} (newest first): ${t.verdict.status}${t.verdict.reason ? ", " + t.verdict.reason : ""}\n` + JSON.stringify(t.recipe, null, 1))].filter(Boolean).join("\n\n");
  if (saved.job && !devBootJob && !existing) testDevBoot(saved.job);
}

async function testDevBoot(existing = null) {
  if (devBootJob) return;
  const slug = S.slug, log = $("devBootLog");
  devBootJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Running the port with the dev boot, then without it", [], "Tested.");
  devBootBusy(true);
  try {
    const result = existing ? { job: existing.id } : await api("/api/dev-boot", { method: "POST", body: { slug, action: "test" } });
    devBootJob = result.job;
    await followJob(result.job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    devBootJob = null; finish(); devBootBusy(false);
    loadDevBoot();
  }
}

async function stopDevBoot() {
  const stop = $("devBootStop");
  stop.disabled = true;
  try { if (devBootJob && devBootJob !== "starting") await api("/api/job/cancel", { method: "POST", body: { id: devBootJob } }); }
  catch (error) { showJobError($("devBootLog"), error.message); stop.disabled = false; }
}

async function forgetDevBoot() {
  const slug = S.slug, button = $("devBootForget");
  button.disabled = true;
  try {
    await api("/api/dev-boot", { method: "POST", body: { slug, action: "forget" } });
    showJobError($("devBootLog"), "");
  } catch (error) { $("devBootLog").hidden = false; showJobError($("devBootLog"), error.message); }
  finally { loadDevBoot(); }
}

function findDevBoot() {
  LZ.task = "boot";
  showLaunch();
}

async function playWithDevBoot(beside = false) {  // beside: the reversing emulator gets the same start
  if (playJob || !portBuildAvailable()) return;
  const slug = S.slug, log = $("portPlayLog"), button = $(beside ? "devBootBeside" : "devBootPlay");
  playJob = "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Building the game for the PC", [button, $("portPlay")].filter(Boolean), "Playing.");
  $("portStop").hidden = false; $("portStop").disabled = false; playStopLabel();
  let playing = false;
  try {
    let result = await api("/api/play", { method: "POST", body: { slug, ...portBuildRequest(), dev_boot: true, ...(beside ? { compare: true } : {}) } });
    if (result.job) { playJob = result.job; result = await followJob(result.job, log, null, () => S.slug === slug); }
    if (result?.url) {
      if (result.window) log.append("\nThe game opened in its own window, in the dev boot's state; closing it stops the game.");
      else { log.append("\nThe game runs at " + result.url + " (opened in your browser)."); window.open(result.url, "_blank", "noopener"); }
      playing = true;
    }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    playJob = null; finish(); updatePortBuildActions();
    $("portStop").hidden = !playing; $("portStop").disabled = false; playStopLabel();
  }
}

if ($("portPanel")) {
  $("portRecompile").onclick = () => runRecompile();
  $("portRecompileStop").onclick = stopRecompile;
  $("portDiscoveryAll").onchange = (event) => {
    const review = recompileReview;
    if (review?.slug !== S.slug) return;
    review.selected.clear();
    if (event.target.checked) for (const address of review.eligible) review.selected.add(address);
    for (const input of review.inputs) input.checked = event.target.checked;
    updateRecompileSelection();
  };
  $("portDiscoveryAdd").onclick = () => {
    const review = recompileReview;
    if (review?.slug === S.slug && review.selected.size) {
      return runRecompile(null, {revision: review.revision, addresses: [...review.selected]});
    }
  };
  $("portPlay").onclick = () => playGame();
  if ($("portBeside")) $("portBeside").onclick = () => playGame(null, true);
  $("portStop").onclick = stopGame;
  for (const input of exportChoices()) input.onchange = saveExportTargets;
  $("portExportStart").onclick = () => exportGame();
  $("portExportStop").onclick = stopExport;
  $("portRenameCalls").onclick = fixRenamedCalls;
  $("portFixCalls").onclick = fixDisagreeingCalls;
  $("portExtract").onclick = extractAssets;
  if ($("portOpenRomExplorer")) $("portOpenRomExplorer").onclick = () => { if (typeof setTab === "function") setTab("rom"); };
  if ($("portBehaviour")) $("portBehaviour").onclick = () => checkBehaviour();
  if ($("portBehaviourStop")) $("portBehaviourStop").onclick = stopBehaviour;
  if ($("portScan")) $("portScan").onclick = () => scanRenderFaults();
  if ($("portScanStop")) $("portScanStop").onclick = stopScan;
  if ($("portPictures")) $("portPictures").onclick = () => checkPictures();
  if ($("portPicturesStop")) $("portPicturesStop").onclick = stopPictures;
  if ($("selftestRun")) $("selftestRun").onclick = () => runSelftest();
  if ($("portByteOrder")) $("portByteOrder").onclick = () => checkByteOrder();
  if ($("portByteOrderStop")) $("portByteOrderStop").onclick = stopByteOrder;
  if ($("portState")) $("portState").onclick = () => checkState();
  if ($("portStateStop")) $("portStateStop").onclick = stopState;
  if ($("portSound")) $("portSound").onclick = () => checkSound();
  if ($("portSoundStop")) $("portSoundStop").onclick = stopSound;
  if ($("portShiftability")) $("portShiftability").onclick = () => checkShiftability();
  if ($("portShiftabilityStop")) $("portShiftabilityStop").onclick = stopShiftability;
  if ($("portSheetRun")) $("portSheetRun").onclick = () => captureScreenshotSheet();
  if ($("portSheetStop")) $("portSheetStop").onclick = stopScreenshotSheet;
  if ($("portPlaythroughStart")) $("portPlaythroughStart").onclick = startPlaythroughAgent;
  if ($("portPlaythroughApply")) $("portPlaythroughApply").onclick = applyPlaythroughScript;
  if ($("portPlaythroughReset")) $("portPlaythroughReset").onclick = resetPlaythroughScript;
  if ($("portPlaythroughSelect")) $("portPlaythroughSelect").onchange = (e) => { activePlaythroughId = e.target.value; if (lastPortReport) renderPlaythrough(lastPortReport); };
  if ($("portPlaythroughRenameBtn")) $("portPlaythroughRenameBtn").onclick = () => openPlaythroughNameForm("rename");
  if ($("portPlaythroughNewBtn")) $("portPlaythroughNewBtn").onclick = () => openPlaythroughNameForm("create");
  if ($("portPlaythroughNameForm")) $("portPlaythroughNameForm").onsubmit = submitPlaythroughNameForm;
  if ($("portPlaythroughNameCancel")) $("portPlaythroughNameCancel").onclick = () => { $("portPlaythroughNameForm").hidden = true; playthroughNameMode = null; };
  if ($("portPlaythroughRecordBtn")) $("portPlaythroughRecordBtn").onclick = openPlaythroughRecordForm;
  if ($("portPlaythroughRecordStop")) $("portPlaythroughRecordStop").onclick = stopGame;
  if ($("portPlaythroughReplayBtn")) $("portPlaythroughReplayBtn").onclick = replayPlaythrough;
  if ($("portPlaythroughReplayStop")) $("portPlaythroughReplayStop").onclick = stopGame;
  if ($("portPlaythroughRecordMode")) $("portPlaythroughRecordMode").onchange = () => updatePlaythroughRecordForm(false);
  if ($("portPlaythroughRecordPreset")) $("portPlaythroughRecordPreset").onchange = (e) => { if ($("portPlaythroughRecordStartVi")) $("portPlaythroughRecordStartVi").value = e.target.value; updatePlaythroughRecordForm(true); };
  if ($("portPlaythroughRecordStartVi")) $("portPlaythroughRecordStartVi").oninput = () => updatePlaythroughRecordForm(true);
  if ($("portPlaythroughRecordDevBoot")) $("portPlaythroughRecordDevBoot").onchange = () => updatePlaythroughRecordForm(true);
  if ($("portPlaythroughRecordForm")) $("portPlaythroughRecordForm").onsubmit = submitPlaythroughRecordForm;
  if ($("portPlaythroughRecordCancel")) $("portPlaythroughRecordCancel").onclick = () => { $("portPlaythroughRecordForm").hidden = true; };
  $("portAssets").onclick = writeAssetMap;
  $("portDrafts").onclick = draftPortData;
  $("portCompile").onclick = compileForPc;
  $("portReload").onclick = loadPortReadiness;
  $("devBootFind").onclick = findDevBoot;
  $("devBootTest").onclick = () => testDevBoot();
  $("devBootStop").onclick = stopDevBoot;
  $("devBootForget").onclick = forgetDevBoot;
  $("devBootPlay").onclick = () => playWithDevBoot();
  if ($("devBootBeside")) $("devBootBeside").onclick = () => playWithDevBoot(true);
  if ($("inspectorAdd")) wireInspectorEditor();
}
