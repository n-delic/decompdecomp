# Moving the app's repairs onto the Rust library

The app still depends on the Python package `decomprepair` (pinned to the tarball of decomp-repair v0.6.716, the last release
with Python modules). From 0.6.720 decomp-repair is a pure-Rust crate with a C ABI. The goal: the app needs the Python package
no more, and every repair call goes to the Rust library. This document is stage A: the inventory, a shim with both backends,
a differential test, measurements and the plan. Stage B (rewriting the ~300 importing files) waits for review of this.

Everything here was measured on one Apple Silicon Mac (16 cores, shared and heavily loaded during the runs: load average 20-34)
against decomp-repair `main` at 9447936b (0.6.750 plus two commits; the app's pin, repair_library.toml, is 67738c9c, two commits
older: one of the two raises the ABI's regex step budget to Python's, which matters for agreement). Nothing was run on Linux or
Windows.

## Decisions

1. **One door: `decompnet.repairs`.** `from ..repairs import integer_abi` then `integer_abi.some_fn(...)`. Chosen once per
   process by `DECOMP_REPAIR_BACKEND=python|rust`, default `python`.
   - `python`: each name *is* the installed package's module (`decompnet.repairs.csource is decomprepair.csource`), so the
     default changes nothing, a monkeypatch through either name is seen through both, and rust_twins/repair_batch behave as
     today. This makes the stage B codemod a no-op at run time.
   - `rust`: each name is a `RustModule` whose functions lay their arguments out in the Python signature's order (defaults and
     keyword-only included), call `decomprepair_dispatch_json("module.function", ...)` and convert the answer back.
   - `import decompnet.repairs.x`, `from decompnet.repairs.x import f` and string patches (`monkeypatch.setattr(
     'decompnet.repairs.x.f', ...)`) work on both (a `sys.meta_path` finder registers the module object).
2. **No silent fallback.** On the rust backend a name the crate has no twin for is a function that raises `NoRustTwin` when
   called (importing a module never fails, using the missing piece does, and it is logged once); a call the library answers
   with null (its `ni`, a panic, an answer outside the wire format) raises `RepairDeclined`. The Python package is never
   imported by the rust backend. Both exceptions are counted (`decompnet.repairs.stats()`).
3. **What the ABI can't say is frozen from the last Python release** into `src/decompnet/repairs/tables.json`
   (tools/freeze_repair_tables.py; names, defaults and the library's own constants, no game data):
   - each used function's parameters (kinds, defaults), whether it was a generator (the shim then returns an iterator);
   - the 918 constants the app reads (`FAMILIES` that `repair_generation` reads off a module, `FAMILY`, patterns, tables):
     the Rust crate exposes families only for declared repairs, and constants not at all;
   - which `module.function` names the crate has an arm for (read from `src/modules/*.rs` at the pinned ref), and which arms
     read another shape of call (`reshaped`: an arm that reads more arguments than the Python takes, because a callback or
     object became a table or names; or a module whose dispatch strips its own prefix, the `target_*_repairs` family);
   - the shape of each function's answer where the wire flattens it (`_shape.py`: a dict comes back as `[key, value]` pairs or,
     for a record, as a tuple of its values; a set as a list), inferred from the Python's recorded answers;
   - functions whose Python changed an argument in place (`layout_frontiers.offer`): refused, they need an adapter.
   The `__all__` of the four star-imported modules (`app/switch_tables.py`, `layout_frontiers.py`, `expression_recipes.py`,
   `arch/mips_debug_break.py`) is frozen too.
   Stage B should replace the twin list with a question to the library (see "Crate changes").
4. **One loader** (`repairs/_library.py`), reusing where app/native_library.py builds and installs the library:
   `DECOMP_REPAIR_LIB`, `DECOMP_REPAIR_ENGINE_LIB`, `decompnet/bin/<lib>` (shipped copy, like the gateway; none today),
   the pin's build in the data folder (`<data>/repair-library/<ref>/`, which needs no Python package), then the copy installed
   in the package's `bin/`. One `ctypes` handle per process; ctypes releases the GIL during each call. A missing library is a
   `LibraryMissing` with a sentence saying how to get one.
5. **Stack**: `decomprepair_set_stack_mb(256)` by default (`DECOMP_REPAIR_STACK_MB`): dispatch then runs on the library's
   large-stack workers, so a deeply nested source can't overflow a Python thread's stack and kill the server. Cost measured:
   20 us instead of 8 us per tiny call.
6. **Memo and text cache** (`_rust._Memo`, `_wire._text`): every arm is pure, and the app asks the same question many times
   (one draft pass over three small functions called `csource.find` 1,533 times; the Python library kept such answers in
   `lru_cache`s). Without it `csource.find` on a 15 KB source costs 0.62 ms per call (escaping and shipping the text) where the
   Python answers from its cache in 0.1 us; with it 0.4 us. Only immutable answers or lists of them are kept (each caller gets
   its own list), 1,024 per function; `DECOMP_REPAIR_CACHE=0` turns it off. Encoded long texts are kept by value (64).
7. **Owned modules** (`repairs/owned/`): the few library modules whose objects the app passes around and the ABI can't carry
   are copied from v0.6.716 with provenance and served by both backends: `symbols` (`Symbol`, `SymbolTable`, used
   in 58 files) so far. It is the app's to change: it resolves names with their overlay segment's suffix, which the
   library's copy does not. Stage B adds the other object helpers listed below, or replaces their uses.
8. **The registry** on the rust backend is `repairs/_registry.py`: `decomprepair_registry_json` for the list (rules from
   `DECOMP_REPAIR_RULES` included, the library reads them itself), `Repair.function()` is the shim's `module.variants` when the
   tables know it (so a patch is honoured as before), else a `decomprepair_run_json` caller; `registry.run` asks
   `decomprepair_run_json`. Note the Rust registry has 1,547 repairs where the pure-Python registry has 1,213 (the Python one
   lists the Rust-only modules too when the library is installed beside it, which is today's default with cargo).

## What the app uses (docs/repair_usage_inventory.md, tools/repair_usage_inventory.py)

AST over src/ and tests/, through the 40 alias modules (`forks/csource.py`, `rom/symbols.py`, `arch/mips*.py`, `m2cfix.py`,
`permuter*.py`, ...), relative imports, string-named calls (`L + 'module.function'` in deep_permuter, `generation_calls.CALLS`,
`offload.EXTRA`), getattr and monkeypatches:

- 307 files in src/ and 283 in tests/ import it; 2,238 import statements; 1,736 distinct names (1,562 used by src/) in 820
  library modules (790 by src/).
- Of the **1,118 callables src/ uses**: 925 have a Rust arm with the same call (83%); 45 have an arm that takes precomputed
  tables where Python took a callback (`resolve`, `symbols`, `read_data`: 65 functions take one); 101 are reshaped (the arm reads
  another shape: callbacks or objects turned into names/tables, `target_*_repairs`' evidence by name, `repair_localisation`'s
  evidence object); 39 are in a ported module but have no arm (`call_lifetime_repairs.block_path` takes a View object, 17 calls;
  `mips.rabbitizer_category` returns a rabbitizer enum, 18 calls; ...); 8 are in modules with no Rust file.
- 438 attributes (427 constants, 8 compiled patterns): all frozen except a `PosixPath` and 4 classes.
- `.variants` is used 761 times in src/ (334 calls, 338 references such as `_generated(m.variants, ...)`, 89 by name).
- 4 generators, 86 functions with keyword-only parameters, 2 classes used widely (`symbols.Symbol` 47 calls in 50 files,
  `symbols.SymbolTable` 58 files), plus `local_flow.Flow`, `registry.Repair`, `permuter_formatting.LineGroups`.

**Python-only remainder to vendor** (no Rust twin; the user has deferred porting the randomizer): exactly the decomp-permuter
generator and the files it imports, which app/permute.py runs by path in decomp-permuter's own checkout
(`GENERATOR = Path(decomprepair.__file__).parent / "permuter_gen.py"`, with its siblings):

| file (v0.6.716 `src/decomprepair/`) | lines | sha256 | imports |
|---|---|---|---|
| permuter_gen.py | 836 | 7835c5a8c47b921a… | stdlib; inside its entry point: decomp-permuter's `src.*` and `perm_pycparser` (from the pinned toolchain), and the five below as top-level modules |
| permuter_capture.py | 122 | 7db49e6a00099be7… | stdlib |
| permuter_clone.py | 49 | 2b8e8bf362ea79bc… | stdlib |
| permuter_dependencies.py | 159 | f652bb7d94a264a7… | stdlib |
| permuter_focus_lines.py | 94 | 3a47c749b3fd7472… | stdlib (has a Rust file, but the generator needs the Python classes) |
| permuter_formatting.py | 136 | 0bc3cb5e52276784… | stdlib (`LineGroups`; Rust file exists, the generator needs the class) |

Plan: `src/decompnet/vendor/decomp_permuter_glue/` holding those six files unchanged plus a `PROVENANCE.md` (repository,
tag v0.6.716, path, sha256 of each, AGPL-3.0-only like the app; decomp-permuter itself is MIT and stays a pinned tool), a test
that checks the hashes, and `permute.GENERATOR` pointing there. `repair_tokens.py` (8 lines, a token regex) is owned rather than
vendored. The app's in-process uses of `permuter_gen` (`msvc_as_c`, `type_names`, ...) import the vendored copy too.
`permuter.mutate` and `permuter_initialization.unsafe_temporary` have arms; similar_matches.py's references to
`permuter._rewrite`/`_retype_local`/... (private functions passed as values) do not.

## Differential test (tools/repair_differential.py)

Oracle: v0.6.716 unpacked into /tmp, first on `PYTHONPATH`, `DECOMP_RUST_CORE=0`. A recorder wraps every used library function
and records only the outermost calls (the app's, not the library's calls to itself) with the arguments as the app passed them,
the Python's answer and whether the Python changed an argument in place; up to 200 distinct calls per function. Then each call
is replayed through the shim on the Rust library and compared exactly (types included). Two corpora, both synthetic or already in
the repositories:

1. the app's own tests that touch the library (283 test files, run with `-p repair_differential`; 5,356 passed, 27 failed, of which
   24 fail the same way without the recorder in this sandbox: network blocked, missing tools, `_break_header` missing through a
   star import on main);
2. the draft pass (`draft_repairs.variants`, unlimited) over 135 functions of the demo projects, a few zlib files from
   `projects/zlib-n64` and one generated 15.8 KB function.

Distinct calls replayed (after the shape table and the reshaped flags):

| class | tests corpus | draft corpus | meaning |
|---|---|---|---|
| equal | **156,009** | **37,824** | same value, same types |
| no_twin | 3,146 (41 functions) | 238 (3) | refused loudly: no arm, reshaped arm, or mutating function |
| declined | 317 (24) | 88 (1) | the Rust answered null where the Python answered something |
| declined_empty | 974 (63) | 0 | the Rust answered null where the Python answered `[]`/`{}`/None |
| python_object | 0 | 200 (1) | the Python answered an object (`integer_repair_support.View`) |
| differ | 30 (5) | 0 | a different value |
| mutates | 278 (1) | 0 | the Python changed its argument (`layout_frontiers.offer`) |
| shim_error | 1 | 0 | `registry.run` of a rule a test registered in the Python registry only |
| not replayable | 507,744 calls (75 functions) | 166,429 (8) | an argument with no wire form: `registry.pairs(Repair)` (481k, answered in Python by the shim's registry), `integer_repair_support.locals_for(View)`, `call_lifetime_repairs.block_path(View)`, `local_flow.analyze`, `rules.apply(compiled rule)` ... |

Without the shape table the tests corpus had 255 `dict_as_pairs`, 25 `set_as_list`, 33 `containers` and 52 more `differ` calls
in 19 functions (mostly the MIPS evidence readers `mips_search.read`, `mips_regions.read`, `mips_returns.result`,
`mips_runtime.*`, `mips_source_recovery.*`, `target_call_arity_repairs.calls`). The shapes were inferred from the same
recordings, so that fix is in-sample: shapes inferred from the draft corpus alone fix none of them (those readers are not on
the draft path). Every function whose answer holds a dict or set needs its shape recorded, or better, the crate should answer
records as JSON objects.

Every disagreement, by cause:

- **The wire format loses dicts and records** (fixed by the shape table where it was recorded): a dict comes back as pairs, a
  record such as `{'offset': 16, 'callee': 'step', 'ordinal': 2}` as `(16, 'step', 2)` (`mips_pointer_lifetime.read`,
  `halfword_store_repairs.sites`, `mips_tail_dispatch.read`, `mips_local_storage.read`), a set as a list
  (`csource.condition_names`, `mips_arguments.evidence`). Records whose fields vary between answers can't be rebuilt from a
  tuple: `mips_local_storage.read` still differs in 6 of 27 calls. Deliberate in the crate (no dict in the wire format).
- **Arms that answer outside the wire format**: `mips_stack.repair_layout` answers `{}` for an empty layout, which
  `decomprepair_dispatch_json` can't convert, so every call with nothing to report is null (185 declined + 7 empty, 0 equal).
  Crate bug.
- **Real Rust bugs** (the Python's answer is the documented behaviour): `mips.asm_reason` answers None for 21 of 230 calls where
  the Python names the reason ("uses addi (integer arithmetic that traps on overflow)", "writes s0 before saving it"),
  reproduced outside the tests (`8c82000024100001...`, `20820001...`); `m2cfix.expand_macros` leaves a source's own
  `#define W(p,o)` field macros unexpanded (1 of 17).
- **Callbacks stubbed in the arm**: `m2cfix.refine_draft` passes no `hardware` table, so `M2C_BREAK(9)` is not turned into
  `__builtin_mips_debug_break()` (1 of 55). Deliberate (callback); needs the table from the caller.
- **Record arguments**: the Python takes dicts (`mips_callback_flow.trace`'s functions `{'name','rom','size','vram'}`), the arm
  reads positional tuples, so the dict pairs make it panic (40 declined, 4 equal). Needs an argument shape (adapter).
- **Loose argument types the Python tolerates**: a test passes `flags='-O2'` (a string, not a tuple) to ten families; the Python
  ignores it, the arms panic (44 declined_empty each in `phase_union_repairs`, `macro_address_repairs`, `float_bit_argument_repairs`,
  `debug_*`, `conversion_scheduling_repairs`, `byte_address_inline_repairs`, `storage_scope_repairs`, `float_register_argument_repairs`).
  The app's own calls pass tuples; the shim could coerce a string to a one-item tuple, but that hides caller bugs: left as is.
- **Hand-backs the crate documents** (`ni`: "the arguments are ones the original reads its own way"): `guarded_call_repairs.variants`
  reads C with pycparser when the Python has it (19 declined, 426 equal), `pointer_local_merge_repairs.variants` (133 empty, 123
  equal), `switch_constant_dispatch.variants` (9 + 35 of 336), `later_local_repairs`, `scalar_storage_reuse`, `loop_storage_shapes`.
  In the draft pass these are families that propose nothing where the Python proposed something.
- **Objects as answers or arguments** (not replayable or `python_object`): `integer_repair_support.view` returns
  `View(source, clean, opening, end)` with a `body` property; its arm returns `(opening, end, body)`. `pointer_pair_repairs.context`,
  `copy_lifetime_repairs.context`, `branch_call_support.facts`, `local_flow.analyze` (`Flow`), `mips.rabbitizer_category`
  (a rabbitizer enum) likewise. These must be owned in the app (like `symbols`) or their uses rewritten.
- **The Rust registry has more repairs** (`registry.get('arm_untouched_param_argument')`: None in the pure Python, a Rust-only
  repair here). Deliberate: the same as today's default when the library is installed.
- **Set-order nondeterminism**: none seen. Python sets in answers were rebuilt as sets by the shape table; no `order` class
  remained.

## The app's tests on each backend

- **python backend** (the default, which the shim leaves unchanged): the 51 test files named for this task (draft_repairs,
  cheap_draft_repairs, library_family_wiring, deep_permuter, permute and the permuter_* files, repair_batch, repair_library,
  m2cfix, every mips_* file, seeds, rust_twins, native_library, decomprepair, repairs_shim) give 887 passed, 3 failed, 86 skipped
  with the pure-Python oracle. The 3 (`test_mips_fcsr`, `test_mips_live_return_address`, `test_mips_float_local_reuse_integration`)
  fail identically on the untouched checkout (`decompnet.arch.mips_debug_break` has no `_break_header`: a star import does not
  bring a private name). The 283-file recording run: 5,356 passed, 27 failed, 24 of them failing without the recorder too.
  (The repository's own `integer_abi`, `csource` and `compile_timing` have no test file of that name.)
- **rust backend**, through `tools/repair_redirect.py` (the app's `decomprepair` imports pointed at the shim; no Python fallback):
  304 passed, 156 failed, 14 collection errors on the same 51 files. By cause: `mips.rabbitizer_category` has no twin (it returns a
  rabbitizer enum; 98 failures from this one helper), `integer_repair_support.view` returns a tuple where the app reads `.body` /
  `.clean` (20), `mips_callback_flow.trace` takes record dicts (14), the permuter modules are not served (14 collection errors and
  21 failures: the vendoring item), `mips._mips_uses`, `mips_stack.repair_layout`'s `{}`. That is the stage B work list in test
  form.
- `tests/test_repairs_shim.py` (8 tests: wire escapes, tuples restored, frozen types, the python backend is the package itself, an
  unknown backend is refused, a missing library's sentence, Rust answers equal to the Python's, loud refusals, generators,
  patches and the registry on the rust backend) passes; the Rust tests skip where no library is built (CI today).

## Performance: the draft pass on one large function

tools/repair_backend_benchmark.py: a generated 15.8 KB, 629-line function (loops, an 8-case switch inside a list walk, globals,
struct fields through pointers, calls, floats), `draft_repairs.variants(..., limit=None)` (the beam's unlimited pass), each
configuration in its own process, 3 runs, the shim's memo emptied before each run. The machine was shared (load 20-34 on 16
cores): read the ratios, not the seconds.

| configuration | seconds (3 runs) | proposals |
|---|---|---|
| Python package, no Rust (`DECOMP_RUST_CORE=0`): what a packaged install runs today | 12.7, 12.1, 12.2 | 2,783 |
| Python package + Rust library beside it, batch on: a checkout with cargo today | **8.7, 8.3, 8.3** | 2,988 |
| the same, `DECOMP_REPAIR_BATCH=0` | 12.8, 12.0, 12.0 | 2,988 |
| shim on Rust for everything it can carry, batch on | 10.8, 10.7, 9.9 | 2,988 |
| the same, batch off | 12.4, 11.9, 11.9 | 2,988 |
| the same, plus a `dispatch_many` prefetch of 471 `variants` calls on 4 threads | 11.1, 10.3, 10.4 | 2,988 |

The proposals of every configuration with the Rust library are byte-identical (the same 2,988 sources, digest 7a73f62e706de0ae);
the pure Python has 205 fewer (the Rust-only repairs). In the shim runs 15 helpers the shim can't carry ran on a second copy of the
Python library (counted: `integer_repair_support.view`/`locals_for`/`refs`/`split_plain_declarations`, `call_lifetime_repairs.block_path`,
`local_flow.analyze`, `branch_call_support.facts`, `copy_lifetime_repairs.context`, `allocator_call_guards.dominators`,
`scalar_storage_reuse.initialized`, `mips.rabbitizer_category`, `mips.built_floats`, `mips_source_recovery.tail_branch`,
`m2c_spelling.plain`, `stack_object_size_repairs.variants`) and 21 refused calls fell back to it
(`repair_localisation.lines`, `pointer_pair_repairs.qualified_types`, `indexed_record_repairs.variants`).

Plainly: **sending every call to Rust is slower than today's mixed default** (about 10 s against 8.3 s), and only as fast as the
Python package without the batch. A profile of the shim run: about 2,999 hand-wired family calls go to Rust one at a time and take
5.4-6.6 s (1.8-2.2 ms each on this source, single-threaded); for most of these modules the Rust is no faster than CPython on a
15 KB input (on the replayed draft corpus 359 of 445 functions were slower per call in Rust, total 3.87 s against 3.77 s), which is
what app/rust_twins.py found too (its note: routing every checked twin through Rust was slower). Before the memo and the text cache
the shim run took 10.2-10.6 s with 1.8 s in escaping the same 15 KB text 9,000 times. The registry repairs' batch
(`decomprepair_run_many_json`, 4 threads) works as it does today. The prefetch did not help: the pass asks most families with other
arguments than the ones a context-based prefetch can guess, so it computed 471 answers mostly for nothing. What would help is the
pass itself sending its hand-wired families as one batch (as repair_batch does for the declared ones): about 3,000 independent calls
on 4-8 workers would take the 5.4 s to roughly 1-1.5 s.

## Shipping the library (read-only analysis; nothing in packaging/ was changed)

How the gateway ships today:
- **Checkout**: build_backend.py runs `cargo build --profile checkout` of gateway/ during `uv sync` (`DECOMP_BUILD_GATEWAY=0`
  skips); app/mcp_gateway.py prefers a current checkout build, then `decompnet/bin/decomp-mcp-gateway`, then a downloaded release
  asset (`decomp setup`, `startup_program`: `releases/latest/download/decomp-mcp-gateway-<platform>` + `.sha256`, verified).
- **Packages** (packaging/linux/build.sh: .deb/.rpm/AppImage; macos/build.sh: the .app; windows/build.ps1: the portable ZIP):
  `packaging/build_gateway.py` builds it into `src/decompnet/bin/` (gitignored) before `uv build --wheel`, so the wheel carries it;
  on Linux a static musl build when the target is installed (release.yml installs `x86_64-unknown-linux-musl` and musl-tools);
  each build script asserts `mcp_gateway.built()`.
- **install.sh** (`uv tool install` of GitHub's source archive): no Rust build; the gateway comes from the release asset.
- release.yml uploads `dist/decomp-mcp-gateway-*` (Linux x86_64, Windows x64, macOS arm64 and x86_64) with each release.

How the repair library ships today: **only by building it on the user's machine.** build_backend.py builds the pin into
`<data>/repair-library/<ref>/` during `uv sync` when cargo is there; the app builds it in the background a minute after start
(`RepairLibrary`, about 5-10 minutes the first time) and installs it into the package's `bin/`. It refuses inside a `.app` bundle
or an unwritable package (a .deb's /usr/lib), and `packaging/build_library_native.py` only compiles the Cython kernels. So
**every packaged install and every install.sh install runs its repairs in pure Python today** (the first configuration above),
and so does a checkout without cargo or before the first build ends. Removing the Python package without shipping the library
would take repairs away from all of them.

Plan, mirroring the gateway:
1. `packaging/build_repair_library.py`: fetch the pin (repair_library.toml: url + sha256, as native_library does), `cargo build
   --profile dist --lib --locked --offline` (the crate's own advice for shipped builds), copy `libdecomprepair_core.{dylib,so}` /
   `decomprepair_core.dll` into `src/decompnet/bin/` (gitignore it like the gateway), and with `--asset DIR` write
   `libdecomprepair_core-<platform>.<ext>` + `.sha256`. Each build script runs it before `uv build --wheel` and asserts the file;
   the loader already looks in `decompnet/bin/` first after the overrides.
2. release.yml uploads the assets beside the gateway's; `decomp setup` and the app's start download the asset for installs from
   source (verified by checksum, kept under toolchains like the gateway), keyed by the pin's ref so a library never mismatches
   tables.json.
3. Linux: a cdylib can't be static musl (it is loaded into a glibc Python), so it must be built against an old glibc
   (a manylinux2014 container, or cargo-zigbuild with `x86_64-unknown-linux-gnu.2.17`); built on the runner's Ubuntu 24.04 it would
   need glibc 2.39 and fail to load on older distributions. The crate is std-only, so this is the only portability question.
4. macOS: two builds (arm64, x86_64) or `lipo`; inside the .app under `Contents/.../decompnet/bin/`; the build script signs nothing
   today, so nothing changes there, but a signed/notarized app would need the dylib signed too.
5. Windows: the MSVC dll; ctypes finds it by full path, no PATH change needed.

What must still work when the library is missing (decision): on the rust backend there is **no automatic fallback** to the Python
package. The app starts, the loader's `LibraryMissing` sentence is shown once (Background work / a banner), and the repair-dependent
work (draft repairs, permuter's library lanes, Check again's repair stage) stops with that sentence while everything else runs.
The Python backend stays available as an explicit choice (`DECOMP_REPAIR_BACKEND=python`) for one or two releases after the
default flips, then the dependency goes. For checkouts the first-start build should run before the server takes repair work
(or the app should hold repair work with progress, "Building the Rust repair library", rather than start it in the background
as an optional speed-up).

Verified here: macOS arm64 only (build, load, every test and measurement above). Needs CI: Linux x86_64 (glibc baseline, the
AppImage's bundled Python), Linux aarch64 if offered, Windows x64 (dll load, the worker threads' 256 MB stacks), macOS x86_64.

## Crate changes stage B should ask for

- A name listing (`__dispatch__.names`, or `decomprepair_names_json`) and `decomprepair_version()`: then the shim asks which twins
  exist instead of reading Rust sources at freeze time, and the loader can refuse a library from another ref.
- Records and dicts as JSON objects in the `_json` answers (or the arm's field names in the registry): removes the shape table.
- Fix `mips_stack.repair_layout`'s `{}` answer, `mips.asm_reason`'s missing reasons and `m2cfix.expand_macros`' source macros.
- Arms for the 39 functions in ported modules that have none, or the app owns them.

## Stage B plan (estimate)

1. **Codemod, behaviour-neutral** (about 1 day with a script, plus review): `from decomprepair import x` and
   `from decomprepair.x import f` -> `decompnet.repairs`; alias modules (`forks/csource.py`, `rom/symbols.py`, `arch/mips*.py`,
   `m2cfix.py`, ...) re-export the shim's module; `'decomprepair.'` strings in deep_permuter, generation_calls (`_target`), offload,
   library_registry, rust_twins (`PREFIX`) and tests' string patches -> `decompnet.repairs.`; repair_batch and rust_twins find the
   library through `repairs._library`. Default backend python: CI must stay green unchanged. Freeze the tables again after it.
2. **The 20% that needs thought** (1-2 weeks): own or adapt the object helpers (View, Flow, contexts, facts, rabbitizer_category,
   about 15-25 functions); adapters for the 101 reshaped and 45 table-taking calls (precompute `resolve`/`symbols`/`read_data` answers
   into the tables the arms take; target_* evidence by name); `layout_frontiers.offer`'s in-place update; record arguments
   (`mips_callback_flow.trace`); the 39 + 8 functions with no arm; vendor the permuter files (above). Each adapter gets a differential
   test from the recordings.
3. **Batch the draft pass's hand-wired families** (2-3 days): without it the Rust backend is about 20% slower than today's default
   on a large function. One `dispatch_many` per spelling with the pass's own arguments, answers into the memo.
4. **CI and packaging** (2-4 days plus CI iterations): build the pinned library in check.yml, run `tests/test_repairs_shim.py` and the
   differential replay on the rust backend, ship the library in every package and as release assets (above).
5. **Flip the default**, keep `python` as an explicit opt-in for a release, then remove the dependency from pyproject.toml/uv.lock and
   the package-only modules (`_rust_core` uses in rust_twins/repair_batch/rust_permuter, native_library's Cython build).

## Hooking the shim in tests

- On the python backend nothing changes: `monkeypatch.setattr(module, 'variants', fake)` patches the one module object.
- On the rust backend, patch the shim's module (`monkeypatch.setattr(decompnet.repairs.x, 'variants', fake)` or the string
  `'decompnet.repairs.x.variants'`): attributes are made once and kept in the module's `__dict__`, so a patch replaces them and
  `monkeypatch.undo` restores them, and `registry.run`/`Repair.function()` honour a patched `variants`. A test that patches
  `decomprepair.x.f` patches the Python package, which the rust backend never calls: stage B rewrites those strings.
- `repair_generation` keys stages by `function.__module__`: on the rust backend that is `decompnet.repairs.x` (was `decomprepair.x`);
  the module in `sys.modules` under that name carries `FAMILIES`, so family filters work. Stage names only live in a process
  (`SKIP_STAGES`, crash blame), so the rename changes which partition a stage lands in, not any stored record.

## Risks the user should know

- Packaged and install.sh users have no Rust repair library today; dropping the Python package before the library ships in the
  packages would leave them without repairs. This is the biggest one.
- The all-Rust path is slower than today's default on a large function until the draft pass batches its calls.
- About 17% of the callables the app uses can't be called as they are (reshaped, objects, callbacks, missing arms): those are
  adapter work, not a codemod.
- The answer-shape table is only as complete as the recordings; a dict-returning function not recorded comes back as pairs. Asking the
  crate for JSON objects removes this risk.
- A SIGALRM family cap can't interrupt a Rust call (`repair_generation._bounded`), as today for the Rust twins; the ABI's regex budget
  (500 million steps, "a few seconds at the worst") is the bound instead.
- The crate's twins disagree with the Python in a few places (asm_reason, expand_macros, repair_layout's `{}`): the Rust backend
  would change those answers.
- Disk: while this was measured the shared volume ran out of space (159 MB free of 1.8 TB); the Rust build's intermediate files
  were deleted to finish. A full `cargo build` of the crate needs about 0.7 GB.

## Files

- `src/decompnet/repairs/` (`__init__`, `_library`, `_wire`, `_rust`, `_registry`, `_shape`, `owned/symbols.py`, `tables.json`)
- `tools/repair_usage_inventory.py` -> `docs/repair_usage_inventory.md`
- `tools/freeze_repair_tables.py` -> `src/decompnet/repairs/tables.json`
- `tools/repair_differential.py` (record as a pytest plugin or over C files; replay), `tools/repair_redirect.py` (run app tests with
  `decomprepair` pointed at the rust backend), `tools/repair_backend_benchmark.py`
- `tests/test_repairs_shim.py`
