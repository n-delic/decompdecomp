//! `decomp-mcp-gateway deep-permute`: one Deep Permuter search of ONE function, in its own process.
//!
//! The Python worker runs every function's search as threads of one interpreter (`app/deep_permuter.py`); this process is the
//! same search loop without the GIL, so a sweep runs as many of them side by side as it has cores. Its parts:
//!
//! * a **search engine** (`SearchEngine`) proposes candidates and learns each one's score. It has the shape of decomp-repair's
//!   `search::Searcher` (`next_batch`, `report`, `done`, `best`, `stats`); until that crate is a dependency the built-in
//!   `SwapEngine` (adjacent statements swapped, a window rotated) stands in, so the loop, the protocol and the persistence are
//!   all exercised.
//! * a **judge** (`Judge`) compiles, links, compares and RECORDS one candidate. The judge is a pool of child processes that speak
//!   JSON lines (`ProcJudge`); the app's own (`app/deep_judge_worker.py`) calls `Network.attempt`, the call every agent's `compile`
//!   makes, so attempts, the function's best candidate and a match are written by the same code and under the same locks as in
//!   the Python permuter. Nothing here writes those rows a second way, and the judge is never weakened: a match is whatever
//!   `Network.attempt` says is byte-identical after linking.
//! * the **protocol** on stdout (one JSON object per line) and stdin (`{"cmd":"stop"}`; end of input also stops). Stop answers
//!   within about a second and leaves the database consistent: the judge children are asked to end after the candidate they are
//!   judging (their transaction commits or rolls back whole), and only killed when that takes too long.
//!
//! ```text
//! decomp-mcp-gateway deep-permute --project-db <project .sqlite3> --function <id|name> --minutes <f> --max-variants <n>
//!     --profile <n> [--seed N] [--workers N] [--engine-lib <libdecomprepair_core> [--engine-config <JSON object>] [--shard I/N] [--search-profile all_repairs]] (--judge-argv '<JSON array>' | --judge-target <file> [--judge-delay-ms N])
//! ```
//! Output: `start`, `progress` (at most one a second, and at each improvement), `match`, `done`. Exit code 0 unless `done` says `error`.

use std::collections::{HashMap, HashSet, VecDeque};
use std::io::{BufRead, BufReader, Write};
use std::process::{Child, ChildStdin, ChildStdout, Command, Stdio};
use std::sync::atomic::{AtomicBool, AtomicI64, AtomicU64, Ordering};
use std::sync::mpsc::{self, RecvTimeoutError};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant};

use rusqlite::{Connection, OpenFlags};
use serde_json::{json, Value};

const PROGRESS_EVERY: Duration = Duration::from_secs(1);
const TICK: Duration = Duration::from_millis(100);
const STOP_GRACE: Duration = Duration::from_millis(700);
/// A search stuck inside one engine call (the loop that checks the budget and Stop runs on the thread that makes the call) is ended by
/// its watchdog this long after the budget, or after Stop. An engine that takes minutes on one source (a repair family on a
/// pathological function) no longer makes a one-minute search last four.
const FORCE_AFTER_BUDGET: Duration = Duration::from_secs(5);
const FORCE_AFTER_STOP: Duration = Duration::from_secs(2);
/// Set by the process entry (`serve`): after the watchdog has said `done`, the process ends, since the stuck call cannot be
/// interrupted. Tests and the lane process leave it off: the watchdog only says `done`.
static EXIT_WHEN_STUCK: AtomicBool = AtomicBool::new(false);
const STALL_STEP: f64 = 0.5; // deep_permuter.STALL_STEP / STALL_MAX
const STALL_MAX: i64 = 4;

// ---- the search engine ---------------------------------------------------------------------------------------------------

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct Candidate {
    pub id: u64,
    pub family: String,
    pub source: String,
    pub parent: Option<u64>,
}

#[derive(Clone, Debug)]
pub struct Config {
    pub source: String,
    pub name: String,
    pub seed: u64,
    /// How much wider than usual to search: a function that has stalled in earlier passes gets more (`escalation`).
    pub width_scale: f64,
}

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Stats {
    pub proposed: u64,
    pub reported: u64,
}

/// The engine the loop drives: decomp-repair's `search::Searcher` has this shape.
pub trait SearchEngine: Send {
    /// Up to `n` candidates not proposed before, best bets first. Empty when it has nothing more for now.
    fn next_batch(&mut self, n: usize) -> Vec<Candidate>;
    /// What judging candidate `id` found: its score (None: it did not compile) and whether it matched.
    fn report(&mut self, id: u64, score: Option<i64>, matched: bool);
    /// `report` with the judge's difference rows of the candidate, for an engine that ranks by them.
    fn report_rows(&mut self, id: u64, score: Option<i64>, matched: bool, _rows: Option<Vec<[String; 3]>>) {
        self.report(id, score, matched);
    }
    /// `report_rows` with an opaque token of what the candidate compiled to (equal tokens: the same code), for an engine that learns
    /// from outputs (`Config.feedback` of decomp-repair's search engine). None: unknown.
    fn report_output(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>, _output: Option<String>) {
        self.report_rows(id, score, matched, rows);
    }
    /// Nothing is left to propose and nothing reported can add more.
    fn done(&self) -> bool;
    /// The best candidate so far: (id, score).
    fn best(&self) -> Option<(u64, i64)>;
    fn stats(&self) -> Stats;
    /// Strategies the engine could not run (they need a C parser) and the caller should run on `best_source`, once the search ended.
    fn handoff(&self) -> Vec<String> {
        vec![]
    }
    /// The best source's text, when the engine keeps it.
    fn best_source(&self) -> Option<String> {
        None
    }
}

/// Ids of the first phase's candidates. An engine's ids are hashes of its candidates' sources and can be any 64-bit number, so the id
/// does not say whose a report is: `SeededEngine` knows which seed it is waiting for and gives every other report to the engine.
const SEED_IDS: u64 = 1 << 62;

/// One candidate the app made before the search (`--seed-candidates`): the rewrites learnt from earlier matches (app/mined_rules.py),
/// or a saved C whose repairs the library makes from its judged rows (`expand`).
#[derive(Clone, Debug, serde::Deserialize)]
pub struct Seed {
    pub family: String,
    pub source: String,
    /// The repair pass to run on this seed once it is judged (`Search.repair_relocated_source` moved here from the Python prepass).
    #[serde(default)]
    pub expand: Option<Expand>,
    /// Set on the children of a climbing seed (`Expand::climb`): where they climb from.
    #[serde(skip)]
    pub climb: Option<Climb>,
}

/// A child of a climbing seed: the call that makes its own children, its parent's score, and its siblings' group.
#[derive(Clone, Debug)]
pub struct Climb {
    expand: Expand,
    parent: i64,
    group: u64,
}

/// Lowercase hex SHA-256 of a C (how the app names a source: `Expand::skip`).
fn source_digest(source: &str) -> String {
    use sha2::{Digest, Sha256};
    Sha256::digest(source.as_bytes()).iter().map(|byte| format!("{byte:02x}")).collect()
}

/// A library call made on a judged seed: `call` is a `module.function` of decomp-repair answering `[(family, source)]`, `args` its
/// arguments as JSON values, where the text `$source` is the seed's C and `$rows` its difference rows. Its first `limit` children are
/// judged next, one at a time, before the seeds after it; one that compiles without a score, or has no rows, makes none (the native
/// judge keeps no rows for a C it hands to the app for a link problem, as the Python pass made no repair of a C with problems).
#[derive(Clone, Debug, serde::Deserialize)]
pub struct Expand {
    pub call: String,
    #[serde(default)]
    pub args: Vec<Value>,
    #[serde(default = "Expand::no_limit")]
    pub limit: usize,
    /// Climb as `Search.draft_restart_pass` did: a child that scores below its parent (and not below the saved best, which ends the
    /// phase as always) drops its remaining siblings and is expanded in turn, and `limit` counts the whole chain's children; a child
    /// already made in the chain is not judged again.
    #[serde(default)]
    pub climb: bool,
    /// SHA-256 (hex) of sources never to judge as a child: the C a reviewer still has reported (candidate_quality.reported_source).
    #[serde(default)]
    pub skip: Vec<String>,
    /// Put before each child's family (`draft_restart:` as the Python pass counted its trials).
    #[serde(default)]
    pub prefix: String,
}

impl Expand {
    fn no_limit() -> usize {
        usize::MAX
    }
}

/// What makes an expanding seed's children: the library's answer to `Expand::call` on the seed's C and rows.
pub type Expander = Box<dyn FnMut(&Expand, &str, &[[String; 3]]) -> Vec<(String, String)> + Send>;

/// The learnt rewrites as the search's first phase, judged one at a time in the app's order, exactly as `Search.mined_rule_pass` did
/// in the Python prepass: the first that scores below the saved best ends the phase (the rest were made from the old C), and the
/// engine then starts from it, as the Python search's next passes did from the new saved best. Each is judged under its own family,
/// so its trial is counted where the Python pass counted it; a match is the judge's, confirmed by the app's judge as always.
pub struct SeededEngine {
    seeds: VecDeque<Seed>,
    asked: u64,
    waiting: Option<(u64, Seed)>,
    best: Option<i64>,
    source: Option<String>,
    best_seed: Option<(u64, i64)>,
    inner: Option<Box<dyn SearchEngine>>,
    ready: Option<Box<dyn SearchEngine>>,
    open: Box<dyn FnMut(&str) -> Box<dyn SearchEngine> + Send>,
    matched: bool,
    expander: Option<Expander>,
    /// children a climbing chain may still put in the queue, and the sources it has made
    climb_left: usize,
    climbed: HashSet<u64>,
    groups: u64,
}

impl SeededEngine {
    /// `ready`: the engine already opened on the saved C, used when no seed improves it; `open` makes one on an improved C.
    pub fn new(seeds: Vec<Seed>, best: Option<i64>, ready: Box<dyn SearchEngine>, open: Box<dyn FnMut(&str) -> Box<dyn SearchEngine> + Send>) -> Self {
        SeededEngine { seeds: seeds.into(), asked: 0, waiting: None, best, source: None, best_seed: None, inner: None, ready: Some(ready), open, matched: false, expander: None,
                       climb_left: 0, climbed: HashSet::new(), groups: 0 }
    }

    /// The library call that makes an expanding seed's children; without one an `expand` is ignored (the seed is judged alone).
    pub fn with_expander(mut self, expander: Expander) -> Self {
        self.expander = Some(expander);
        self
    }

    /// Put `source`'s children (the library's answer to `expand` on its rows) at the front of the queue, in the library's order.
    fn expand(&mut self, expand: &Expand, source: &str, score: i64, rows: &[[String; 3]]) {
        let Some(expander) = self.expander.as_mut() else { return };
        let mut children = vec![];
        for (index, (family, child)) in expander(expand, source, rows).into_iter().enumerate() {
            if !expand.climb && index >= expand.limit {
                break; // as `choices[:2]`: a skipped child does not make room for the next
            }
            if !expand.skip.is_empty() && expand.skip.contains(&source_digest(&child)) {
                continue;
            }
            if expand.climb {
                if self.climb_left == 0 {
                    break;
                }
                if !self.climbed.insert(fnv(&child)) {
                    continue;
                }
                self.climb_left -= 1;
            }
            children.push((format!("{}{family}", expand.prefix), child));
        }
        self.groups += 1;
        let climb = expand.climb.then(|| Climb { expand: expand.clone(), parent: score, group: self.groups });
        for (family, child) in children.into_iter().rev() {
            self.seeds.push_front(Seed { family, source: child, expand: None, climb: climb.clone() });
        }
    }

    fn engine(&mut self) -> &mut Box<dyn SearchEngine> {
        if self.inner.is_none() {
            self.inner = Some(match self.source.take() {
                Some(source) => {
                    self.ready = None; // free the unused engine opened on the old saved C immediately
                    (self.open)(&source)
                }
                None => self.ready.take().expect("the engine on the saved C"),
            });
        }
        self.inner.as_mut().unwrap()
    }
}

impl SearchEngine for SeededEngine {
    fn next_batch(&mut self, n: usize) -> Vec<Candidate> {
        if self.matched || n == 0 {
            return vec![];
        }
        if self.inner.is_none() {
            if self.waiting.is_some() {
                return vec![]; // one at a time: the next is judged only if this one did not improve
            }
            if let Some(seed) = self.seeds.pop_front() {
                let id = SEED_IDS + self.asked;
                self.asked += 1;
                self.waiting = Some((id, seed.clone()));
                return vec![Candidate { id, family: seed.family, source: seed.source, parent: None }];
            }
        }
        self.engine().next_batch(n)
    }

    fn report(&mut self, id: u64, score: Option<i64>, matched: bool) {
        self.report_rows(id, score, matched, None);
    }

    fn report_output(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>, output: Option<String>) {
        if id < SEED_IDS {
            if let Some(inner) = self.inner.as_mut() {
                inner.report_output(id, score, matched, rows, output);
            }
            return;
        }
        self.report_rows(id, score, matched, rows);
    }

    fn report_rows(&mut self, id: u64, score: Option<i64>, matched: bool, rows: Option<Vec<[String; 3]>>) {
        if !self.waiting.as_ref().is_some_and(|(asked, _)| *asked == id) {
            // (an engine candidate's id is the hash of its source: 3 in 4 are above SEED_IDS, and a range test dropped their reports,
            // so an engine whose baseline hashed that high never heard it and ended after the first phase)
            if let Some(inner) = self.inner.as_mut() {
                inner.report_rows(id, score, matched, rows);
            }
            return;
        }
        let Some((_, seed)) = self.waiting.take().filter(|(asked, _)| *asked == id) else { return };
        self.matched |= matched;
        if let Some(score) = score {
            if self.best.map_or(true, |best| score < best) {
                self.best = Some(score);
                self.best_seed = Some((id, score));
                self.source = Some(seed.source);
                self.seeds.clear();
                return;
            }
            // as the Python pass: the repairs of a saved C that compiled, made from its rows, judged before the next seeds
            if let (Some(expand), Some(rows)) = (seed.expand.clone(), &rows) {
                if expand.climb {
                    self.climb_left = expand.limit;
                    self.climbed.insert(fnv(&seed.source));
                }
                self.expand(&expand, &seed.source, score, rows);
            } else if let (Some(climb), Some(rows)) = (seed.climb, &rows) {
                // a step up the chain: its siblings were made from the C it beat, so the climb goes on from it alone
                if score < climb.parent {
                    while self.seeds.front().is_some_and(|next| next.climb.as_ref().is_some_and(|c| c.group == climb.group)) {
                        self.seeds.pop_front();
                        self.climb_left += 1;
                    }
                    self.expand(&climb.expand, &seed.source, score, rows);
                }
            }
        }
    }

    fn done(&self) -> bool {
        self.matched || self.inner.as_ref().is_some_and(|inner| inner.done())
    }

    fn best(&self) -> Option<(u64, i64)> {
        self.inner.as_ref().and_then(|inner| inner.best()).or(self.best_seed)
    }

    fn stats(&self) -> Stats {
        let inner = self.inner.as_ref().or(self.ready.as_ref()).map(|inner| inner.stats()).unwrap_or_default();
        Stats { proposed: inner.proposed + self.asked, reported: inner.reported + self.asked - u64::from(self.waiting.is_some()) }
    }

    fn handoff(&self) -> Vec<String> {
        self.inner.as_ref().or(self.ready.as_ref()).map(|inner| inner.handoff()).unwrap_or_default()
    }

    fn best_source(&self) -> Option<String> {
        self.inner.as_ref().and_then(|inner| inner.best_source())
    }
}

pub(crate) fn fnv(text: &str) -> u64 {
    let mut hash = 0xcbf29ce484222325u64;
    for byte in text.bytes() {
        hash ^= u64::from(byte);
        hash = hash.wrapping_mul(0x100000001b3);
    }
    hash
}

struct Rng(u64);

impl Rng {
    fn next(&mut self) -> u64 {
        let mut x = self.0;
        x ^= x << 13;
        x ^= x >> 7;
        x ^= x << 17;
        self.0 = x;
        x
    }
}

/// A statement line inside a body: indented, ends with `;`, opens or closes no block, is no directive.
fn is_statement(line: &str) -> bool {
    let trimmed = line.trim();
    line.starts_with(char::is_whitespace) && trimmed.ends_with(';') && !trimmed.contains(['{', '}']) && !trimmed.starts_with('#')
}

/// The stand-in engine: every adjacent pair of statements swapped, every three in a row rotated; a candidate that scores better
/// than the best so far has its own variants proposed first, the way a beam widens around its leader.
pub struct SwapEngine {
    pending: VecDeque<Candidate>,
    seen: HashSet<u64>,
    sources: HashMap<u64, String>,
    next_id: u64,
    best: Option<(u64, i64)>,
    stats: Stats,
    matched: bool,
    rng: Rng,
    limit: usize,
}

impl SwapEngine {
    pub fn new(config: &Config) -> SwapEngine {
        let mut engine = SwapEngine {
            pending: VecDeque::new(),
            seen: HashSet::new(),
            sources: HashMap::new(),
            next_id: 1,
            best: None,
            stats: Stats::default(),
            matched: false,
            rng: Rng(config.seed.wrapping_mul(0x9E3779B97F4A7C15) | 1),
            limit: (2000.0 * config.width_scale.max(1.0)) as usize,
        };
        engine.seen.insert(fnv(&config.source));
        engine.sources.insert(0, config.source.clone());
        let mut children = engine.variants(0, &config.source);
        // the starting order of the first generation depends on the seed, so two processes with different seeds diverge
        for i in (1..children.len()).rev() {
            let j = (engine.rng.next() % (i as u64 + 1)) as usize;
            children.swap(i, j);
        }
        engine.pending.extend(children);
        engine
    }

    fn variants(&mut self, parent: u64, source: &str) -> Vec<Candidate> {
        let lines: Vec<&str> = source.split('\n').collect();
        let mut out = vec![];
        let mut push = |this: &mut SwapEngine, family: &str, edited: Vec<&str>| {
            let text = edited.join("\n");
            if this.seen.insert(fnv(&text)) {
                let id = this.next_id;
                this.next_id += 1;
                this.stats.proposed += 1;
                this.sources.insert(id, text.clone());
                out.push(Candidate { id, family: family.to_string(), source: text, parent: Some(parent) });
            }
        };
        for i in 0..lines.len().saturating_sub(1) {
            if is_statement(lines[i]) && is_statement(lines[i + 1]) {
                let mut edited = lines.clone();
                edited.swap(i, i + 1);
                push(self, "stub_swap", edited);
            }
        }
        for i in 0..lines.len().saturating_sub(2) {
            if is_statement(lines[i]) && is_statement(lines[i + 1]) && is_statement(lines[i + 2]) {
                let mut edited = lines.clone();
                edited[i..i + 3].rotate_left(1);
                push(self, "stub_rotate", edited);
            }
        }
        out
    }
}

impl SearchEngine for SwapEngine {
    fn next_batch(&mut self, n: usize) -> Vec<Candidate> {
        let take = n.min(self.pending.len());
        self.pending.drain(..take).collect()
    }

    fn report(&mut self, id: u64, score: Option<i64>, matched: bool) {
        self.stats.reported += 1;
        let Some(score) = score else { return };
        if matched {
            self.matched = true;
            self.best = Some((id, 0));
            self.pending.clear();
            return;
        }
        if self.best.map_or(true, |(_, best)| score < best) {
            self.best = Some((id, score));
            if self.sources.len() < self.limit {
                if let Some(source) = self.sources.get(&id).cloned() {
                    let children = self.variants(id, &source);
                    for child in children.into_iter().rev() {
                        self.pending.push_front(child);
                    }
                }
            }
        }
    }

    fn done(&self) -> bool {
        self.matched || self.pending.is_empty()
    }

    fn best(&self) -> Option<(u64, i64)> {
        self.best
    }

    fn stats(&self) -> Stats {
        self.stats.clone()
    }
}

// ---- the judge -----------------------------------------------------------------------------------------------------------

#[derive(Clone, Debug, Default, PartialEq, Eq)]
pub struct Verdict {
    pub score: Option<i64>,
    pub matched: bool,
    /// The judge cannot go on (the function is no longer open, its process ended): the search ends with `error`.
    pub fatal: Option<String>,
}

#[derive(Clone, Debug)]
pub struct JudgeRequest {
    pub source: String,
    pub family: String,
}

pub trait Judge: Send + Sync {
    fn judge(&self, source: &str) -> Verdict;
    /// Preferred batch size for `judge_batch` (`1`: solo judging).
    fn preferred_batch_size(&self) -> usize {
        1
    }
    /// Judge a batch of candidates, returning one `Verdict` per item in the same order.
    fn judge_batch(&self, items: &[JudgeRequest]) -> Vec<Verdict> {
        items.iter().map(|item| self.judge_family(&item.source, &item.family)).collect()
    }
    /// The difference rows (`[marker, target, candidate]` per instruction) of the candidate with this id, taken once, when the judge
    /// computed them: the search engine ranks by what the difference says.
    fn rows_of(&self, _id: u64) -> Option<Vec<[String; 3]>> {
        None
    }
    /// What the candidate with this id linked to (an opaque token, equal for equal code), taken once, when the judge fingerprinted it.
    fn output_of(&self, _id: u64) -> Option<String> {
        None
    }
    /// `judge`, told which repair family proposed the candidate: what the trial is counted under in the project's records.
    fn judge_family(&self, source: &str, _family: &str) -> Verdict {
        self.judge(source)
    }
    /// The native judge's score for a candidate this judge also scored (`app/judge_parity.py` keeps both). No answer is read.
    fn parity(&self, _source: &str, _native: i64, _app: Option<i64>) {}
    /// A batch of the records natively judged candidates leave (`app/deep_records.py` writes them as `Search._score` would have):
    /// `items` and the texts of the `bases` they were measured against. How many were written (0: not written, never an error).
    fn records(&self, _items: &[Value], _bases: &serde_json::Map<String, Value>) -> usize {
        0
    }
    /// End the judge within about `grace`, after the candidate it is judging when that is quick, whatever it is doing otherwise.
    fn stop(&self, _grace: Duration) {}
}

/// A judge that is a child process speaking JSON lines: `{"id","source"}` in, `{"id","score","matched"[,"fatal"]}` out.
/// `{"cmd":"shutdown"}` asks it to end after the request it is on.
pub struct ProcJudge {
    child: Mutex<Option<Child>>,
    io: Mutex<Option<(ChildStdin, BufReader<ChildStdout>)>>,
    next: Mutex<u64>,
}

impl ProcJudge {
    pub fn spawn(argv: &[String]) -> Result<ProcJudge, String> {
        let (program, rest) = argv.split_first().ok_or("--judge-argv is empty")?;
        let mut child = Command::new(program)
            .args(rest)
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::inherit())
            .spawn()
            .map_err(|error| format!("could not start the judge {program}: {error}"))?;
        let stdin = child.stdin.take().ok_or("judge has no stdin")?;
        let stdout = BufReader::new(child.stdout.take().ok_or("judge has no stdout")?);
        Ok(ProcJudge { child: Mutex::new(Some(child)), io: Mutex::new(Some((stdin, stdout))), next: Mutex::new(1) })
    }

    fn ended(&self, why: &str) -> Verdict {
        Verdict { score: None, matched: false, fatal: Some(why.to_string()) }
    }
}

impl ProcJudge {
    fn ask(&self, source: &str, family: Option<&str>) -> Verdict {
        let id = {
            let mut next = self.next.lock().unwrap();
            *next += 1;
            *next - 1
        };
        let mut guard = self.io.lock().unwrap();
        let Some((stdin, stdout)) = guard.as_mut() else { return self.ended("the judge was stopped") };
        let request = match family {
            Some(family) => json!({"id": id, "source": source, "family": family}),
            None => json!({"id": id, "source": source}),
        }
        .to_string();
        if writeln!(stdin, "{request}").and_then(|_| stdin.flush()).is_err() {
            return self.ended("the judge process ended");
        }
        let mut line = String::new();
        loop {
            line.clear();
            match stdout.read_line(&mut line) {
                Ok(0) | Err(_) => return self.ended("the judge process ended"),
                Ok(_) => {}
            }
            let Ok(reply) = serde_json::from_str::<Value>(line.trim()) else { continue }; // a stray line is not a reply
            if reply["id"].as_u64() != Some(id) {
                continue;
            }
            return Verdict {
                score: reply["score"].as_i64(),
                matched: reply["matched"].as_bool().unwrap_or(false),
                fatal: reply["fatal"].as_str().map(str::to_string),
            };
        }
    }

}

impl Judge for ProcJudge {
    fn judge(&self, source: &str) -> Verdict {
        self.ask(source, None)
    }

    fn parity(&self, source: &str, native: i64, app: Option<i64>) {
        let mut guard = self.io.lock().unwrap();
        if let Some((stdin, _)) = guard.as_mut() {
            let note = json!({"cmd": "parity", "source": source, "native": native, "app": app});
            let _ = writeln!(stdin, "{note}").and_then(|_| stdin.flush()); // advisory: a lost note never ends a search
        }
    }

    fn judge_family(&self, source: &str, family: &str) -> Verdict {
        self.ask(source, Some(family))
    }

    fn records(&self, items: &[Value], bases: &serde_json::Map<String, Value>) -> usize {
        if items.is_empty() {
            return 0;
        }
        let mut guard = self.io.lock().unwrap();
        let Some((stdin, stdout)) = guard.as_mut() else { return 0 };
        let request = json!({"cmd": "records", "items": items, "bases": bases}).to_string();
        if writeln!(stdin, "{request}").and_then(|_| stdin.flush()).is_err() {
            return 0;
        }
        let mut line = String::new();
        loop {
            line.clear();
            match stdout.read_line(&mut line) {
                Ok(0) | Err(_) => return 0,
                Ok(_) => {}
            }
            let Ok(reply) = serde_json::from_str::<Value>(line.trim()) else { continue };
            if reply["cmd"].as_str() == Some("records") {
                if let Some(error) = reply["error"].as_str() {
                    eprintln!("deep judge: the records were not written: {error}");
                }
                return reply["written"].as_u64().unwrap_or(0) as usize;
            }
        }
    }

    fn stop(&self, grace: Duration) {
        let started = Instant::now();
        // The candidate in flight finishes (its transaction commits whole) when it is quick: take the pipe when it frees.
        loop {
            if let Ok(mut guard) = self.io.try_lock() {
                if let Some((mut stdin, _)) = guard.take() {
                    let _ = writeln!(stdin, "{}", json!({"cmd": "shutdown"}));
                    let _ = stdin.flush();
                }
                break;
            }
            if started.elapsed() >= grace {
                break;
            }
            thread::sleep(Duration::from_millis(10));
        }
        let mut child = self.child.lock().unwrap();
        if let Some(mut running) = child.take() {
            while started.elapsed() < grace {
                if matches!(running.try_wait(), Ok(Some(_))) {
                    return;
                }
                thread::sleep(Duration::from_millis(10));
            }
            let _ = running.kill();
            let _ = running.wait();
        }
    }
}

/// The app's judge process started when it is first needed, not when the search starts.
///
/// With `--judge rust` the process judges every candidate itself and only a candidate that could be kept (a match, a new best, or one
/// it declines) goes to the app's judge, which writes the attempt, the best and the match. Most deep searches never find one: starting
/// the Python process (it imports the whole engine and opens the project) for each of them is the cost this avoids. The start
/// is the first request, so the first improvement waits for it (a couple of seconds, once); a start that fails answers that request
/// with a fatal verdict, as a judge that ended does.
pub struct LazyJudge {
    argv: Vec<String>,
    started: Mutex<Option<Result<Arc<ProcJudge>, String>>>,
}

impl LazyJudge {
    pub fn new(argv: Vec<String>) -> LazyJudge {
        LazyJudge { argv, started: Mutex::new(None) }
    }

    fn judge_process(&self) -> Result<Arc<ProcJudge>, String> {
        let mut started = self.started.lock().unwrap();
        started.get_or_insert_with(|| ProcJudge::spawn(&self.argv).map(Arc::new)).clone()
    }

    /// Whether the app's judge process was ever started (for the run's summary and the tests).
    pub fn was_started(&self) -> bool {
        matches!(*self.started.lock().unwrap(), Some(Ok(_)))
    }
}

impl Judge for LazyJudge {
    fn judge(&self, source: &str) -> Verdict {
        match self.judge_process() {
            Ok(judge) => judge.judge(source),
            Err(why) => Verdict { score: None, matched: false, fatal: Some(why) },
        }
    }

    fn judge_family(&self, source: &str, family: &str) -> Verdict {
        match self.judge_process() {
            Ok(judge) => judge.judge_family(source, family),
            Err(why) => Verdict { score: None, matched: false, fatal: Some(why) },
        }
    }

    fn records(&self, items: &[Value], bases: &serde_json::Map<String, Value>) -> usize {
        self.judge_process().map_or(0, |judge| judge.records(items, bases))
    }

    fn stop(&self, grace: Duration) {
        // a process that was never started has nothing to stop (and a stop must not start one)
        let running = self.started.lock().unwrap().as_ref().and_then(|started| started.as_ref().ok().cloned());
        if let Some(judge) = running {
            judge.stop(grace);
        }
    }
}

/// A judge with no compiler, for tests and demonstrations: a candidate's score is how many lines differ from a target text, and
/// it matches when they are equal.
pub struct TargetJudge {
    target: Vec<String>,
    delay: Duration,
}

impl TargetJudge {
    pub fn new(target: &str, delay: Duration) -> TargetJudge {
        TargetJudge { target: target.split('\n').map(str::to_string).collect(), delay }
    }
}

impl Judge for TargetJudge {
    fn judge(&self, source: &str) -> Verdict {
        thread::sleep(self.delay);
        let lines: Vec<&str> = source.split('\n').collect();
        let longest = lines.len().max(self.target.len());
        let differing = (0..longest).filter(|i| lines.get(*i).copied() != self.target.get(*i).map(String::as_str)).count();
        Verdict { score: Some(differing as i64 * 10), matched: differing == 0, fatal: None }
    }
}

// ---- the loop ------------------------------------------------------------------------------------------------------------

pub struct Options {
    pub function: String,
    pub function_id: i64,
    pub minutes: f64,
    pub max_variants: u64,
    pub profile: u32,
    pub seed: u64,
    pub starting_best: Option<i64>,
    pub engine_name: &'static str,
    /// `--trial-scope`: misses an earlier run judged in the same inputs are reported without compiling (deep_trials.rs).
    pub trials: Option<Arc<crate::deep_trials::TrialCache>>,
    /// How long after the budget the watchdog ends a search whose loop is stuck in an engine call (after Stop: at most `FORCE_AFTER_STOP`).
    pub force_after: Duration,
    /// `--extend-minutes` and `--extend-variants`: the whole budget the caller was given before its first moves. A verified improvement
    /// earns that budget again from there, as `Search._grant` does in the Python search (deep_permuter.py): the candidates spent reaching
    /// it are added back and the clock restarts, so a search that keeps improving keeps going and one that stalls ends a full budget after
    /// its last improvement. None: no extension (a caller that caps the run owns its budget).
    pub extend: Option<(f64, u64)>,
}

/// `Search._grant`: what a verified improvement does to the budget. `limit` is the candidates this search may dispatch, `deadline_ms`
/// the time it may run (milliseconds since it began); `dispatched` and `elapsed_ms` are what it has used. The candidates and time spent
/// reaching the improvement are added back: the limit becomes `dispatched + base_variants` and the deadline `elapsed + base_minutes`,
/// each never lower than it was. None when that changes nothing (the Python search ignores a gain of under a second).
pub fn grant(limit: u64, deadline_ms: u64, dispatched: u64, elapsed_ms: u64, base_minutes: f64, base_variants: u64) -> Option<(u64, u64)> {
    let new_limit = limit.max(dispatched + base_variants);
    let new_deadline = deadline_ms.max(elapsed_ms + (base_minutes.max(0.0) * 60_000.0) as u64);
    if new_limit == limit && new_deadline <= deadline_ms + 1000 {
        return None;
    }
    Some((new_limit, new_deadline))
}

pub type Out = Arc<Mutex<Box<dyn Write + Send>>>;

fn emit(out: &Out, value: Value) {
    let mut out = out.lock().unwrap();
    let _ = writeln!(out, "{value}");
    let _ = out.flush();
}

/// What the loop has counted, for the watchdog to report when the loop cannot (updated at the top of every iteration).
struct Counters {
    tried: AtomicU64,
    compiled: AtomicU64,
    reused: AtomicU64,
    best: AtomicI64, // i64::MAX: none yet
}

impl Counters {
    fn new(best: Option<i64>) -> Counters {
        Counters { tried: AtomicU64::new(0), compiled: AtomicU64::new(0), reused: AtomicU64::new(0), best: AtomicI64::new(best.unwrap_or(i64::MAX)) }
    }

    fn sync(&self, tried: u64, compiled: u64, reused: u64, best: Option<i64>) {
        self.tried.store(tried, Ordering::Relaxed);
        self.compiled.store(compiled, Ordering::Relaxed);
        self.reused.store(reused, Ordering::Relaxed);
        self.best.store(best.unwrap_or(i64::MAX), Ordering::Relaxed);
    }

    fn read(&self) -> (u64, u64, u64, Option<i64>) {
        let best = self.best.load(Ordering::Relaxed);
        (self.tried.load(Ordering::Relaxed), self.compiled.load(Ordering::Relaxed), self.reused.load(Ordering::Relaxed),
         if best == i64::MAX { None } else { Some(best) })
    }
}

struct Watch {
    started: Instant,
    /// The budget's end in milliseconds since `started`: the loop moves it when an improvement earns the budget again.
    deadline_ms: Arc<AtomicU64>,
    force_after: Duration,
    stop: Arc<AtomicBool>,
    finished: Arc<AtomicBool>,
    ending: Arc<AtomicBool>,
    counters: Arc<Counters>,
    judges: Vec<Arc<dyn Judge>>,
    trials: Option<Arc<crate::deep_trials::TrialCache>>,
    out: Out,
}

/// Ends a search whose loop is stuck inside an engine (or judge-stop) call: past the budget, or after Stop, it stops the judges, says
/// `done` itself (once: `finished` is claimed by whoever writes it) and, in the process entry, ends the process. The loop checks the
/// budget and Stop only between calls, so one slow `next_batch` used to outlast both.
fn watchdog(watch: Watch) {
    thread::spawn(move || {
        let mut stop_seen: Option<Instant> = None;
        loop {
            thread::sleep(TICK);
            if watch.finished.load(Ordering::SeqCst) {
                return;
            }
            let now = Instant::now();
            if watch.stop.load(Ordering::Relaxed) {
                stop_seen.get_or_insert(now);
            }
            let over_stop = stop_seen.map_or(false, |at| now >= at + watch.force_after.min(FORCE_AFTER_STOP));
            let over_budget = now >= watch.started + Duration::from_millis(watch.deadline_ms.load(Ordering::Relaxed)) + watch.force_after;
            if !(over_stop || over_budget) {
                continue;
            }
            if watch.finished.compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst).is_err() {
                return;
            }
            watch.ending.store(true, Ordering::Relaxed);
            if let Some(trials) = &watch.trials {
                trials.flush();
            }
            let stoppers: Vec<_> = watch.judges.iter().map(|judge| {
                let judge = Arc::clone(judge);
                thread::spawn(move || judge.stop(STOP_GRACE))
            }).collect();
            for stopper in stoppers {
                let _ = stopper.join();
            }
            let (tried, compiled, reused, best) = watch.counters.read();
            let reason = if over_stop { "stopped" } else { "budget" };
            emit(&watch.out, json!({"type": "done", "reason": reason, "tried": tried, "compiled": compiled, "reused": reused, "best": best,
                                    "message": "the search engine was still working out candidates when the search had to end; the search was ended without \
                                                waiting for it (what it had verified is saved)", "proposed": 0, "handoff": []}));
            if EXIT_WHEN_STUCK.load(Ordering::Relaxed) {
                std::process::exit(0);
            }
            return;
        }
    });
}

pub struct Outcome {
    pub reason: &'static str,
    pub tried: u64,
    pub compiled: u64,
    /// Tried from the durable cache, without compiling (counted in `tried`, not in `compiled`).
    pub reused: u64,
    pub best: Option<i64>,
    pub message: String,
}

/// Run the search: dispatch the engine's candidates to the judges (one in flight per judge, plus one queued), feed the verdicts
/// back, until a match, the budget, an exhausted engine, a stop or a fatal judge. Always emits `done` last.
pub fn search(engine: &mut dyn SearchEngine, judges: Vec<Arc<dyn Judge>>, options: &Options, stop: &Arc<AtomicBool>, out: &Out) -> Outcome {
    let started = Instant::now();
    let deadline_ms = Arc::new(AtomicU64::new((options.minutes.max(0.0) * 60_000.0) as u64));
    let limit = std::cell::Cell::new(options.max_variants); // the candidates this search may dispatch: an improvement can raise it
    let extensions = std::cell::Cell::new(0u64);
    let batch_size = judges.first().map_or(1, |j| j.preferred_batch_size()).max(1);
    let (task_tx, task_rx) = mpsc::channel::<Vec<Candidate>>();
    let task_rx = Arc::new(Mutex::new(task_rx));
    let (result_tx, result_rx) = mpsc::channel::<(Candidate, Verdict)>();
    let ending = Arc::new(AtomicBool::new(false));
    for judge in &judges {
        let (judge, tasks, results, ending) = (Arc::clone(judge), Arc::clone(&task_rx), result_tx.clone(), Arc::clone(&ending));
        thread::spawn(move || loop {
            if ending.load(Ordering::Relaxed) {
                break;
            }
            let task = tasks.lock().unwrap().recv_timeout(TICK);
            match task {
                Ok(candidates) => {
                    let verdicts = if candidates.len() == 1 {
                        vec![judge.judge_family(&candidates[0].source, &candidates[0].family)]
                    } else {
                        let reqs: Vec<JudgeRequest> = candidates
                            .iter()
                            .map(|c| JudgeRequest { source: c.source.clone(), family: c.family.clone() })
                            .collect();
                        judge.judge_batch(&reqs)
                    };
                    for (candidate, verdict) in candidates.into_iter().zip(verdicts) {
                        if results.send((candidate, verdict)).is_err() {
                            break;
                        }
                    }
                }
                Err(RecvTimeoutError::Timeout) => {}
                Err(RecvTimeoutError::Disconnected) => break,
            }
        });
    }
    drop(result_tx);
    let finished = Arc::new(AtomicBool::new(false)); // whoever sets it writes `done`: the loop's end below, or the watchdog
    let counters = Arc::new(Counters::new(options.starting_best));
    watchdog(Watch { started, deadline_ms: Arc::clone(&deadline_ms), force_after: options.force_after, stop: Arc::clone(stop), finished: Arc::clone(&finished), ending: Arc::clone(&ending),
                     counters: Arc::clone(&counters), judges: judges.clone(), trials: options.trials.clone(), out: Arc::clone(out) });

    let capacity = judges.len() * batch_size * 2;
    let (mut inflight, mut dispatched, mut tried, mut compiled, mut reused) = (0usize, 0u64, 0u64, 0u64, 0u64);
    let mut best = options.starting_best;
    let mut family = String::new();
    let mut last_progress = Instant::now();
    #[allow(unused_assignments)] // every way out of the loop sets the reason; this one only types it
    let (mut reason, mut message) = ("exhausted", String::new());
    let mut dead = 0usize;

    // `limit` and `budget_s` are what the search may use now (an improvement raises them: see `grant`), so the app's card and its own
    // deadline follow the extension instead of showing the budget it started with.
    let progress = |tried: u64, compiled: u64, reused: u64, best: Option<i64>, family: &str| {
        emit(out, json!({"type": "progress", "tried": tried, "compiled": compiled, "reused": reused, "best": best,
                         "elapsed": (started.elapsed().as_secs_f64() * 10.0).round() / 10.0, "family": family,
                         "limit": limit.get(), "budget_s": deadline_ms.load(Ordering::Relaxed) as f64 / 1000.0,
                         "extensions": extensions.get()}));
    };

    'search: loop {
        counters.sync(tried, compiled, reused, best);
        if stop.load(Ordering::Relaxed) {
            reason = "stopped";
            break;
        }
        if started.elapsed() >= Duration::from_millis(deadline_ms.load(Ordering::Relaxed)) {
            reason = "budget";
            break;
        }
        let mut pending_send = Vec::with_capacity(batch_size);
        while inflight < capacity && dispatched < limit.get() && !engine.done() {
            let want = (capacity - inflight).min((limit.get() - dispatched) as usize);
            let batch = engine.next_batch(want);
            if batch.is_empty() {
                break;
            }
            for candidate in batch {
                // A miss judged before in the same inputs, no better than the best so far: the engine hears its score without a
                // compile. It does not count against the variant budget, so a run after the first look searches further.
                if let Some(hit) = options.trials.as_ref().and_then(|trials| trials.lookup(&candidate.source)) {
                    if best.map_or(true, |current| hit.score >= current) {
                        tried += 1;
                        reused += 1;
                        family = candidate.family.clone();
                        engine.report_rows(candidate.id, Some(hit.score), false, hit.rows);
                        continue;
                    }
                }
                inflight += 1;
                dispatched += 1;
                pending_send.push(candidate);
                if pending_send.len() >= batch_size {
                    let _ = task_tx.send(std::mem::replace(&mut pending_send, Vec::with_capacity(batch_size)));
                }
            }
        }
        if !pending_send.is_empty() {
            let _ = task_tx.send(pending_send);
        }
        if inflight == 0 {
            reason = if dispatched >= limit.get() { "budget" } else { "exhausted" };
            break;
        }
        let first = match result_rx.recv_timeout(TICK) {
            Ok(item) => Some(item),
            Err(RecvTimeoutError::Timeout) => None,
            Err(RecvTimeoutError::Disconnected) => {
                reason = "error";
                message = "every judge ended".into();
                break;
            }
        };
        let mut next_item = first;
        while let Some((candidate, verdict)) = next_item.take() {
            inflight -= 1;
            tried += 1;
            if let Some(why) = verdict.fatal {
                dead += 1;
                if dead >= judges.len() || !why.contains("ended") {
                    reason = "error";
                    message = why;
                    break 'search;
                }
                engine.report(candidate.id, None, false); // the engine waits for every candidate it handed out
                next_item = result_rx.try_recv().ok();
                continue; // one judge process ended: the others go on
            }
            if verdict.score.is_some() {
                compiled += 1;
            }
            // the native judge keeps rows under the source's hash, which is an engine candidate's id; a seed's id is its own
            let key = if candidate.id >= SEED_IDS { fnv(&candidate.source) } else { candidate.id };
            let rows = judges.iter().find_map(|judge| judge.rows_of(key));
            let output = judges.iter().find_map(|judge| judge.output_of(key));
            if let Some(trials) = &options.trials {
                trials.record(&candidate.source, verdict.score, verdict.matched);
            }
            engine.report_output(candidate.id, verdict.score, verdict.matched, rows, output);
            family = candidate.family.clone();
            if verdict.matched {
                best = Some(0);
                emit(out, json!({"type": "match", "source": candidate.source, "family": candidate.family}));
                reason = "match";
                break 'search;
            }
            if let Some(score) = verdict.score {
                if best.map_or(true, |current| score < current) {
                    let before = best;
                    best = Some(score);
                    // A verified improvement earns the budget again (`Search._grant`). Not the first score of a function that had none
                    // (that is the baseline being measured), and not a 0 (that is a match, which ends the search).
                    if let (Some((minutes, variants)), Some(_), true) = (options.extend, before, score != 0) {
                        let elapsed = started.elapsed().as_millis() as u64;
                        if let Some((new_limit, new_deadline)) = grant(limit.get(), deadline_ms.load(Ordering::Relaxed), dispatched, elapsed, minutes, variants) {
                            limit.set(new_limit);
                            deadline_ms.store(new_deadline, Ordering::Relaxed);
                            extensions.set(extensions.get() + 1);
                            emit(out, json!({"type": "extended", "extensions": extensions.get(), "best": score, "limit": new_limit,
                                             "extra_variants": new_limit.saturating_sub(options.max_variants),
                                             "budget_s": new_deadline as f64 / 1000.0, "added_s": (new_deadline.saturating_sub(elapsed)) as f64 / 1000.0}));
                        }
                    }
                    progress(tried, compiled, reused, best, &family);
                    last_progress = Instant::now();
                }
            }
            if !stop.load(Ordering::Relaxed) {
                next_item = result_rx.try_recv().ok();
            }
        }
        if last_progress.elapsed() >= PROGRESS_EVERY {
            progress(tried, compiled, reused, best, &family);
            last_progress = Instant::now();
        }
    }
    ending.store(true, Ordering::Relaxed);
    drop(task_tx);
    if let Some(trials) = &options.trials {
        trials.flush();
    }
    // Judges end together, so the stop costs one grace period however many there are.
    let stoppers: Vec<_> = judges.iter().map(|judge| {
        let judge = Arc::clone(judge);
        thread::spawn(move || judge.stop(STOP_GRACE))
    }).collect();
    for stopper in stoppers {
        let _ = stopper.join();
    }
    let handoff = if reason == "match" { vec![] } else { engine.handoff() };
    let mut message = message;
    if !handoff.is_empty() && message.is_empty() {
        message = format!("hand-off: {} still to run on the best source (they need a C parser)", handoff.join(", "));
    }
    let outcome = Outcome { reason, tried, compiled, reused, best, message };
    if finished.compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst).is_ok() {
        emit(out, json!({"type": "done", "reason": outcome.reason, "tried": outcome.tried, "compiled": outcome.compiled, "reused": outcome.reused,
                         "best": outcome.best, "message": outcome.message, "proposed": engine.stats().proposed, "handoff": handoff,
                         "extensions": extensions.get(), "extra_variants": limit.get().saturating_sub(options.max_variants),
                         "budget_s": deadline_ms.load(Ordering::Relaxed) as f64 / 1000.0}));
    }
    outcome
}

// ---- the process ---------------------------------------------------------------------------------------------------------

struct Args {
    project_db: String,
    function: String,
    minutes: f64,
    max_variants: u64,
    profile: u32,
    seed: u64,
    workers: usize,
    judge_argv: Option<Vec<String>>,
    judge_target: Option<String>,
    judge_delay_ms: u64,
    engine_lib: Option<String>,
    engine_config: Option<Value>,
    shard: Option<(u64, u64)>,
    /// `rust`: the native judge (deep_judge.rs), planned by `--judge-plan`, with `--judge-argv` as the app's judge for what could be kept.
    judge: Option<String>,
    judge_plan: Option<String>,
    /// `--search-profile all_repairs`: the library's every-known-repair pass (the app's "all repairs" mode). Needs `--engine-lib`.
    search_profile: Option<String>,
    /// `experiment_evidence.build_scope`, computed by the app once: with it the records are written here instead of by the app's judge.
    records_scope: Option<String>,
    /// `agent_tokens.target_scope` of the saved C, computed by the app: with it the search reads and writes `reuse_trials` (deep_trials.rs).
    trial_scope: Option<String>,
    /// A JSON file of `[{"family","source"}]` the app made before the search (the learnt rewrites): judged first (`SeededEngine`).
    seed_candidates: Option<String>,
    /// A file holding the function's current definition: a project-mode function keeps its saved C in the project's source file, not
    /// in the database's `best_source` (`app/rust_permuter.py` writes it).
    draft_source: Option<String>,
    /// `--rank-immediates`: the target's LUI/ORI constants; with them each batch is ranked as the Python search's
    /// `rank_candidates` order ranked it (deep_rank.rs).
    rank_immediates: Option<Vec<u32>>,
    /// `--extend-minutes` / `--extend-variants`: the whole budget the caller was given before its first moves; with both, a verified
    /// improvement earns it again (`grant`). Absent: the budget never grows.
    extend: Option<(f64, u64)>,
    /// `--improvement-agent N`: `agents.id` for `permuter-<id>` when committing non-matching improvements directly from Rust.
    improvement_agent: Option<i64>,
}

fn parse(args: &[String]) -> Result<Args, String> {
    let mut found: HashMap<&str, &str> = HashMap::new();
    let mut i = 0;
    while i < args.len() {
        let key = args[i].strip_prefix("--").ok_or_else(|| format!("unexpected argument {}", args[i]))?;
        let value = args.get(i + 1).ok_or_else(|| format!("--{key} needs a value"))?;
        found.insert(key, value.as_str());
        i += 2;
    }
    let need = |key: &str| found.get(key).copied().ok_or_else(|| format!("--{key} is required"));
    let number = |key: &str, default: f64| -> Result<f64, String> {
        found.get(key).map_or(Ok(default), |text| text.parse::<f64>().map_err(|_| format!("--{key} is not a number: {text}")))
    };
    let cores = thread::available_parallelism().map_or(1, usize::from);
    let judge_argv = match found.get("judge-argv") {
        Some(text) => Some(serde_json::from_str::<Vec<String>>(text).map_err(|error| format!("--judge-argv is not a JSON array of strings: {error}"))?),
        None => None,
    };
    let minutes = number("minutes", 5.0)?;
    let max_variants = number("max-variants", 1000.0)?;
    if !(minutes > 0.0) || max_variants < 1.0 {
        return Err("--minutes and --max-variants must be positive".into());
    }
    Ok(Args {
        project_db: need("project-db")?.to_string(),
        function: need("function")?.to_string(),
        minutes,
        max_variants: max_variants as u64,
        profile: number("profile", 1.0)? as u32,
        seed: number("seed", 1.0)? as u64,
        workers: (number("workers", cores.min(4) as f64)? as usize).max(1),
        judge_argv,
        judge_target: found.get("judge-target").map(|text| text.to_string()),
        judge_delay_ms: number("judge-delay-ms", 0.0)? as u64,
        engine_lib: found.get("engine-lib").map(|text| text.to_string()).filter(|text| !text.is_empty()),
        engine_config: match found.get("engine-config") {
            Some(text) => Some(serde_json::from_str::<Value>(text).ok().filter(Value::is_object).ok_or("--engine-config is not a JSON object")?),
            None => None,
        },
        shard: match found.get("shard") {
            Some(text) => Some(text.split_once('/').and_then(|(i, n)| Some((i.parse::<u64>().ok()?, n.parse::<u64>().ok()?))).filter(|(i, n)| *n > 0 && i < n)
                .ok_or("--shard is INDEX/COUNT, with INDEX below COUNT")?),
            None => None,
        },
        judge: found.get("judge").map(|text| text.to_string()),
        judge_plan: found.get("judge-plan").map(|text| text.to_string()),
        search_profile: match found.get("search-profile").copied() {
            None | Some("default") => None,
            Some("all_repairs") => Some("all_repairs".to_string()),
            Some(other) => return Err(format!("unknown --search-profile {other} (default or all_repairs)")),
        },
        records_scope: found.get("records-scope").map(|text| text.to_string()).filter(|text| !text.is_empty()),
        trial_scope: found.get("trial-scope").map(|text| text.to_string()).filter(|text| !text.is_empty()),
        seed_candidates: found.get("seed-candidates").map(|text| text.to_string()).filter(|text| !text.is_empty()),
        draft_source: found.get("draft-source").map(|text| text.to_string()).filter(|text| !text.is_empty()),
        rank_immediates: match found.get("rank-immediates") {
            Some(text) => Some(crate::deep_rank::parse(text)?),
            None => None,
        },
        extend: match (found.get("extend-minutes"), found.get("extend-variants")) {
            (Some(minutes), Some(variants)) => {
                let minutes = minutes.parse::<f64>().ok().filter(|m| *m > 0.0).ok_or("--extend-minutes is not a positive number")?;
                let variants = variants.parse::<u64>().ok().filter(|v| *v > 0).ok_or("--extend-variants is not a positive whole number")?;
                Some((minutes, variants))
            }
            (None, None) => None,
            _ => return Err("--extend-minutes and --extend-variants go together".into()),
        },
        improvement_agent: match found.get("improvement-agent") {
            Some(text) => Some(text.parse::<i64>().map_err(|_| format!("--improvement-agent is not an integer: {text}"))?),
            None => None,
        },
    })
}

struct FunctionRow {
    id: i64,
    name: String,
    status: String,
    best_score: Option<i64>,
    best_source: Option<String>,
}

/// A stored text column: plain text, or zlib-compressed bytes.
/// A text column as stored: plain text, a 32-byte SHA-256 key into text_payloads (large_text_storage.py: every draft of 512 bytes or
/// more, so most saved C), or an older zlib blob. Reading the key as zlib failed, so such functions had "no draft to search from" and
/// the app searched them in Python.
fn text_of(db: &Connection, value: rusqlite::types::ValueRef) -> Option<String> {
    use rusqlite::types::ValueRef;
    use std::io::Read;
    if let Some(text) = crate::native::stored_text(db, value).flatten() {
        return Some(text);
    }
    match value {
        ValueRef::Blob(bytes) => {
            let mut text = String::new();
            flate2::read::ZlibDecoder::new(bytes).read_to_string(&mut text).ok()?;
            Some(text)
        }
        _ => None,
    }
}

fn load_function(path: &str, which: &str) -> Result<FunctionRow, String> {
    let db = Connection::open_with_flags(path, OpenFlags::SQLITE_OPEN_READ_ONLY | OpenFlags::SQLITE_OPEN_NO_MUTEX)
        .map_err(|error| format!("cannot open the project database {path}: {error}"))?;
    let _ = db.busy_timeout(Duration::from_secs(5));
    let (clause, by_id) = match which.parse::<i64>() {
        Ok(id) => ("id=?1", Some(id)),
        Err(_) => ("name=?1", None),
    };
    let sql = format!("SELECT id,name,status,best_score,best_source FROM functions WHERE {clause}");
    let read = |row: &rusqlite::Row| -> rusqlite::Result<FunctionRow> {
        Ok(FunctionRow {
            id: row.get(0)?,
            name: row.get(1)?,
            status: row.get(2)?,
            best_score: row.get(3)?,
            best_source: text_of(&db, row.get_ref(4)?),
        })
    };
    let found = match by_id {
        Some(id) => db.query_row(&sql, [id], read),
        None => db.query_row(&sql, [which], read),
    };
    found.map_err(|error| format!("function {which} was not found in {path}: {error}"))
}

/// `deep_permuter.escalation`: a function that came back stalled gets a wider search.
fn escalation(stalled: i64) -> f64 {
    1.0 + STALL_STEP * stalled.clamp(0, STALL_MAX) as f64
}

fn stdin_stop(stop: &Arc<AtomicBool>) {
    let stop = Arc::clone(stop);
    thread::spawn(move || {
        for line in std::io::stdin().lock().lines() {
            let Ok(line) = line else { break };
            if serde_json::from_str::<Value>(line.trim()).ok().and_then(|value| value["cmd"].as_str().map(str::to_string)).as_deref() == Some("stop") {
                break;
            }
        }
        stop.store(true, Ordering::Relaxed); // a stop, or the supervisor went away
    });
}

pub fn serve(args: &[String]) -> i32 {
    let out: Out = Arc::new(Mutex::new(Box::new(std::io::stdout())));
    let stop = Arc::new(AtomicBool::new(false));
    stdin_stop(&stop);
    EXIT_WHEN_STUCK.store(true, Ordering::Relaxed); // this process searches one function: a stuck engine call ends it
    // DECOMP_REPAIR_ENGINE_LIB is the process's default for --engine-lib (read here, not in `parse`, so a test's arguments decide alone)
    let mut args = args.to_vec();
    if !args.iter().any(|a| a == "--engine-lib") {
        if let Some(path) = std::env::var("DECOMP_REPAIR_ENGINE_LIB").ok().filter(|text| !text.is_empty()) {
            args.extend(["--engine-lib".to_string(), path]);
        }
    }
    run(&args, &out, &stop)
}

fn native_improvements_enabled() -> bool {
    std::env::var("DECOMP_RUST_NATIVE_IMPROVEMENTS")
        .map(|value| !matches!(value.trim().to_ascii_lowercase().as_str(), "0" | "off" | "false" | "no"))
        .unwrap_or(true)
}

/// `--judge rust`: one shared native judge (compile, link, score here) with the app's judge behind it for what could be kept.
fn native_judges(args: &Args, argv: Option<&[String]>, host_judge: Option<Arc<dyn Judge>>, function: &FunctionRow, out: &Out) -> Result<Vec<Arc<dyn Judge>>, String> {
    let recorder: Arc<dyn Judge> = match host_judge {
        Some(judge) => judge,
        None => {
            let argv = argv.ok_or("--judge rust needs --judge-argv too: the app's judge records what could be kept")?;
            Arc::new(LazyJudge::new(argv.to_vec())) // started by the first candidate that could be kept
        }
    };
    let path = args.judge_plan.as_deref().ok_or("--judge rust needs --judge-plan <file>")?;
    let plan = crate::deep_judge::Plan::load(std::path::Path::new(path))?;
    let rom_native = plan.objdiff.is_none() && matches!(plan.processor.as_str(), "mips" | "arm");
    let (link, score_link, batch_link) = crate::deep_judge::Shared::rom_linkers_with_score(&plan)?;
    let shared = crate::deep_judge::Shared::new_full(plan, link, score_link, batch_link, recorder, function.best_score);
    if std::env::var("DECOMP_DEEP_JUDGE_RECORDS").map_or(true, |value| value != "off") {
        if let Some(base) = function.best_source.as_deref().filter(|text| !text.trim().is_empty()) {
            shared.keep_records(base);
            if let Some(scope) = &args.records_scope {
                // written here, in the project's own database, with the app's writer lock (deep_records.rs)
                match shared.write_records_natively(std::path::Path::new(&args.project_db), function.id, scope) {
                    Ok(()) => {
                        if rom_native && args.improvement_agent.is_some() && native_improvements_enabled() {
                            let emit_out = Arc::clone(out);
                            let fid = function.id;
                            shared.enable_native_improvements(
                                args.improvement_agent,
                                None,
                                Some(Arc::new(move |score: i64, family: &str| {
                                    emit(&emit_out, json!({"type": "improved", "function_id": fid, "score": score, "family": family}));
                                })),
                            );
                        }
                    }
                    Err(error) => {
                        eprintln!("deep judge: records go through the app's judge instead: {error}");
                    }
                }
            }
        }
    }
    Ok((0..args.workers).map(|_| Arc::new(crate::deep_judge::NativeJudge(Arc::clone(&shared))) as Arc<dyn Judge>).collect())
}

/// What `deep-permute --help` prints. The app's supervisor (app/rust_permuter.py) runs it to learn that this gateway can search.
const USAGE: &str = "usage: decomp-mcp-gateway deep-permute --project-db <project .sqlite3> --function <id|name> --minutes <f> --max-variants <n> --profile <n> [--seed N] [--workers N] [--search-profile default|all_repairs] [--extend-minutes F --extend-variants N] [--seed-candidates <JSON file of {family, source, expand?}> (expand: {call, args, limit, climb?, skip?, prefix?})] [--rank-immediates <0x..,0x..>] [--draft-source <file: the function's current definition, for a project-mode function>] (--judge-argv '<JSON array>' [--judge rust --judge-plan <file> [--records-scope <hash>] [--improvement-agent N] [--trial-scope <hash>]] | --judge-target <file> [--judge-delay-ms N])\njudge plans: mips, arm, objdiff";

pub fn run(args: &[String], out: &Out, stop: &Arc<AtomicBool>) -> i32 {
    run_with_judge(args, out, stop, None)
}

pub fn run_with_judge(args: &[String], out: &Out, stop: &Arc<AtomicBool>, host_judge: Option<Arc<dyn Judge>>) -> i32 {
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return 0;
    }
    let fail = |message: String| -> i32 {
        emit(out, json!({"type": "done", "reason": "error", "tried": 0, "compiled": 0, "best": Value::Null, "message": message}));
        1
    };
    let args = match parse(args) {
        Ok(args) => args,
        Err(message) => return fail(message),
    };
    let function = match load_function(&args.project_db, &args.function) {
        Ok(function) => function,
        Err(message) => return fail(message),
    };
    if function.status != "open" {
        return fail(format!("{} is {}, not open: a deep search only runs on an open function", function.name, function.status));
    }
    let given = match &args.draft_source {
        None => None,
        Some(path) => match std::fs::read_to_string(path) {
            Ok(text) => Some(text),
            Err(error) => return fail(format!("cannot read --draft-source {path}: {error}")),
        },
    };
    let Some(source) = given.or_else(|| function.best_source.clone()).filter(|text| !text.trim().is_empty()) else {
        return fail(format!("{} has no draft to search from", function.name));
    };
    let judges: Result<Vec<Arc<dyn Judge>>, String> = match (&args.judge_argv, &args.judge_target, host_judge) {
        (argv, _, host) if args.judge.as_deref() == Some("rust") => native_judges(&args, argv.as_deref(), host, &function, out),
        (_, Some(path), _) => std::fs::read_to_string(path)
            .map(|target| (0..args.workers).map(|_| Arc::new(TargetJudge::new(&target, Duration::from_millis(args.judge_delay_ms))) as Arc<dyn Judge>).collect())
            .map_err(|error| format!("cannot read --judge-target {path}: {error}")),
        (_, None, Some(host)) => Ok((0..args.workers).map(|_| Arc::clone(&host)).collect()),
        (Some(argv), None, None) => (0..args.workers).map(|_| ProcJudge::spawn(argv).map(|judge| Arc::new(judge) as Arc<dyn Judge>)).collect(),
        (None, None, None) => Err("a judge is required: --judge-argv '<JSON array>' (the app's is app/deep_judge_worker.py)".into()),
    };
    let judges = match judges {
        Ok(judges) => judges,
        Err(message) => return fail(message),
    };
    let stalled = crate::deep_frontier::stalled_passes(&args.project_db, function.id);
    let config = Config { source, name: function.name.clone(), seed: args.seed, width_scale: escalation(stalled) };
    // The library's search engine when the app gave one that loads (--engine-lib); otherwise the stand-in, with the reason said.
    let seeds: Vec<Seed> = match &args.seed_candidates {
        None => vec![],
        Some(path) => match std::fs::read_to_string(path).map_err(|error| error.to_string()).and_then(|text| serde_json::from_str(&text).map_err(|error| error.to_string())) {
            Ok(seeds) => seeds,
            Err(why) => return fail(format!("cannot read --seed-candidates {path}: {why}")),
        },
    };
    let batch_size = judges.first().map_or(1, |j| j.preferred_batch_size()).max(1);
    let wanted = args.engine_lib.as_ref().map(|_| crate::deep_engine::EngineOptions {
        max_candidates: args.max_variants,
        minutes_hint: args.minutes,
        stalled_passes: stalled,
        shard: args.shard,
        window: judges.len() * batch_size * 2, // the dispatcher's capacity (see `search`)
        context: args.engine_config.clone(),
        profile: args.search_profile.clone(),
    });
    let (engine, engine_name, engine_fallback): (Box<dyn SearchEngine>, &'static str, Option<String>) = match (&args.engine_lib, &wanted) {
        (Some(library), Some(wanted)) => match crate::deep_engine::RustEngine::open(library, &config, wanted) {
            Ok(engine) => (Box::new(engine), "rust-search", None),
            Err(why) => (Box::new(SwapEngine::new(&config)), "swap-stub", Some(why)),
        },
        _ => (Box::new(SwapEngine::new(&config)), "swap-stub", None),
    };
    // the CPU constant ranking wraps each engine, the one opened on an improved C too, so a batch is ranked against its own root
    let ranking = args.rank_immediates.clone();
    let rank = move |engine: Box<dyn SearchEngine>, source: &str| -> Box<dyn SearchEngine> {
        match &ranking {
            Some(target) => Box::new(crate::deep_rank::RankedEngine::new(engine, source, target)),
            None => engine,
        }
    };
    let engine = rank(engine, &config.source);
    let mut engine: Box<dyn SearchEngine> = if seeds.is_empty() {
        engine
    } else {
        // the engine on a C a learnt rewrite improved: the same engine as on the saved C, opened on the new one
        let (library, base) = (args.engine_lib.clone().filter(|_| engine_name == "rust-search"), config.clone());
        let open = move |source: &str| -> Box<dyn SearchEngine> {
            let config = Config { source: source.to_string(), ..base.clone() };
            let engine: Box<dyn SearchEngine> = match (&library, &wanted) {
                (Some(library), Some(wanted)) => match crate::deep_engine::RustEngine::open(library, &config, wanted) {
                    Ok(engine) => Box::new(engine),
                    Err(_) => Box::new(SwapEngine::new(&config)),
                },
                _ => Box::new(SwapEngine::new(&config)),
            };
            rank(engine, source)
        };
        let seeded = SeededEngine::new(seeds, function.best_score, engine, Box::new(open));
        match args.engine_lib.clone() {
            // an expanding seed's repairs come from the library the engine loads, whether or not its search engine opened
            Some(library) => Box::new(seeded.with_expander(Box::new(move |expand: &Expand, source: &str, rows: &[[String; 3]]| {
                let rows = Value::Array(rows.iter().map(|row| json!([row[0], row[1], row[2]])).collect());
                let args: Vec<Value> = expand.args.iter().map(|arg| match arg.as_str() {
                    Some("$source") => Value::String(source.to_string()),
                    Some("$rows") => rows.clone(),
                    _ => arg.clone(),
                }).collect();
                crate::deep_engine::dispatch(&library, &expand.call, &args).map(|answer| crate::deep_engine::pairs(&answer)).unwrap_or_default()
            }))),
            None => Box::new(seeded),
        }
    };
    // The stand-in only swaps statements: it is no "every known repair" pass, so that pass fails here and the app runs it in Python.
    if args.search_profile.is_some() && engine_name != "rust-search" {
        let why = engine_fallback.unwrap_or_else(|| "no --engine-lib was given".to_string());
        return fail(format!("--search-profile {} needs the library's search engine: {why}", args.search_profile.as_deref().unwrap_or("")));
    }
    let options = Options {
        function: function.name.clone(),
        function_id: function.id,
        minutes: args.minutes,
        max_variants: args.max_variants,
        profile: args.profile,
        seed: args.seed,
        starting_best: function.best_score,
        engine_name,
        // only beside the native judge: its scores are the ones written, and the app's judge keeps its own memory
        trials: args.trial_scope.as_ref().filter(|_| args.judge.as_deref() == Some("rust"))
            .map(|scope| Arc::new(crate::deep_trials::TrialCache::new(std::path::Path::new(&args.project_db), function.id, scope))),
        force_after: FORCE_AFTER_BUDGET,
        extend: args.extend,
    };
    emit(out, json!({"type": "start", "function": options.function, "function_id": options.function_id, "name": config.name, "best": options.starting_best,
                     "workers": judges.len(), "minutes": options.minutes, "max_variants": options.max_variants, "extends": options.extend.is_some(),
                     "profile": options.profile, "seed": options.seed, "engine": options.engine_name,
                     "stalled_passes": stalled, "width_scale": config.width_scale, "engine_fallback": engine_fallback,
                     "ranked_immediates": args.rank_immediates.as_ref().map(Vec::len)}));
    let outcome = search(&mut *engine, judges, &options, stop, out);
    if outcome.reason == "error" { 1 } else { 0 }
}

#[cfg(test)]
mod tests {
    use super::*;

    const BASE: &str = "int f(int a) {\n    int x;\n    x = a + 1;\n    g(x);\n    h(a);\n    return x;\n}";
    const TARGET: &str = "int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    h(a);\n    return x;\n}";

    fn config(seed: u64) -> Config {
        Config { source: BASE.to_string(), name: "f".into(), seed, width_scale: 1.0 }
    }

    fn capture() -> (Out, Arc<Mutex<Vec<u8>>>) {
        struct Sink(Arc<Mutex<Vec<u8>>>);
        impl Write for Sink {
            fn write(&mut self, bytes: &[u8]) -> std::io::Result<usize> {
                self.0.lock().unwrap().extend_from_slice(bytes);
                Ok(bytes.len())
            }
            fn flush(&mut self) -> std::io::Result<()> {
                Ok(())
            }
        }
        let bytes = Arc::new(Mutex::new(vec![]));
        let out: Out = Arc::new(Mutex::new(Box::new(Sink(Arc::clone(&bytes)))));
        (out, bytes)
    }

    fn lines(bytes: &Arc<Mutex<Vec<u8>>>) -> Vec<Value> {
        String::from_utf8(bytes.lock().unwrap().clone()).unwrap().lines().map(|line| serde_json::from_str(line).unwrap()).collect()
    }

    fn options(max: u64, minutes: f64) -> Options {
        Options { function: "f".into(), function_id: 1, minutes, max_variants: max, profile: 1, seed: 1, starting_best: None, engine_name: "swap-stub", trials: None, force_after: FORCE_AFTER_BUDGET, extend: None }
    }

    /// The target judge, keeping the order of the families it was asked to judge.
    struct Ordered(TargetJudge, Arc<Mutex<Vec<String>>>);
    impl Judge for Ordered {
        fn judge(&self, source: &str) -> Verdict {
            self.0.judge(source)
        }
        fn judge_family(&self, source: &str, family: &str) -> Verdict {
            self.1.lock().unwrap().push(family.to_string());
            self.0.judge(source)
        }
    }

    fn seeded(seeds: &[(&str, &str)], workers: usize, max: u64) -> (Outcome, Vec<String>, Vec<String>, Vec<Value>) {
        let asked = Arc::new(Mutex::new(vec![]));
        let opened = Arc::new(Mutex::new(vec![]));
        let judges: Vec<Arc<dyn Judge>> =
            (0..workers).map(|_| Arc::new(Ordered(TargetJudge::new(TARGET, Duration::ZERO), Arc::clone(&asked))) as Arc<dyn Judge>).collect();
        let seeds = seeds.iter().map(|(family, source)| Seed { family: family.to_string(), source: source.to_string(), expand: None, climb: None }).collect();
        let record = Arc::clone(&opened);
        let open = move |source: &str| -> Box<dyn SearchEngine> {
            record.lock().unwrap().push(source.to_string());
            Box::new(SwapEngine::new(&Config { source: source.to_string(), ..config(1) }))
        };
        let mut engine = SeededEngine::new(seeds, Some(20), Box::new(SwapEngine::new(&config(1))), Box::new(open));
        let (out, bytes) = capture();
        let outcome = search(&mut engine, judges, &Options { starting_best: Some(20), ..options(max, 1.0) }, &Arc::new(AtomicBool::new(false)), &out);
        let asked = asked.lock().unwrap().clone();
        let opened = opened.lock().unwrap().clone();
        (outcome, asked, opened, lines(&bytes))
    }

    /// An engine that hands out one candidate, whose id is a hash like any real one's (above SEED_IDS), and wants its report.
    struct HashIds {
        handed: bool,
        heard: Arc<Mutex<Vec<(u64, Option<i64>)>>>,
    }

    impl SearchEngine for HashIds {
        fn next_batch(&mut self, n: usize) -> Vec<Candidate> {
            if self.handed || n == 0 {
                return vec![];
            }
            self.handed = true;
            vec![Candidate { id: 0x660a_026a_bb63_37bf, family: "baseline".into(), source: BASE.into(), parent: None }]
        }
        fn report(&mut self, id: u64, score: Option<i64>, _matched: bool) {
            self.heard.lock().unwrap().push((id, score));
        }
        fn done(&self) -> bool {
            false
        }
        fn best(&self) -> Option<(u64, i64)> {
            None
        }
        fn stats(&self) -> Stats {
            Stats::default()
        }
    }

    #[test]
    fn an_engine_candidate_whose_id_is_above_the_seed_range_still_hears_its_report() {
        let heard = Arc::new(Mutex::new(vec![]));
        let engine = HashIds { handed: false, heard: Arc::clone(&heard) };
        let seeds = vec![Seed { family: "draft".into(), source: WORSE.into(), expand: None, climb: None }];
        let open = |_: &str| -> Box<dyn SearchEngine> { unreachable!("no seed improves the saved C") };
        let mut seeded = SeededEngine::new(seeds, Some(20), Box::new(engine), Box::new(open));
        let first = seeded.next_batch(4);
        assert_eq!(first.len(), 1, "the one seed goes first");
        assert!(first[0].id >= SEED_IDS);
        seeded.report(first[0].id, Some(30), false); // no better than the saved best: the engine starts
        let second = seeded.next_batch(4);
        assert_eq!(second.len(), 1);
        assert_eq!(second[0].id, 0x660a_026a_bb63_37bf);
        assert!(second[0].id >= SEED_IDS, "this id is in the range a seed's would be");
        seeded.report(second[0].id, Some(20), false);
        assert_eq!(*heard.lock().unwrap(), vec![(0x660a_026a_bb63_37bf, Some(20))], "the engine heard its candidate's score");
    }

    // BASE differs from TARGET on two lines (20); these differ on three, and on one (with a comment the swaps keep)
    const WORSE: &str = "int f(int a) {\n    int y;\n    x = a + 1;\n    g(x);\n    h(a);\n    return x;\n}";
    const CLOSER: &str = "int f(int a) {\n    int x;\n    g(x);\n    x = a + 1;\n    h(a);\n    return x; /* */\n}";

    #[test]
    fn learnt_rewrites_are_judged_first_in_order_and_the_first_improvement_ends_them_and_seeds_the_engine() {
        // as Search.mined_rule_pass: one at a time, the rest dropped after the first that beats the saved best (even with 4 judges)
        let (outcome, asked, opened, _) = seeded(&[("learnt:a", WORSE), ("learnt:b", CLOSER), ("learnt:c", WORSE)], 4, 50);
        assert_eq!(&asked[..2], &["learnt:a".to_string(), "learnt:b".to_string()]);
        assert!(!asked.contains(&"learnt:c".to_string()), "{asked:?}");
        assert_eq!(opened, vec![CLOSER.to_string()], "the engine starts from the improved C");
        assert!(outcome.best.unwrap() <= 10);
    }

    #[test]
    fn an_expanding_seed_judges_its_repairs_next_from_its_rows_and_a_better_one_seeds_the_engine() {
        // Search.repair_relocated_source in the seed phase: the saved C is judged, the library's repairs of it (from its rows) are judged
        // next, one at a time, before the learnt rewrites after it; the first that beats the saved best ends the phase
        let calls = Arc::new(Mutex::new(vec![]));
        let record = Arc::clone(&calls);
        let expander: Expander = Box::new(move |expand: &Expand, source: &str, rows: &[[String; 3]]| {
            record.lock().unwrap().push((expand.call.clone(), source.to_string(), rows.len()));
            vec![("fix:a".to_string(), WORSE.to_string()), ("fix:b".to_string(), CLOSER.to_string()), ("fix:c".to_string(), WORSE.to_string())]
        });
        let expand = Expand { call: "m.variants".into(), args: vec![], limit: 2, climb: false, skip: vec![], prefix: String::new() };
        let seeds = vec![Seed { family: "saved".into(), source: BASE.into(), expand: Some(expand), climb: None },
                         Seed { family: "learnt:z".into(), source: WORSE.into(), expand: None, climb: None }];
        let opened = Arc::new(Mutex::new(vec![]));
        let record = Arc::clone(&opened);
        let open = move |source: &str| -> Box<dyn SearchEngine> {
            record.lock().unwrap().push(source.to_string());
            Box::new(SwapEngine::new(&Config { source: source.to_string(), ..config(1) }))
        };
        let mut engine = SeededEngine::new(seeds, Some(20), Box::new(SwapEngine::new(&config(1))), Box::new(open)).with_expander(expander);
        let row = || Some(vec![["r".to_string(), "a".to_string(), "b".to_string()]]);
        let first = engine.next_batch(4);
        assert_eq!((first.len(), first[0].family.as_str()), (1, "saved"));
        assert!(engine.next_batch(4).is_empty(), "one seed at a time");
        engine.report_rows(first[0].id, Some(20), false, row());
        assert_eq!(calls.lock().unwrap().clone(), vec![("m.variants".to_string(), BASE.to_string(), 1)]);
        let a = engine.next_batch(4);
        assert_eq!(a[0].family, "fix:a");
        engine.report_rows(a[0].id, Some(30), false, row());
        let b = engine.next_batch(4);
        assert_eq!(b[0].family, "fix:b");
        engine.report_rows(b[0].id, Some(10), false, row());
        assert_eq!(engine.best().map(|(_, score)| score), Some(10));
        engine.next_batch(4); // the engine now opens on the improved C; fix:c (past the limit) and learnt:z are dropped
        assert_eq!(opened.lock().unwrap().clone(), vec![CLOSER.to_string()]);
        assert_eq!(calls.lock().unwrap().len(), 1, "a child is never expanded");
    }

    #[test]
    fn an_expanding_seed_with_no_rows_or_no_score_makes_no_repairs() {
        let expand = Expand { call: "m.variants".into(), args: vec![], limit: 9, climb: false, skip: vec![], prefix: String::new() };
        for (score, rows) in [(Some(20), None), (None, Some(vec![["r".to_string(), "a".to_string(), "b".to_string()]]))] {
            let seeds = vec![Seed { family: "saved".into(), source: BASE.into(), expand: Some(expand.clone()), climb: None }];
            let open = |source: &str| -> Box<dyn SearchEngine> { Box::new(SwapEngine::new(&Config { source: source.to_string(), ..config(1) })) };
            let mut engine = SeededEngine::new(seeds, Some(20), Box::new(SwapEngine::new(&config(1))), Box::new(open));
            engine = engine.with_expander(Box::new(|e: &Expand, s: &str, r: &[[String; 3]]| { let _ = (e, s, r); vec![("fix:a".to_string(), WORSE.to_string())] }));
            let first = engine.next_batch(1);
            engine.report_rows(first[0].id, score, false, rows);
            assert!(engine.next_batch(4).iter().all(|c| c.family != "fix:a"));
        }
    }

    fn climbing(expand: Expand, answers: Vec<Vec<(&'static str, &'static str)>>) -> (SeededEngine, Arc<Mutex<Vec<String>>>) {
        let asked = Arc::new(Mutex::new(vec![]));
        let record = Arc::clone(&asked);
        let answers = Arc::new(Mutex::new(answers.into_iter().collect::<VecDeque<_>>()));
        let expander: Expander = Box::new(move |_: &Expand, source: &str, _: &[[String; 3]]| {
            record.lock().unwrap().push(source.to_string());
            answers.lock().unwrap().pop_front().unwrap_or_default().into_iter().map(|(f, s)| (f.to_string(), s.to_string())).collect()
        });
        let seeds = vec![Seed { family: "draft".into(), source: "d".into(), expand: Some(expand), climb: None },
                         Seed { family: "learnt:z".into(), source: "z".into(), expand: None, climb: None }];
        let open = |source: &str| -> Box<dyn SearchEngine> { Box::new(SwapEngine::new(&Config { source: source.to_string(), ..config(1) })) };
        (SeededEngine::new(seeds, Some(20), Box::new(SwapEngine::new(&config(1))), Box::new(open)).with_expander(expander), asked)
    }

    fn judge_next(engine: &mut SeededEngine, score: i64) -> String {
        let next = engine.next_batch(4);
        assert_eq!(next.len(), 1, "one seed at a time");
        engine.report_rows(next[0].id, Some(score), false, Some(vec![["r".to_string(), "a".to_string(), "b".to_string()]]));
        next[0].source.clone()
    }

    #[test]
    fn a_climbing_seed_steps_to_the_first_child_below_its_parent_and_drops_that_childs_siblings() {
        // Search.draft_restart_pass: from the machine draft (40), `a` is worse, `b` (35) is a step, so `c` is dropped and `b` expanded;
        // `b`'s children: the repeated `a` is not judged again, `e` (36) is no step, and the chain ends before the next seed
        let expand = Expand { call: "diff_gated_repairs.proposals".into(), args: vec![], limit: 10, climb: true, skip: vec![], prefix: "draft_restart:".into() };
        let (mut engine, asked) = climbing(expand, vec![vec![("x", "a"), ("y", "b"), ("z", "c")], vec![("x", "a"), ("w", "e")]]);
        let mut judged = vec![judge_next(&mut engine, 40)];
        let child = engine.next_batch(1);
        assert_eq!(child[0].family, "draft_restart:x", "each child counted under the pass's own name");
        engine.report_rows(child[0].id, Some(45), false, Some(vec![["r".to_string(), "a".to_string(), "b".to_string()]]));
        judged.push(child[0].source.clone());
        judged.extend([35, 36, 30].iter().map(|score| judge_next(&mut engine, *score)));
        assert_eq!(judged, ["d", "a", "b", "e", "z"]);
        assert_eq!(asked.lock().unwrap().clone(), ["d", "b"]);
    }

    #[test]
    fn a_climb_counts_its_children_against_its_limit_and_skips_reported_sources() {
        let expand = Expand { call: "m".into(), args: vec![], limit: 2, climb: true, skip: vec![source_digest("a")], prefix: String::new() };
        let (mut engine, _) = climbing(expand, vec![vec![("x", "a"), ("y", "b"), ("z", "c"), ("w", "e")]]);
        let judged: Vec<String> = [40, 45, 45, 30].iter().map(|score| judge_next(&mut engine, *score)).collect();
        assert_eq!(judged, ["d", "b", "c", "z"], "`a` is reported; `e` is past the limit");
        // without climbing, `limit` is the first children (a skipped one does not make room) and none is expanded
        let expand = Expand { call: "m".into(), args: vec![], limit: 2, climb: false, skip: vec![source_digest("a")], prefix: String::new() };
        let (mut engine, asked) = climbing(expand, vec![vec![("x", "a"), ("y", "b"), ("z", "c")], vec![("q", "q")]]);
        let judged: Vec<String> = [40, 10].iter().map(|score| judge_next(&mut engine, *score)).collect();
        assert_eq!(judged, ["d", "b"]);
        assert_eq!(asked.lock().unwrap().len(), 1);
        assert_eq!(engine.best().map(|(_, score)| score), Some(10), "a child below the saved best ends the phase");
    }

    #[test]
    fn a_seed_file_without_expand_still_reads_and_one_with_it_names_the_call() {
        let seeds: Vec<Seed> = serde_json::from_str(r#"[{"family":"learnt:a","source":"x"},
            {"family":"saved","source":"y","expand":{"call":"direct_relocated_call_base.variants","args":["$source","f","","$rows"],"limit":4}}]"#).unwrap();
        assert!(seeds[0].expand.is_none());
        let expand = seeds[1].expand.as_ref().unwrap();
        assert_eq!((expand.call.as_str(), expand.args.len(), expand.limit), ("direct_relocated_call_base.variants", 4, 4));
        assert!(!expand.climb && expand.skip.is_empty());
    }

    #[test]
    fn a_learnt_rewrite_that_matches_ends_the_search_without_an_engine_and_none_that_improve_leave_the_saved_cs() {
        let (outcome, asked, opened, events) = seeded(&[("learnt:a", WORSE), ("learnt:m", TARGET), ("learnt:c", WORSE)], 2, 50);
        assert_eq!((outcome.reason, outcome.tried, asked.len()), ("match", 2, 2));
        assert!(opened.is_empty());
        assert!(events.iter().any(|e| e["type"] == "match" && e["family"] == "learnt:m"));
        let (outcome, asked, opened, _) = seeded(&[("learnt:a", WORSE), ("learnt:b", WORSE)], 2, 50);
        assert_eq!(&asked[..2], &["learnt:a".to_string(), "learnt:b".to_string()]);
        assert!(opened.is_empty(), "no improvement: the engine already opened on the saved C searches");
        assert_eq!(outcome.reason, "match"); // (the swap engine then finds TARGET from BASE)
        // the learnt rewrites count against the candidate limit like any other
        let (outcome, asked, _, _) = seeded(&[("learnt:a", WORSE), ("learnt:b", WORSE)], 2, 1);
        assert_eq!((outcome.tried, asked.len(), outcome.reason), (1, 1, "budget"));
    }

    #[test]
    fn the_apps_judge_process_starts_with_the_first_request_and_never_for_a_stop() {
        let mark = std::env::temp_dir().join(format!("deep-permute-lazy-{}", std::process::id()));
        let _ = std::fs::remove_file(&mark);
        let script = format!("touch {}; while read line; do echo '{{\"id\":1,\"score\":5,\"matched\":false}}'; done", mark.display());
        let lazy = LazyJudge::new(vec!["/bin/sh".into(), "-c".into(), script]);
        lazy.stop(Duration::from_millis(50)); // a search that never needed the app's judge ends without starting it
        assert!(!lazy.was_started() && !mark.exists());
        assert_eq!(lazy.judge("int f;").score, Some(5));
        assert!(lazy.was_started() && mark.exists());
        lazy.stop(Duration::from_millis(500));
        let _ = std::fs::remove_file(&mark);
        let broken = LazyJudge::new(vec!["/definitely/not/a/program".into()]);
        let verdict = broken.judge("int f;");
        assert!(verdict.fatal.unwrap().contains("could not start the judge") && verdict.score.is_none());
    }

    #[test]
    fn a_long_saved_source_is_read_from_the_apps_payload_storage() {
        // the app keeps text of 512 bytes or more as the 32-byte hash of a zlib payload in text_payloads (large_text_storage.py):
        // reading the column as text or as zlib itself found "no draft" for every real function and sent each search back to Python
        use sha2::{Digest, Sha256};
        use std::io::Write as _;
        let source = format!("int f(void) {{\n{}}}\n", "    x = x + 1;\n".repeat(80));
        assert!(source.len() > 512);
        let digest = Sha256::digest(source.as_bytes());
        let hex: String = digest.iter().map(|byte| format!("{byte:02x}")).collect();
        let mut packed = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        packed.write_all(source.as_bytes()).unwrap();
        let payload = packed.finish().unwrap();
        let path = std::env::temp_dir().join(format!("deep-permute-long-{}.sqlite3", std::process::id()));
        let _ = std::fs::remove_file(&path);
        let conn = Connection::open(&path).unwrap();
        conn.execute_batch(
            "CREATE TABLE functions(id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source);
             CREATE TABLE text_payloads(hash TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL);",
        )
        .unwrap();
        conn.execute("INSERT INTO text_payloads VALUES(?,?,?)", rusqlite::params![hex, payload, source.len() as i64]).unwrap();
        conn.execute("INSERT INTO functions VALUES(7,'f','open',100,?)", rusqlite::params![digest.to_vec()]).unwrap();
        drop(conn);
        let loaded = load_function(path.to_str().unwrap(), "7").unwrap();
        let _ = std::fs::remove_file(&path);
        assert_eq!(loaded.best_source.as_deref(), Some(source.as_str()));
    }

    #[test]
    fn help_exits_cleanly_and_names_the_project_db_so_the_app_can_probe_for_the_subcommand() {
        let (out, bytes) = capture();
        assert_eq!(run(&["--help".to_string()], &out, &Arc::new(AtomicBool::new(false))), 0);
        assert!(bytes.lock().unwrap().is_empty(), "usage goes to stdout, not the protocol sink");
        assert!(USAGE.contains("--project-db") && USAGE.contains("--judge-argv"));
    }

    /// A judge that scores every candidate a point better than the one before: a search that keeps improving.
    struct Descending(AtomicI64);
    impl Judge for Descending {
        fn judge(&self, _source: &str) -> Verdict {
            Verdict { score: Some(5000 - self.0.fetch_add(1, Ordering::SeqCst)), matched: false, fatal: None }
        }
    }

    fn descending_run(max: u64, extend: Option<(f64, u64)>) -> (Outcome, Vec<Value>) {
        let (out, bytes) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(Descending(AtomicI64::new(0)))];
        let options = Options { starting_best: Some(9000), extend, ..options(max, 1.0) };
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options, &Arc::new(AtomicBool::new(false)), &out);
        (outcome, lines(&bytes))
    }

    #[test]
    fn grant_adds_back_what_was_spent_reaching_an_improvement_and_never_less_than_the_search_had() {
        // 3 candidates dispatched of a limit of 3, 10 s into a 60 s budget: the whole budget again from here (3 more, 60 s more)
        assert_eq!(grant(3, 60_000, 3, 10_000, 1.0, 3), Some((6, 70_000)));
        // the limit and the clock never go down: an improvement early in a budget that has plenty left changes nothing
        assert_eq!(grant(400, 60_000, 2, 1_000, 1.0, 100), None);
        // either one growing is a grant
        assert_eq!(grant(400, 60_000, 350, 1_000, 1.0, 100), Some((450, 61_000)));
        assert_eq!(grant(400, 60_000, 2, 30_000, 1.0, 100), Some((400, 90_000)));
        // a gain of a second or less of clock and no new candidates is ignored, as Search._grant does
        assert_eq!(grant(400, 60_000, 2, 800, 1.0, 100), None);
    }

    #[test]
    fn a_search_that_keeps_improving_earns_its_budget_again_and_says_so() {
        let (outcome, events) = descending_run(3, Some((1.0, 3)));
        assert!(outcome.tried > 3, "an improving search goes past its three candidates: {}", outcome.tried);
        let extended: Vec<&Value> = events.iter().filter(|event| event["type"] == "extended").collect();
        assert!(!extended.is_empty());
        assert_eq!(extended[0]["extensions"], 1);
        assert!(extended[0]["limit"].as_u64().unwrap() > 3 && extended[0]["extra_variants"].as_u64().unwrap() > 0);
        assert!(extended[0]["budget_s"].as_f64().unwrap() >= 60.0);
        let done = events.last().unwrap();
        assert_eq!(done["type"], "done");
        assert_eq!(done["extensions"].as_u64().unwrap(), extended.len() as u64);
        assert!(done["extra_variants"].as_u64().unwrap() > 0 && done["budget_s"].as_f64().unwrap() >= 60.0);
        // the progress events carry the budget as it grew, so the app's card and its own deadline follow it
        let last_progress = events.iter().rev().find(|event| event["type"] == "progress").unwrap();
        assert!(last_progress["limit"].as_u64().unwrap() > 3 && last_progress["extensions"].as_u64().unwrap() >= 1);
    }

    #[test]
    fn without_the_extension_the_same_search_ends_at_its_budget() {
        let (outcome, events) = descending_run(3, None);
        assert_eq!((outcome.tried, outcome.reason), (3, "budget"));
        assert!(events.iter().all(|event| event["type"] != "extended"));
        let done = events.last().unwrap();
        assert_eq!((done["extensions"].as_u64(), done["extra_variants"].as_u64()), (Some(0), Some(0)));
    }

    #[test]
    fn the_first_score_of_a_function_that_had_none_is_the_baseline_and_earns_nothing() {
        let (out, bytes) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(Descending(AtomicI64::new(0)))];
        let options = Options { starting_best: None, extend: Some((1.0, 1)), ..options(1, 1.0) };
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options, &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!((outcome.tried, outcome.reason), (1, "budget"));
        assert!(lines(&bytes).iter().all(|event| event["type"] != "extended"));
    }

    #[test]
    fn the_extension_flags_go_together_and_must_be_positive() {
        let base: Vec<String> = ["--project-db", "p", "--function", "f", "--minutes", "1", "--max-variants", "5", "--profile", "1", "--judge-target", "t"]
            .iter().map(|text| text.to_string()).collect();
        let with = |extra: &[&str]| parse(&[base.clone(), extra.iter().map(|text| text.to_string()).collect()].concat());
        assert_eq!(with(&["--extend-minutes", "2", "--extend-variants", "50"]).unwrap().extend, Some((2.0, 50)));
        assert_eq!(with(&[]).unwrap().extend, None);
        assert!(with(&["--extend-minutes", "2"]).is_err());
        assert!(with(&["--extend-minutes", "0", "--extend-variants", "50"]).is_err());
        assert!(with(&["--extend-minutes", "2", "--extend-variants", "0"]).is_err());
    }

    #[test]
    fn the_engine_proposes_each_variant_once_and_the_same_ones_for_a_seed() {
        let mut one = SwapEngine::new(&config(7));
        let mut two = SwapEngine::new(&config(7));
        let a = one.next_batch(100);
        assert_eq!(a, two.next_batch(100));
        assert!(!a.is_empty() && a.iter().all(|c| c.source != BASE));
        let texts: HashSet<_> = a.iter().map(|c| c.source.clone()).collect();
        assert_eq!(texts.len(), a.len());
        let ids: HashSet<_> = a.iter().map(|c| c.id).collect();
        assert_eq!(ids.len(), a.len());
        assert!(one.done());
        let other: Vec<_> = SwapEngine::new(&config(8)).next_batch(100).iter().map(|c| c.id).collect();
        assert_ne!(other, a.iter().map(|c| c.id).collect::<Vec<_>>());
    }

    #[test]
    fn an_improvement_widens_the_search_around_it_first() {
        let mut engine = SwapEngine::new(&config(1));
        let first = engine.next_batch(1).remove(0);
        engine.report(first.id, Some(10), false);
        assert_eq!(engine.best(), Some((first.id, 10)));
        let next = engine.next_batch(1).remove(0);
        assert_eq!(next.parent, Some(first.id), "the improved candidate's own variants come before the rest");
        engine.report(next.id, Some(30), false); // worse: nothing widens
        assert_eq!(engine.best(), Some((first.id, 10)));
    }

    #[test]
    fn a_later_run_reuses_the_judged_misses_without_compiling_but_always_compiles_a_match() {
        let (_folder, path) = crate::deep_trials::tests::database();
        let run = |target: &str, scope: &str| {
            let (out, bytes) = capture();
            let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(TargetJudge::new(target, Duration::ZERO))];
            let trials = Some(Arc::new(crate::deep_trials::TrialCache::new(&path, 1, scope)));
            let outcome = search(&mut SwapEngine::new(&config(1)), judges, &Options { trials, ..options(10_000, 1.0) }, &Arc::new(AtomicBool::new(false)), &out);
            (outcome, lines(&bytes).last().unwrap().clone())
        };
        let never = "nothing like the source";
        let (first, _) = run(never, "a");
        assert!(first.compiled > 0 && first.reused == 0);
        let (second, done) = run(never, "a");
        assert_eq!((second.compiled, second.reused, second.tried), (0, first.compiled, first.tried));
        assert_eq!(done["reused"], first.compiled);
        // other inputs (another compiler, header or target): nothing is reused
        let (other, _) = run(never, "b");
        assert_eq!((other.compiled, other.reused), (first.compiled, 0));
        // the match is never served from the cache: the misses before it are, the match itself compiles
        let (found, _) = run(TARGET, "c");
        assert_eq!(found.reason, "match");
        let (again, _) = run(TARGET, "c");
        assert_eq!((again.reason, again.compiled), ("match", 1));
        assert_eq!(again.reused + 1, again.tried);
    }

    #[test]
    fn a_match_is_found_reported_and_ends_the_search() {
        let (out, bytes) = capture();
        let judges: Vec<Arc<dyn Judge>> = (0..3).map(|_| Arc::new(TargetJudge::new(TARGET, Duration::ZERO)) as Arc<dyn Judge>).collect();
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(1000, 1.0), &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!(outcome.reason, "match");
        assert_eq!(outcome.best, Some(0));
        let events = lines(&bytes);
        let matched = events.iter().find(|e| e["type"] == "match").expect("a match event");
        assert_eq!(matched["source"], TARGET);
        assert_eq!(events.last().unwrap()["type"], "done");
        assert_eq!(events.last().unwrap()["reason"], "match");
    }

    #[test]
    fn the_variant_budget_and_an_exhausted_engine_end_the_search() {
        let never = "nothing like the source";
        let (out, bytes) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(TargetJudge::new(never, Duration::ZERO))];
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(2, 1.0), &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!((outcome.reason, outcome.tried), ("budget", 2));
        assert_eq!(lines(&bytes).last().unwrap()["tried"], 2);

        let (out, _) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(TargetJudge::new(never, Duration::ZERO))];
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(10_000, 1.0), &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!(outcome.reason, "exhausted");
        assert!(outcome.tried >= 2);
    }

    #[test]
    fn the_time_budget_ends_the_search() {
        let (out, _) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(TargetJudge::new("x", Duration::from_millis(50)))];
        let started = Instant::now();
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(10_000, 0.01), &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!(outcome.reason, "budget");
        assert!(started.elapsed() < Duration::from_secs(3));
    }

    #[test]
    fn stop_answers_within_a_second_even_when_the_judge_is_slow() {
        let (out, bytes) = capture();
        let stop = Arc::new(AtomicBool::new(false));
        let flag = Arc::clone(&stop);
        thread::spawn(move || {
            thread::sleep(Duration::from_millis(200));
            flag.store(true, Ordering::Relaxed);
        });
        let judges: Vec<Arc<dyn Judge>> = (0..2).map(|_| Arc::new(TargetJudge::new("x", Duration::from_secs(30))) as Arc<dyn Judge>).collect();
        let started = Instant::now();
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(1000, 5.0), &stop, &out);
        assert_eq!(outcome.reason, "stopped");
        assert!(started.elapsed() < Duration::from_secs(1), "took {:?}", started.elapsed());
        assert_eq!(lines(&bytes).last().unwrap()["reason"], "stopped");
    }

    /// An engine whose `next_batch` takes far longer than the whole search (a repair family stuck on a pathological function): it
    /// returns only when the test lets it, or after thirty seconds.
    struct StuckEngine {
        release: Arc<AtomicBool>,
    }

    impl SearchEngine for StuckEngine {
        fn next_batch(&mut self, _n: usize) -> Vec<Candidate> {
            let until = Instant::now() + Duration::from_secs(30);
            while !self.release.load(Ordering::Relaxed) && Instant::now() < until {
                thread::sleep(Duration::from_millis(20));
            }
            vec![]
        }
        fn report(&mut self, _: u64, _: Option<i64>, _: bool) {}
        fn done(&self) -> bool {
            false
        }
        fn best(&self) -> Option<(u64, i64)> {
            None
        }
        fn stats(&self) -> Stats {
            Stats::default()
        }
    }

    /// Runs `search` on a thread over a stuck engine and returns when its `done` line has been written (None: not within `within`),
    /// with how long that took. The engine is released afterwards so the thread ends.
    fn done_line_of_a_stuck_search(minutes: f64, stop_after: Option<Duration>, within: Duration) -> Option<(Value, Duration)> {
        let (out, bytes) = capture();
        let release = Arc::new(AtomicBool::new(false));
        let stop = Arc::new(AtomicBool::new(false));
        if let Some(after) = stop_after {
            let flag = Arc::clone(&stop);
            thread::spawn(move || {
                thread::sleep(after);
                flag.store(true, Ordering::Relaxed);
            });
        }
        let started = Instant::now();
        let (engine_release, search_stop) = (Arc::clone(&release), Arc::clone(&stop));
        let handle = thread::spawn(move || {
            let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(TargetJudge::new("x", Duration::from_millis(10)))];
            let options = Options { force_after: Duration::from_millis(400), ..options(100, minutes) };
            search(&mut StuckEngine { release: engine_release }, judges, &options, &search_stop, &out)
        });
        let found = loop {
            if let Some(done) = lines(&bytes).into_iter().find(|line| line["type"] == "done") {
                break Some((done, started.elapsed()));
            }
            if started.elapsed() > within {
                break None;
            }
            thread::sleep(Duration::from_millis(20));
        };
        release.store(true, Ordering::Relaxed);
        let _ = handle.join();
        found.map(|(done, took)| {
            assert_eq!(lines(&bytes).iter().filter(|line| line["type"] == "done").count(), 1, "done is said once, by whoever ends the search");
            (done, took)
        })
    }

    #[test]
    fn a_search_stuck_in_one_engine_call_still_ends_at_its_budget() {
        // 0.01 minutes is 0.6 s; the watchdog gives it 0.4 s more. Before the watchdog this never wrote `done` (the loop that checks the
        // budget was the thread inside the call): a one-minute search of a pathological function ran for minutes.
        let (done, took) = done_line_of_a_stuck_search(0.01, None, Duration::from_secs(4)).expect("done was never written");
        assert_eq!(done["reason"], "budget");
        assert!(took >= Duration::from_millis(900) && took < Duration::from_secs(3), "took {took:?}");
        assert!(done["message"].as_str().unwrap().contains("search engine"));
    }

    #[test]
    fn stop_reaches_a_search_stuck_in_one_engine_call() {
        let (done, took) = done_line_of_a_stuck_search(5.0, Some(Duration::from_millis(200)), Duration::from_secs(4)).expect("done was never written");
        assert_eq!(done["reason"], "stopped");
        assert!(took < Duration::from_secs(2), "took {took:?}");
    }

    struct Failing(&'static str);
    impl Judge for Failing {
        fn judge(&self, _: &str) -> Verdict {
            Verdict { score: None, matched: false, fatal: Some(self.0.to_string()) }
        }
    }

    #[test]
    fn a_fatal_judge_ends_the_search_with_its_message() {
        let (out, bytes) = capture();
        let judges: Vec<Arc<dyn Judge>> = vec![Arc::new(Failing("the function is no longer open"))];
        let outcome = search(&mut SwapEngine::new(&config(1)), judges, &options(100, 1.0), &Arc::new(AtomicBool::new(false)), &out);
        assert_eq!((outcome.reason, outcome.message.as_str()), ("error", "the function is no longer open"));
        assert_eq!(lines(&bytes).last().unwrap()["message"], "the function is no longer open");
    }

    fn python() -> Option<String> {
        ["python3", "python"].iter().find(|name| Command::new(name).arg("--version").output().is_ok()).map(|name| name.to_string())
    }

    const FAKE_JUDGE: &str = r#"
import json, sys
target = sys.argv[1]
for line in sys.stdin:
    message = json.loads(line)
    if message.get("cmd") == "shutdown":
        break
    differing = sum(1 for a, b in zip(message["source"].split("\n"), target.split("\n")) if a != b)
    print(json.dumps({"id": message["id"], "score": differing * 10, "matched": differing == 0}), flush=True)
"#;

    #[test]
    fn a_judge_process_speaks_json_lines_and_ends_on_shutdown() {
        let Some(python) = python() else { return };
        let argv = vec![python, "-c".into(), FAKE_JUDGE.into(), TARGET.into()];
        let judge = ProcJudge::spawn(&argv).unwrap();
        assert_eq!(judge.judge(TARGET), Verdict { score: Some(0), matched: true, fatal: None });
        assert_eq!(judge.judge(BASE).score, Some(20));
        let started = Instant::now();
        judge.stop(Duration::from_secs(2));
        assert!(started.elapsed() < Duration::from_secs(1));
        assert!(judge.judge(BASE).fatal.is_some(), "a stopped judge answers nothing");
    }

    #[test]
    fn a_draft_stored_as_a_payload_key_is_read_not_taken_for_no_draft() {
        // large_text_storage.py keeps saved C of 512 bytes or more as the 32-byte SHA-256 of a text_payloads row; reading those bytes
        // as zlib failed, and the search fell back to Python with "has no draft to search from".
        use sha2::{Digest, Sha256};
        use std::io::Write;
        let folder = std::env::temp_dir().join(format!("deep-permute-payload-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let db = folder.join("project.sqlite3");
        let _ = std::fs::remove_file(&db);
        let source = format!("int f(void) {{ return 1; }}\n{}", "/* padding */\n".repeat(60));
        let digest = Sha256::digest(source.as_bytes());
        let mut packer = flate2::write::ZlibEncoder::new(Vec::new(), flate2::Compression::default());
        packer.write_all(source.as_bytes()).unwrap();
        let payload = packer.finish().unwrap();
        {
            let conn = Connection::open(&db).unwrap();
            conn.execute_batch("CREATE TABLE functions(id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT);
                                CREATE TABLE text_payloads(hash TEXT PRIMARY KEY, payload BLOB NOT NULL, raw_bytes INTEGER NOT NULL);").unwrap();
            let key: String = digest.iter().map(|b| format!("{b:02x}")).collect();
            conn.execute("INSERT INTO text_payloads VALUES(?1,?2,?3)", rusqlite::params![key, payload, source.len() as i64]).unwrap();
            conn.execute("INSERT INTO functions VALUES(3,'g','open',140,?1)", rusqlite::params![digest.to_vec()]).unwrap();
        }
        let row = load_function(db.to_str().unwrap(), "g").unwrap();
        assert_eq!(row.best_source.as_deref(), Some(source.as_str()));
        let _ = std::fs::remove_dir_all(&folder);
    }

    #[test]
    fn the_process_runs_end_to_end_over_a_project_database() {
        let Some(python) = python() else { return };
        let folder = std::env::temp_dir().join(format!("deep-permute-{}", std::process::id()));
        std::fs::create_dir_all(&folder).unwrap();
        let db = folder.join("project.sqlite3");
        {
            let conn = Connection::open(&db).unwrap();
            conn.execute_batch("CREATE TABLE functions(id INTEGER PRIMARY KEY, name TEXT, status TEXT, best_score INTEGER, best_source TEXT);").unwrap();
            conn.execute("INSERT INTO functions VALUES(7,'f','open',40,?1)", [BASE]).unwrap();
            conn.execute("INSERT INTO functions VALUES(8,'done','matched',0,'x')", []).unwrap();
        }
        let argv = serde_json::to_string(&vec![python, "-c".to_string(), FAKE_JUDGE.to_string(), TARGET.to_string()]).unwrap();
        let go = |function: &str, extra: &[&str]| {
            let (out, bytes) = capture();
            let mut args: Vec<String> = ["--project-db", db.to_str().unwrap(), "--function", function, "--minutes", "1", "--max-variants", "500",
                                         "--profile", "1", "--workers", "2", "--judge-argv", &argv].iter().map(|s| s.to_string()).collect();
            args.extend(extra.iter().map(|s| s.to_string()));
            let code = run(&args, &out, &Arc::new(AtomicBool::new(false)));
            (code, lines(&bytes))
        };
        let (code, events) = go("f", &["--seed", "3"]);
        assert_eq!(code, 0);
        let kinds: Vec<_> = events.iter().map(|e| e["type"].as_str().unwrap()).collect();
        assert_eq!(kinds.first(), Some(&"start"));
        assert_eq!(&kinds[kinds.len() - 2..], ["match", "done"]);
        assert_eq!(events[0]["function_id"], 7);
        assert_eq!(events[0]["best"], 40);
        assert_eq!(events.last().unwrap()["reason"], "match");

        let (code, events) = go("7", &[]);
        assert_eq!((code, events.last().unwrap()["reason"].as_str()), (0, Some("match")));
        let (code, events) = go("done", &[]);
        assert_eq!(code, 1);
        assert!(events.last().unwrap()["message"].as_str().unwrap().contains("not open"));
        let (code, events) = go("missing", &[]);
        assert_eq!(code, 1);
        assert_eq!(events.last().unwrap()["reason"], "error");
        // "every known repair" is the library's pass: the stand-in engine refuses it rather than swap statements for a day
        let (code, events) = go("f", &["--search-profile", "all_repairs", "--engine-lib", "/nonexistent/libdecomprepair_core.so"]);
        assert_eq!(code, 1);
        assert!(events.last().unwrap()["message"].as_str().unwrap().contains("--search-profile all_repairs"));
        let (code, events) = go("f", &["--search-profile", "everything"]);
        assert_eq!((code, events.last().unwrap()["reason"].as_str()), (1, Some("error")));
        let _ = std::fs::remove_dir_all(&folder);
    }

    #[test]
    fn bad_arguments_are_reported_as_an_error_event() {
        let (out, bytes) = capture();
        let code = run(&["--function".into(), "f".into()], &out, &Arc::new(AtomicBool::new(false)));
        assert_eq!(code, 1);
        assert!(lines(&bytes)[0]["message"].as_str().unwrap().contains("--project-db"));
        assert_eq!(escalation(0), 1.0);
        assert_eq!(escalation(2), 2.0);
        assert_eq!(escalation(99), 3.0);
    }
}
