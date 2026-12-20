//! Original SN64 compiler + assembler driver (`decomp-mcp-gateway sn64`).
//!
//! Direct Rust port of `src/decompnet/consoles/n64/sn64.py` so SN64 N64 compiles
//! do not spawn a Python interpreter on every candidate.

use std::collections::HashMap;
use std::ffi::OsString;
use std::fs::{self, File};
use std::io::{Read, Write};
use std::path::{Component, Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::{Mutex, OnceLock};
use std::time::{Duration, Instant, SystemTime};

use regex::Regex;
use sha2::{Digest, Sha256};

const STEP_TIMEOUT: Duration = Duration::from_secs(30);
/// The seconds the caller gives the whole driver before it kills it (compiler.py sets it). `sn64.py`'s
/// `CALLER_TIMEOUT`; the in-process judge passes its own deadline instead.
const CALLER_TIMEOUT: &str = "DECOMP_COMPILE_TIMEOUT";

/// A native tool's limit: 3/5 of the time left, so that the original it falls back to still has time to run when
/// the native one hangs. `sn64.py`'s `NATIVE_SHARE`.
fn native_timeout(deadline: Option<Instant>) -> Duration {
    match deadline {
        Some(d) => STEP_TIMEOUT.min(d.saturating_duration_since(Instant::now()) * 3 / 5),
        None => STEP_TIMEOUT,
    }
}

const CPP272_0001_SHA256: &str = "fbf093aef34cb064efab32ab7c1e897f5dc025bac0b6f95456f949f1316a36b7";

/// `cppn64.exe` SHA-256 digests whose output the reconstructed SN64 GCC's native `cpp`
/// (`sn-n64-272-970404`) reproduces byte-for-byte once LF line endings become CRLF.
const NATIVE_CPP_HASHES: &[&str] = &[CPP272_0001_SHA256];

const ELF32_BE_MAGIC: &[u8; 6] = b"\x7fELF\x01\x02";

const HELP_TEXT: &str = "\
usage: decomp-mcp-gateway sn64 [options] source output include [flags ...]

Original SN64 compiler + assembler driver, with a pinned PsyQ-to-ELF converter.

options:
  --gcc PATH          GCC binary for GCC/SN pairing mode
  --cc PATH           C compiler binary (cc1n64.exe / cc1)
  --cxx PATH          C++ compiler binary (cc1pln64.exe)
  --cpp PATH          Preprocessor binary (cppn64.exe / cpp)
  --assembler PATH    Assembler binary (asn64.exe / GNU as)
  --converter PATH    PsyQ-to-ELF converter binary
  --runner PATH       Windows executable runner (wibo)
  --wrapper PATH      ASN compatibility wrapper script (modern-asn64.py)
  --native            Reconstructed native SN64 mode
  --native-cpp PATH   Optional native cpp replacement (macOS, verified by SHA-256)
  --python PATH       Python interpreter for --native wrapper (default: python3)
  -h, --help          Show this help message and exit
";

#[derive(Debug, Clone, PartialEq, Eq)]
struct CliArgs {
    gcc: Option<PathBuf>,
    cc: Option<PathBuf>,
    cxx: Option<PathBuf>,
    cpp: Option<PathBuf>,
    assembler: Option<PathBuf>,
    converter: Option<PathBuf>,
    runner: Option<PathBuf>,
    wrapper: Option<PathBuf>,
    native: bool,
    native_cpp: Option<PathBuf>,
    python: Option<String>,
    source: PathBuf,
    output: PathBuf,
    include: PathBuf,
    flags: Vec<String>,
}

#[derive(Debug, PartialEq, Eq)]
enum ParseOutcome {
    Help,
    Run(CliArgs),
}

fn parse_args(args: &[String]) -> Result<ParseOutcome, String> {
    let mut gcc: Option<PathBuf> = None;
    let mut cc: Option<PathBuf> = None;
    let mut cxx: Option<PathBuf> = None;
    let mut cpp: Option<PathBuf> = None;
    let mut assembler: Option<PathBuf> = None;
    let mut converter: Option<PathBuf> = None;
    let mut runner: Option<PathBuf> = None;
    let mut wrapper: Option<PathBuf> = None;
    let mut native = false;
    let mut native_cpp: Option<PathBuf> = None;
    let mut python: Option<String> = None;

    let mut positionals: Vec<String> = Vec::with_capacity(3);
    let mut flags: Vec<String> = Vec::new();

    let mut i = 0;
    let mut after_double_dash = false;
    while i < args.len() {
        if positionals.len() == 3 {
            flags.extend_from_slice(&args[i..]);
            break;
        }
        let arg = &args[i];
        if !after_double_dash && arg == "--" {
            after_double_dash = true;
            i += 1;
            continue;
        }
        if !after_double_dash && (arg == "-h" || arg == "--help") {
            return Ok(ParseOutcome::Help);
        }
        if !after_double_dash && arg == "--native" {
            native = true;
            i += 1;
            continue;
        }
        if !after_double_dash && arg.starts_with("--") {
            let (opt, inline_val) = match arg.split_once('=') {
                Some((k, v)) => (k, Some(v)),
                None => (arg.as_str(), None),
            };
            let take_val = |idx: &mut usize| -> Result<String, String> {
                if let Some(v) = inline_val {
                    *idx += 1;
                    Ok(v.to_string())
                } else if *idx + 1 < args.len() {
                    let v = args[*idx + 1].clone();
                    *idx += 2;
                    Ok(v)
                } else {
                    Err(format!("argument {opt}: expected one argument"))
                }
            };
            match opt {
                "--gcc" => gcc = Some(PathBuf::from(take_val(&mut i)?)),
                "--cc" => cc = Some(PathBuf::from(take_val(&mut i)?)),
                "--cxx" => {
                    let v = take_val(&mut i)?;
                    cxx = if v.is_empty() { None } else { Some(PathBuf::from(v)) };
                }
                "--cpp" => cpp = Some(PathBuf::from(take_val(&mut i)?)),
                "--assembler" => assembler = Some(PathBuf::from(take_val(&mut i)?)),
                "--converter" => converter = Some(PathBuf::from(take_val(&mut i)?)),
                "--runner" => runner = Some(PathBuf::from(take_val(&mut i)?)),
                "--wrapper" => wrapper = Some(PathBuf::from(take_val(&mut i)?)),
                "--native-cpp" => {
                    let v = take_val(&mut i)?;
                    native_cpp = if v.is_empty() { None } else { Some(PathBuf::from(v)) };
                }
                "--python" => {
                    let v = take_val(&mut i)?;
                    python = if v.is_empty() { None } else { Some(v) };
                }
                _ => return Err(format!("unrecognized arguments: {arg}")),
            }
            continue;
        }
        positionals.push(arg.clone());
        i += 1;
    }

    if positionals.len() < 3 {
        return Err("the following arguments are required: source, output, include".into());
    }

    Ok(ParseOutcome::Run(CliArgs {
        gcc,
        cc,
        cxx,
        cpp,
        assembler,
        converter,
        runner,
        wrapper,
        native,
        native_cpp,
        python,
        source: PathBuf::from(&positionals[0]),
        output: PathBuf::from(&positionals[1]),
        include: PathBuf::from(&positionals[2]),
        flags,
    }))
}

fn sha256_file_hex(path: &Path) -> std::io::Result<String> {
    let meta = fs::metadata(path)?;
    let key = (path.to_path_buf(), meta.len(), meta.modified().ok());
    static CACHE: OnceLock<Mutex<HashMap<(PathBuf, u64, Option<SystemTime>), String>>> = OnceLock::new();
    let cache = CACHE.get_or_init(Default::default);
    if let Some(hit) = cache.lock().unwrap().get(&key).cloned() {
        return Ok(hit);
    }
    let bytes = fs::read(path)?;
    let digest = Sha256::digest(&bytes);
    let mut hex = String::with_capacity(64);
    for b in digest {
        hex.push_str(&format!("{b:02x}"));
    }
    let mut guard = cache.lock().unwrap();
    if guard.len() >= 16 {
        guard.clear();
    }
    guard.insert(key, hex.clone());
    Ok(hex)
}

fn native_cpp_with(
    cpp: &Path,
    native: Option<&Path>,
    is_macos: bool,
    hashes: &[&str],
) -> Option<PathBuf> {
    if !is_macos {
        return None;
    }
    let native = native?;
    if !native.is_file() {
        return None;
    }
    let hex = sha256_file_hex(cpp).ok()?;
    if hashes.iter().any(|&h| h == hex) {
        Some(native.to_path_buf())
    } else {
        None
    }
}

fn native_cpp(cpp: &Path, native: Option<&Path>) -> Option<PathBuf> {
    native_cpp_with(cpp, native, cfg!(target_os = "macos"), NATIVE_CPP_HASHES)
}

/// Hash normalized SN64 assembly output (ignoring `.file`, `.loc`, `.stab*`, standalone `#` comments, and blank lines)
/// so candidates that produce identical `cc1n64.exe` assembly skip `wibo asn64.exe`, `psyq-obj-parser`, linking, and diffing.
pub(crate) fn hash_normalized_asm(converted_asm: &str) -> [u8; 32] {
    let mut hasher = Sha256::new();
    for raw_line in converted_asm.split('\n') {
        let line = raw_line.trim_end_matches('\r');
        let trimmed = line.trim();
        if trimmed.is_empty() || trimmed.starts_with('#') {
            continue;
        }
        if let Some(rest) = trimmed.strip_prefix(".file") {
            if rest.is_empty() || rest.starts_with(|c: char| c.is_ascii_whitespace()) {
                continue;
            }
        }
        if let Some(rest) = trimmed.strip_prefix(".loc") {
            if rest.is_empty() || rest.starts_with(|c: char| c.is_ascii_whitespace()) {
                continue;
            }
        }
        if trimmed.starts_with(".stab") {
            continue;
        }
        hasher.update(line.as_bytes());
        hasher.update(b"\n");
    }
    hasher.finalize().into()
}

/// A driver option, never given to `cc1n64.exe` (which refuses it): divide without the assembler's traps.
/// `cc1n64` writes every division as the three-operand macro (`div rd,rs,rt`, `rem rd,rs,rt`) and `asn64` expands
/// each one with the `bnez rt; break 7` divide-by-zero check and, when signed, the `break 6` overflow check (even
/// `div $0,rs,rt`). An N64 game built with SN GCC 2.8.1 divides bare in its own code (`div $0,rs,rt; mflo rd`) while
/// its library keeps both checks; the two-operand machine instruction is the only form `asn64` leaves alone.
/// The same as `NO_DIVIDE_CHECKS` in `sn64.py`.
pub const NO_DIVIDE_CHECKS: &str = "-mno-check-zero-division";

fn is_driver_flag(flag: &str) -> bool {
    flag == NO_DIVIDE_CHECKS
}

/// Each three-operand `div`/`divu`/`rem`/`remu` (and the doubleword `d` forms) as the bare two-operand instruction
/// and its `mflo` (quotient) or `mfhi` (remainder) into the destination. `sn64.py`'s `untrapped_divisions`.
pub fn untrapped_divisions(text: &str) -> String {
    static RE_DIV: OnceLock<Regex> = OnceLock::new();
    let re = RE_DIV.get_or_init(|| {
        Regex::new(r"(?m)^([ \t]*)(d?)(div|rem)(u?)([ \t]+)(\$\w+),[ \t]*(\$\w+),[ \t]*(\$\w+)[ \t]*$")
            .expect("re_div")
    });
    let text = text.replace("\r\n", "\n");
    re.replace_all(&text, |c: &regex::Captures<'_>| {
        let (indent, double, kind, unsigned, space) = (&c[1], &c[2], &c[3], &c[4], &c[5]);
        let (rd, rs, rt) = (&c[6], &c[7], &c[8]);
        let line = format!("{indent}{double}div{unsigned}{space}{rs},{rt}");
        if rd == "$0" || rd == "$zero" {
            return line;
        }
        let mv = if kind == "div" { "mflo" } else { "mfhi" };
        format!("{line}\n{indent}{mv}{space}{rd}")
    })
    .into_owned()
}

/// `__builtin_sn_round_w_s(x)`: a float to 32-bit integer by rounding (`round.w.s`), which cc1n64 never emits. The
/// preprocessor defines it as an `int` cast behind a comment-only volatile `asm`; each such mark in cc1n64's output is
/// dropped and the next `trunc.w.s`/`trunc.w.d` becomes `round.w.s`/`round.w.d`. The same as `sn64.py`'s `ROUND_DEFINE`
/// and `rounded_casts`.
pub const ROUND_DEFINE: &str = "-D__builtin_sn_round_w_s(x)=({ __asm__ volatile(\"#SNROUND\"); (int)(x); })";

/// `__builtin_sn_round_w_s_to(dst, x)`: the rounded float stored in `dst` through an asm whose integer output is the
/// store (`round.w.s $f0,$f0; mfc1 $r,$f0; sh $r,...`), the register shape the cast form cannot give. The same as
/// `sn64.py`'s `ROUND_STORE_DEFINE`.
pub const ROUND_STORE_DEFINE: &str =
    "-D__builtin_sn_round_w_s_to(d,x)=({ float __snr; __asm__(\"round.w.s %1,%1\\n\\tmfc1 %0,%1\" : \"=r\"(d), \"=f\"(__snr) : \"1\"(x)); })";

pub fn rounded_casts(text: &str) -> String {
    static RE_MARK: OnceLock<Regex> = OnceLock::new();
    static RE_TRUNC: OnceLock<Regex> = OnceLock::new();
    let mark = RE_MARK.get_or_init(|| Regex::new(r"(?m)^[ \t]*#APP\n[ \t]*#SNROUND[ \t]*\n[ \t]*#NO_APP\n").expect("re_mark"));
    let trunc = RE_TRUNC.get_or_init(|| Regex::new(r"(?m)^([ \t]*)trunc\.w\.([sd])\b").expect("re_trunc"));
    let text = text.replace("\r\n", "\n");
    let mut out = String::with_capacity(text.len());
    let mut at = 0;
    for m in mark.find_iter(&text) {
        if m.start() < at {
            continue;
        }
        out.push_str(&text[at..m.start()]);
        at = m.end();
        if let Some(c) = trunc.captures_at(&text, at) {
            let whole = c.get(0).expect("whole");
            out.push_str(&text[at..whole.start()]);
            out.push_str(&format!("{}round.w.{}", &c[1], &c[2]));
            at = whole.end();
        }
    }
    out.push_str(&text[at..]);
    out
}

pub fn assembler_input(text: &str) -> String {
    static RE_META: OnceLock<Regex> = OnceLock::new();
    static RE_SEC_RODATA: OnceLock<fancy_regex::Regex> = OnceLock::new();
    static RE_RODATA: OnceLock<Regex> = OnceLock::new();

    let re_meta = RE_META
        .get_or_init(|| Regex::new(r"(?m)^\s*\.(?:version|type|size)\b[^\n]*").expect("re_meta"));
    let re_sec = RE_SEC_RODATA.get_or_init(|| {
        fancy_regex::Regex::new(r#"(?m)^(\s*\.section\s+)["']?\.rodata["']?(?=\s|,|$)"#)
            .expect("re_sec_rodata")
    });
    let re_rodata =
        RE_RODATA.get_or_init(|| Regex::new(r"(?m)^\s*\.rodata\s*$").expect("re_rodata"));

    let step1 = re_meta.replace_all(text, "");
    let step2 = re_sec.replace_all(&step1, "${1}.rdata");
    let step3 = re_rodata.replace_all(&step2, ".rdata");
    step3.replace("\r\n", "\n").replace('\n', "\r\n")
}

/// Match Python's `Path.resolve()` (strict=False): canonicalize the longest existing prefix,
/// then append remaining non-existent components with `.` / `..` normalized.
fn resolve_path(path: &Path, cwd: Option<&Path>) -> std::io::Result<PathBuf> {
    let abs = if path.is_absolute() {
        path.to_path_buf()
    } else if let Some(cwd) = cwd {
        cwd.join(path)
    } else {
        std::env::current_dir()?.join(path)
    };
    if let Ok(canon) = fs::canonicalize(&abs) {
        return Ok(canon);
    }
    let mut existing = abs.clone();
    let mut tail: Vec<OsString> = Vec::new();
    while !existing.exists() {
        let Some(name) = existing.file_name() else {
            break;
        };
        tail.push(name.to_os_string());
        if !existing.pop() {
            break;
        }
    }
    let mut base = fs::canonicalize(&existing).unwrap_or(existing);
    for comp in tail.into_iter().rev() {
        if comp == "." {
            continue;
        } else if comp == ".." {
            base.pop();
        } else {
            base.push(comp);
        }
    }
    // Normalize any remaining `.` / `..` components if `existing` couldn't be canonicalized.
    let mut normalized = PathBuf::new();
    for c in base.components() {
        match c {
            Component::CurDir => {}
            Component::ParentDir => {
                normalized.pop();
            }
            other => normalized.push(other.as_os_str()),
        }
    }
    Ok(normalized)
}

fn is_cpp_source(source: &Path) -> bool {
    source
        .extension()
        .and_then(|e| e.to_str())
        .is_some_and(|ext| matches!(ext.to_ascii_lowercase().as_str(), "cpp" | "cc" | "cxx"))
}

fn is_cpp_flag(flag: &str) -> bool {
    flag.starts_with("-D") || flag.starts_with("-U") || flag.starts_with("-I")
}

fn split_flags(flags: &[String]) -> (Vec<&String>, Vec<&String>) {
    let mut defines = Vec::new();
    let mut compiler_flags = Vec::new();
    for f in flags {
        if is_cpp_flag(f) {
            defines.push(f);
        } else {
            compiler_flags.push(f);
        }
    }
    (defines, compiler_flags)
}

fn check_tools(tools: &[&Path], message_suffix: &str) -> Result<(), String> {
    for tool in tools {
        if !tool.is_file() {
            let name = tool
                .file_name()
                .map(|n| n.to_string_lossy().into_owned())
                .unwrap_or_else(|| tool.display().to_string());
            return Err(format!("Missing {name}: {message_suffix}"));
        }
    }
    Ok(())
}

fn check_elf32_be(output: &Path, err_msg: &str) -> Result<(), String> {
    if !output.is_file() {
        return Err(err_msg.to_string());
    }
    let mut file = File::open(output).map_err(|e| e.to_string())?;
    let mut header = [0u8; 6];
    let n = file.read(&mut header).map_err(|e| e.to_string())?;
    if n < 6 || &header != ELF32_BE_MAGIC {
        return Err(err_msg.to_string());
    }
    Ok(())
}

#[derive(Default)]
struct StepOpts<'a> {
    cwd: Option<&'a Path>,
    deadline: Option<Instant>,
    stopped: Option<&'a AtomicBool>,
    log: Option<&'a File>,
    precomputed_i: Option<&'a [u8]>,
    asm_dedup: Option<&'a dyn Fn([u8; 32]) -> bool>,
    quiet: bool,
}

enum CompileOutcome {
    Assembled(Option<[u8; 32]>),
    AsmDedupHit,
}

enum StepError {
    Failed(String),
    Aborted(String),
}

impl StepError {
    fn into_message(self) -> String {
        match self {
            StepError::Failed(msg) | StepError::Aborted(msg) => msg,
        }
    }
}

impl From<String> for StepError {
    fn from(value: String) -> Self {
        StepError::Failed(value)
    }
}

fn run_step(argv: &[OsString], timeout: Duration, opts: &StepOpts<'_>) -> Result<(), StepError> {
    if argv.is_empty() {
        return Err(StepError::Failed("empty command".into()));
    }
    if opts.stopped.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
        return Err(StepError::Aborted("stopped".into()));
    }
    let start = Instant::now();
    if opts.deadline.is_some_and(|d| start >= d) {
        return Err(StepError::Aborted(format!(
            "Command '{}' timed out",
            argv[0].to_string_lossy()
        )));
    }
    let step_deadline = match opts.deadline {
        Some(d) => d.min(start + timeout),
        None => start + timeout,
    };

    let mut cmd = Command::new(&argv[0]);
    cmd.args(&argv[1..]);
    if let Some(cwd) = opts.cwd {
        cmd.current_dir(cwd);
        crate::compiler_tmp::private_tmp(&mut cmd, cwd);
    }
    if let Some(log) = opts.log {
        let out = log.try_clone().map_err(|e| StepError::Failed(e.to_string()))?;
        let err = log.try_clone().map_err(|e| StepError::Failed(e.to_string()))?;
        cmd.stdin(Stdio::null()).stdout(out).stderr(err);
    } else if opts.quiet {
        cmd.stdin(Stdio::null()).stdout(Stdio::null()).stderr(Stdio::null());
    }

    let mut child = cmd
        .spawn()
        .map_err(|e| StepError::Failed(format!("failed to start {}: {e}", argv[0].to_string_lossy())))?;

    loop {
        match child.try_wait() {
            Ok(Some(status)) => {
                if status.success() {
                    return Ok(());
                }
                return Err(StepError::Failed(format!(
                    "Command '{}' returned non-zero exit status {}.",
                    argv[0].to_string_lossy(),
                    status
                )));
            }
            Ok(None) => {
                if opts.stopped.is_some_and(|flag| flag.load(Ordering::Relaxed)) {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(StepError::Aborted("stopped".into()));
                }
                let now = Instant::now();
                if now >= step_deadline {
                    let _ = child.kill();
                    let _ = child.wait();
                    return Err(StepError::Aborted(format!(
                        "Command '{}' timed out after {} seconds",
                        argv[0].to_string_lossy(),
                        now.saturating_duration_since(start).as_secs()
                    )));
                }
                let elapsed = now.saturating_duration_since(start);
                let sleep_ms = if elapsed < Duration::from_millis(20) { 1 } else { 5 };
                std::thread::sleep(Duration::from_millis(sleep_ms));
            }
            Err(e) => {
                let _ = child.kill();
                let _ = child.wait();
                return Err(StepError::Failed(format!(
                    "failed while waiting for {}: {e}",
                    argv[0].to_string_lossy()
                )));
            }
        }
    }
}

pub(crate) fn lf_to_crlf_bytes(data: &[u8]) -> Vec<u8> {
    let mut out = Vec::with_capacity(data.len() + data.len() / 16);
    for &b in data {
        if b == b'\n' {
            out.push(b'\r');
        }
        out.push(b);
    }
    out
}

fn native_cc1(cc: &Path, source: &Path) -> Option<PathBuf> {
    let (frontend, companion, expected): (&str, &str, &[&str]) = if is_cpp_source(source) {
        (
            "cc1pln64.exe",
            "cc1plus-native",
            &[
                "85e3e9fa05640af67115279a992a616a1a1fec8cf56b2e58191196fbbc51853a",
                "2af528d5351819421e3286550f89cc01c6a8b9d734765c831ed670e27d58974a",
                "b6ddeb966b6df90e9f7ed67f06c7ff338cd3ed87eed7c2a621c1f762cd6b5398",
            ],
        )
    } else {
        (
            "cc1n64.exe",
            "cc1-native",
            &[
                "d90df1028c46d826e37146dbcc3e3385f78c59e05a9ddd952daa94c9ad379d9c",
                "f19bab2b617b50ab949e437284f3e2a6b19fe69e6f2e9d54b2994e801bbb5179",
                "17b0d9dc6a80b2aaec90f912bb442321ec8bc5cecaf7071f5bd187e1d6525d49",
                "b214ac010442ce04d00f6b7dd854a8f057b71a8d1c4348b8a65b0c5b9903b1c6",
            ],
        )
    };
    if !cc.file_name()?.to_str()?.eq_ignore_ascii_case(frontend) {
        return None;
    }
    native_tool(cc, companion, expected)
}

fn native_tool(original: &Path, companion: &str, expected: &[&str]) -> Option<PathBuf> {
    if !cfg!(all(target_os = "macos", target_arch = "aarch64")) {
        return None;
    }
    native_tool_in(original, companion, expected)
}

/// The preserved tool each native companion is installed beside (docs/sn64-compilers.md); `sn64.py`'s `COMPANION_OF`.
const COMPANION_OF: &[(&str, &str)] = &[
    ("cc1-native", "cc1n64.exe"),
    ("cc1plus-native", "cc1pln64.exe"),
    ("cppn64-native", "cppn64.exe"),
    ("asn64-native", "asn64.exe"),
];
/// What every installed toolchain folder holds (`toolchains.MANIFEST`).
const TOOLCHAIN_MANIFEST: &str = ".decompnet-toolchain.json";

fn native_tool_in(original: &Path, companion: &str, expected: &[&str]) -> Option<PathBuf> {
    let digest = sha256_file_hex(original).ok()?;
    if !expected.contains(&digest.as_str()) {
        return None;
    }
    let native = original.with_file_name(companion);
    if native.is_file() {
        return Some(native);
    }
    installed_companion(original, companion, &digest)
}

/// The companion another installed pack keeps beside the very same preserved tool. A pack made of two builds' files
/// (sn-n64-272-0001-as0004: 0001's compilers, 0004's assembler) has none of its own, so every compile ran its
/// frontend under wibo and Rosetta, ~25 launches a second whose Rosetta checks kept ecosystemd and trustd busy,
/// though 0001's and 0004's folders had the native tools for those exact files. `sn64.py`'s `_installed_companion`.
fn installed_companion(original: &Path, companion: &str, digest: &str) -> Option<PathBuf> {
    let folder = original.parent()?;
    if !folder.join(TOOLCHAIN_MANIFEST).is_file() {
        return None;
    }
    let partner = COMPANION_OF.iter().find(|(name, _)| *name == companion)?.1;
    let mut siblings: Vec<PathBuf> = fs::read_dir(folder.parent()?)
        .ok()?
        .filter_map(|entry| entry.ok().map(|entry| entry.path()))
        .collect();
    siblings.sort();
    siblings.into_iter().find_map(|sibling| {
        if sibling == folder || !sibling.join(TOOLCHAIN_MANIFEST).is_file() {
            return None;
        }
        let (native, preserved) = (sibling.join(companion), sibling.join(partner));
        (native.is_file() && preserved.is_file() && sha256_file_hex(&preserved).ok()? == digest).then_some(native)
    })
}

fn remove_output(path: &Path) -> Result<(), StepError> {
    match fs::remove_file(path) {
        Ok(()) => Ok(()),
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => Ok(()),
        Err(error) => Err(StepError::Failed(error.to_string())),
    }
}

fn compile_assembly(
    argv: &mut [OsString],
    cc: &Path,
    source: &Path,
    assembly: &Path,
    opts: &StepOpts<'_>,
) -> Result<(), StepError> {
    run_with_fallback(argv, native_cc1(cc, source), assembly, Some(b""), opts)
}

const ASN278_SHA256: &str = "53e3a9f8b7b9a06c8f5a781f01074441df3469e6bbe2df5438ba4e2d8fcf3819";

const ASN256_0001_SHA256: &str = "bd3a745f4c6948ce2f1637b07c9bef52ae072b1b22db59f973ea3f89e767bc55";

const ASN_0004_SHA256: &str = "1e04e1195f6504fe711c3db67ad94eb50d47f2a0f21e87dbbe20cbac4d83db39";
const ASN_0006_SHA256: &str = "fa347c452077ad88e4a89e8a25eda60a464750622f4098032cf30242f978e693";
const NATIVE_ASN_HASHES: &[&str] = &[ASN278_SHA256, ASN256_0001_SHA256, ASN_0004_SHA256, ASN_0006_SHA256];

fn valid_native_output(output: &Path, magic: Option<&[u8]>) -> bool {
    let Some(magic) = magic else {
        // A translation unit with no enabled tokens can preprocess to an empty file.
        return output.is_file();
    };
    let Ok(mut file) = File::open(output) else {
        return false;
    };
    if !file.metadata().is_ok_and(|m| m.is_file() && m.len() > magic.len() as u64) {
        return false;
    }
    let mut header = [0; 4];
    file.read_exact(&mut header[..magic.len()]).is_ok() && &header[..magic.len()] == magic
}

fn run_with_fallback(
    argv: &mut [OsString],
    native: Option<PathBuf>,
    output: &Path,
    magic: Option<&[u8]>,
    opts: &StepOpts<'_>,
) -> Result<(), StepError> {
    if let Some(native) = native {
        remove_output(output)?;
        let runner = std::mem::replace(&mut argv[0], native.into_os_string());
        match run_step(argv, native_timeout(opts.deadline), opts) {
            Ok(()) if valid_native_output(output, magic) => return Ok(()),
            // Only a stop or the whole compile's deadline ends it here: a native tool out of its own share of the
            // time falls back like one that failed.
            Err(error @ StepError::Aborted(_))
                if opts.stopped.is_some_and(|flag| flag.load(Ordering::Relaxed))
                    || opts.deadline.is_some_and(|d| Instant::now() >= d) =>
            {
                return Err(error)
            }
            _ => {}
        }
        argv[0] = runner;
        remove_output(output)?;
    }
    run_step(argv, STEP_TIMEOUT, opts)
}

const CPP281_SHA256: &str = "277f1db571ab963df68a07af8b128995493208776dd68a69979809e45d912595";

const CPP272_0006_SHA256: &str = "c319b3e5e31496df543d4b9f2e698e1a772cb576640afbff233df18167098904";

fn preprocess_original(
    cpp: &Path,
    runner: &Path,
    reconstructed: Option<&Path>,
    arguments: Vec<OsString>,
    output: &Path,
    opts: &StepOpts<'_>,
) -> Result<(), StepError> {
    let exact = native_tool(cpp, "cppn64-native", &[CPP281_SHA256, CPP272_0001_SHA256, CPP272_0006_SHA256]);
    if exact.is_none() {
        if let Some(native) = native_cpp(cpp, reconstructed) {
            let mut argv = vec![native.into_os_string()];
            argv.extend(arguments);
            run_step(&argv, STEP_TIMEOUT, opts)?;
            // The reconstructed preprocessor writes LF, unlike the original and its static recompilation.
            let data = fs::read(output).map_err(|e| e.to_string())?;
            return fs::write(output, lf_to_crlf_bytes(&data)).map_err(|e| e.to_string().into());
        }
    }
    let mut argv = vec![runner.as_os_str().to_os_string(), cpp.as_os_str().to_os_string()];
    argv.extend(arguments);
    run_with_fallback(&mut argv, exact, output, None, opts)
}

#[allow(clippy::too_many_arguments)]
fn compile_source(
    cc: &Path,
    cpp: &Path,
    assembler: &Path,
    converter: &Path,
    runner: &Path,
    source: &Path,
    output: &Path,
    include: &Path,
    flags: &[String],
    native: Option<&Path>,
    opts: &StepOpts<'_>,
) -> Result<CompileOutcome, StepError> {
    check_tools(
        &[cc, cpp, assembler, converter, runner],
        "reinstall the SN64 toolchain and its converter in Compilers & tools.",
    )?;

    // ASN under wibo misreads relative paths in exported repository builds.
    let source = resolve_path(source, opts.cwd).map_err(|e| e.to_string())?;
    let output = resolve_path(output, opts.cwd).map_err(|e| e.to_string())?;
    let include = resolve_path(include, opts.cwd).map_err(|e| e.to_string())?;

    let preprocessed = output.with_extension("sn.i");
    let assembly = output.with_extension("sn.s");
    let obj = output.with_extension("sn.obj");

    let (defines, mut compiler_flags) = split_flags(flags);
    compiler_flags.retain(|f| !is_driver_flag(f));
    let no_divide_checks = flags.iter().any(|f| f == NO_DIVIDE_CHECKS);
    let cxx = is_cpp_source(&source)
        && cc
            .file_name()
            .and_then(|n| n.to_str())
            .is_some_and(|n| n.eq_ignore_ascii_case("cc1pln64.exe"));

    if let (false, Some(precomputed)) = (cxx, opts.precomputed_i) {
        fs::write(&preprocessed, precomputed).map_err(|e| e.to_string())?;
    } else {
        let mut arguments: Vec<OsString> = Vec::with_capacity(12 + defines.len());
        arguments.push("-P".into());
        arguments.push("-undef".into());
        arguments.push("-nostdinc".into());
        if cxx {
            arguments.push("-D_LANGUAGE_C_PLUS_PLUS".into());
            arguments.push("-D__cplusplus=1".into());
        } else {
            arguments.push("-D_LANGUAGE_C".into());
        }
        arguments.push("-D__GNUC__=2".into());
        arguments.push(ROUND_DEFINE.into());
        arguments.push(ROUND_STORE_DEFINE.into());
        let mut inc_flag = OsString::from("-I");
        inc_flag.push(include.as_os_str());
        arguments.push(inc_flag);
        for d in &defines {
            arguments.push(OsString::from(d.as_str()));
        }
        arguments.push(source.as_os_str().to_os_string());
        arguments.push("-o".into());
        arguments.push(preprocessed.as_os_str().to_os_string());

        preprocess_original(cpp, runner, if cxx { None } else { native }, arguments, &preprocessed, opts)?;
    }

    let mut cc_argv: Vec<OsString> = Vec::with_capacity(6 + compiler_flags.len());
    cc_argv.push(runner.as_os_str().to_os_string());
    cc_argv.push(cc.as_os_str().to_os_string());
    cc_argv.push("-quiet".into());
    for f in &compiler_flags {
        cc_argv.push(OsString::from(f.as_str()));
    }
    cc_argv.push(preprocessed.as_os_str().to_os_string());
    cc_argv.push("-o".into());
    cc_argv.push(assembly.as_os_str().to_os_string());
    compile_assembly(&mut cc_argv, cc, &source, &assembly, opts)?;

    let asm_bytes = fs::read(&assembly).map_err(|e| e.to_string())?;
    let asm_text = String::from_utf8_lossy(&asm_bytes);
    let asm_text = if asm_text.contains("#SNROUND") { rounded_casts(&asm_text) } else { asm_text.into_owned() };
    let converted = if no_divide_checks {
        assembler_input(&untrapped_divisions(&asm_text))
    } else {
        assembler_input(&asm_text)
    };
    let asm_hash = if !cxx {
        if let Some(check) = opts.asm_dedup {
            let hash = hash_normalized_asm(&converted);
            if check(hash) {
                return Ok(CompileOutcome::AsmDedupHit);
            }
            Some(hash)
        } else {
            None
        }
    } else {
        None
    };
    fs::write(&assembly, converted.as_bytes()).map_err(|e| e.to_string())?;

    let mut as_argv: Vec<OsString> = vec![
        runner.as_os_str().to_os_string(),
        assembler.as_os_str().to_os_string(),
        "-mips3".into(),
        "-I".into(),
        include.as_os_str().to_os_string(),
        "-o".into(),
        obj.as_os_str().to_os_string(),
        assembly.as_os_str().to_os_string(),
    ];
    let native = native_tool(assembler, "asn64-native", NATIVE_ASN_HASHES);
    run_with_fallback(&mut as_argv, native, &obj, Some(b"LNK\x02"), opts)?;

    let conv_argv: Vec<OsString> = vec![
        converter.as_os_str().to_os_string(),
        obj.as_os_str().to_os_string(),
        "-o".into(),
        output.as_os_str().to_os_string(),
        "-b".into(),
        "-n".into(),
    ];
    run_step(&conv_argv, STEP_TIMEOUT, opts)?;

    check_elf32_be(
        &output,
        "The SN64 converter did not produce a big-endian ELF32 object.",
    )?;
    Ok(CompileOutcome::Assembled(asm_hash))
}

#[allow(clippy::too_many_arguments)]
fn compile_native_source(
    cc: &Path,
    cpp: &Path,
    assembler: &Path,
    wrapper: &Path,
    python: &str,
    source: &Path,
    output: &Path,
    include: &Path,
    flags: &[String],
    opts: &StepOpts<'_>,
) -> Result<(), StepError> {
    check_tools(
        &[cc, cpp, assembler, wrapper],
        "reinstall the reconstructed SN64 toolchain and dependencies.",
    )?;

    let (defines, compiler_flags) = split_flags(flags);
    let preprocessed = output.with_extension("sn.i");
    let assembly = output.with_extension("sn.s");

    let mut inc_flag = OsString::from("-I");
    inc_flag.push(include.as_os_str());

    if let Some(precomputed) = opts.precomputed_i {
        fs::write(&preprocessed, precomputed).map_err(|e| e.to_string())?;
    } else {
        let mut cpp_argv: Vec<OsString> = Vec::with_capacity(11 + defines.len());
        cpp_argv.push(cpp.as_os_str().to_os_string());
        cpp_argv.push("-P".into());
        cpp_argv.push("-undef".into());
        cpp_argv.push("-nostdinc".into());
        cpp_argv.push("-D_LANGUAGE_C".into());
        cpp_argv.push("-D__GNUC__=2".into());
        cpp_argv.push(inc_flag.clone());
        for d in &defines {
            cpp_argv.push(OsString::from(d.as_str()));
        }
        cpp_argv.push(source.as_os_str().to_os_string());
        cpp_argv.push("-o".into());
        cpp_argv.push(preprocessed.as_os_str().to_os_string());
        run_step(&cpp_argv, STEP_TIMEOUT, opts)?;
    }

    let mut cc_argv: Vec<OsString> = Vec::with_capacity(5 + compiler_flags.len());
    cc_argv.push(cc.as_os_str().to_os_string());
    cc_argv.push("-quiet".into());
    for f in &compiler_flags {
        cc_argv.push(OsString::from(f.as_str()));
    }
    cc_argv.push(preprocessed.as_os_str().to_os_string());
    cc_argv.push("-o".into());
    cc_argv.push(assembly.as_os_str().to_os_string());
    run_step(&cc_argv, STEP_TIMEOUT, opts)?;

    let small = flags
        .iter()
        .rev()
        .find(|f| f.starts_with("-G"))
        .map(String::as_str)
        .unwrap_or("-G0");

    let wrap_argv: Vec<OsString> = vec![
        OsString::from(python),
        wrapper.as_os_str().to_os_string(),
        assembler.as_os_str().to_os_string(),
        "-EB".into(),
        "-mips3".into(),
        OsString::from(small),
        inc_flag,
        "-o".into(),
        output.as_os_str().to_os_string(),
        assembly.as_os_str().to_os_string(),
    ];
    run_step(&wrap_argv, STEP_TIMEOUT, opts)?;

    check_elf32_be(
        output,
        "The SN64 compatibility assembler did not produce a big-endian ELF32 object.",
    )?;
    Ok(())
}

#[allow(clippy::too_many_arguments)]
fn compile_gcc_source(
    gcc: &Path,
    assembler: &Path,
    converter: &Path,
    runner: &Path,
    source: &Path,
    output: &Path,
    include: &Path,
    flags: &[String],
    opts: &StepOpts<'_>,
) -> Result<(), StepError> {
    check_tools(
        &[gcc, assembler, converter, runner],
        "reinstall the GCC/SN pairing and its dependencies.",
    )?;

    // ASN under wibo must receive absolute host/guest paths in exported relative builds.
    let source = resolve_path(source, opts.cwd).map_err(|e| e.to_string())?;
    let output = resolve_path(output, opts.cwd).map_err(|e| e.to_string())?;
    let include = resolve_path(include, opts.cwd).map_err(|e| e.to_string())?;

    let assembly = output.with_extension("sn.s");
    let obj = output.with_extension("sn.obj");

    let mut b_flag = OsString::from("-B");
    let parent = gcc.parent().unwrap_or_else(|| Path::new("."));
    b_flag.push(parent.as_os_str());
    b_flag.push("/");

    let mut inc_flag = OsString::from("-I");
    inc_flag.push(include.as_os_str());

    let mut gcc_argv: Vec<OsString> = Vec::with_capacity(7 + flags.len());
    gcc_argv.push(gcc.as_os_str().to_os_string());
    gcc_argv.push(b_flag);
    gcc_argv.push("-S".into());
    for f in flags {
        gcc_argv.push(OsString::from(f.as_str()));
    }
    gcc_argv.push(inc_flag);
    gcc_argv.push(source.as_os_str().to_os_string());
    gcc_argv.push("-o".into());
    gcc_argv.push(assembly.as_os_str().to_os_string());
    run_step(&gcc_argv, STEP_TIMEOUT, opts)?;

    let asm_text = fs::read_to_string(&assembly).map_err(|e| e.to_string())?;
    let converted = assembler_input(&asm_text);
    fs::write(&assembly, converted.as_bytes()).map_err(|e| e.to_string())?;

    let mut as_argv: Vec<OsString> = vec![
        runner.as_os_str().to_os_string(),
        assembler.as_os_str().to_os_string(),
        "-mips3".into(),
        "-I".into(),
        include.as_os_str().to_os_string(),
        "-o".into(),
        obj.as_os_str().to_os_string(),
        assembly.as_os_str().to_os_string(),
    ];
    let native = native_tool(assembler, "asn64-native", NATIVE_ASN_HASHES);
    run_with_fallback(&mut as_argv, native, &obj, Some(b"LNK\x02"), opts)?;

    let conv_argv: Vec<OsString> = vec![
        converter.as_os_str().to_os_string(),
        obj.as_os_str().to_os_string(),
        "-o".into(),
        output.as_os_str().to_os_string(),
        "-b".into(),
        "-n".into(),
    ];
    run_step(&conv_argv, STEP_TIMEOUT, opts)?;

    check_elf32_be(
        &output,
        "The GCC/SN pairing did not produce a big-endian ELF32 object.",
    )?;
    Ok(())
}

fn dispatch(args: &CliArgs, opts: &StepOpts<'_>) -> Result<CompileOutcome, StepError> {
    if let Some(gcc) = &args.gcc {
        let (Some(assembler), Some(converter), Some(runner)) =
            (&args.assembler, &args.converter, &args.runner)
        else {
            return Err(StepError::Failed("The GCC/SN pairing needs its assembler, converter and runner.".into()));
        };
        compile_gcc_source(
            gcc,
            assembler,
            converter,
            runner,
            &args.source,
            &args.output,
            &args.include,
            &args.flags,
            opts,
        )
        .map(|()| CompileOutcome::Assembled(None))
    } else if args.cc.is_none() || args.cpp.is_none() || args.assembler.is_none() {
        Err(StepError::Failed("The SN64 profile needs its compiler, preprocessor and assembler.".into()))
    } else if args.native {
        let Some(wrapper) = &args.wrapper else {
            return Err(StepError::Failed("The reconstructed SN64 profile needs its pinned assembler wrapper.".into()));
        };
        let python = args.python.as_deref().unwrap_or("python3");
        compile_native_source(
            args.cc.as_ref().unwrap(),
            args.cpp.as_ref().unwrap(),
            args.assembler.as_ref().unwrap(),
            wrapper,
            python,
            &args.source,
            &args.output,
            &args.include,
            &args.flags,
            opts,
        )
        .map(|()| CompileOutcome::Assembled(None))
    } else {
        let (Some(converter), Some(runner)) = (&args.converter, &args.runner) else {
            return Err(StepError::Failed("The original SN64 profile needs its converter and runner.".into()));
        };
        let frontend = if let Some(cxx) = &args.cxx {
            if is_cpp_source(&args.source) {
                cxx.as_path()
            } else {
                args.cc.as_deref().unwrap()
            }
        } else {
            args.cc.as_deref().unwrap()
        };
        compile_source(
            frontend,
            args.cpp.as_deref().unwrap(),
            args.assembler.as_deref().unwrap(),
            converter,
            runner,
            &args.source,
            &args.output,
            &args.include,
            &args.flags,
            args.native_cpp.as_deref(),
            opts,
        )
    }
}

/// Outcome of running the SN64 driver directly inside `deep_judge.rs` without spawning a child `decomp-mcp-gateway sn64`.
pub enum InProcessOutcome {
    Ok { asm_hash: Option<[u8; 32]> },
    AsmDedupHit,
    Failed { retry: bool, message: String },
}

/// Run the SN64 driver in-process on the caller's thread, writing child stdout/stderr and driver diagnostics to `log`,
/// resolving relative paths against `cwd`, and honoring `deadline` and `stopped`.
pub fn run_in_process(
    args: &[String],
    cwd: &Path,
    deadline: Instant,
    stopped: &AtomicBool,
    log: &File,
) -> InProcessOutcome {
    run_in_process_with_opts(args, cwd, deadline, stopped, log, None, None)
}

/// Like `run_in_process`, optionally supplying pre-preprocessed `.sn.i` bytes to skip invoking `cpp` on C sources.
pub fn run_in_process_with_i(
    args: &[String],
    cwd: &Path,
    deadline: Instant,
    stopped: &AtomicBool,
    log: &File,
    precomputed_i: Option<&[u8]>,
) -> InProcessOutcome {
    run_in_process_with_opts(args, cwd, deadline, stopped, log, precomputed_i, None)
}

/// Like `run_in_process_with_i`, also allowing an optional assembly-output dedup check after `cc1n64.exe` + `assembler_input`
/// so identical assembly skips `wibo asn64.exe` and `psyq-obj-parser`.
pub fn run_in_process_with_opts(
    args: &[String],
    cwd: &Path,
    deadline: Instant,
    stopped: &AtomicBool,
    log: &File,
    precomputed_i: Option<&[u8]>,
    asm_dedup: Option<&dyn Fn([u8; 32]) -> bool>,
) -> InProcessOutcome {
    let write_err = |msg: &str| {
        if let Ok(mut f) = log.try_clone() {
            let _ = writeln!(f, "SN64 compilation failed: {msg}");
        }
    };
    match parse_args(args) {
        Ok(ParseOutcome::Help) => InProcessOutcome::Failed {
            retry: false,
            message: "unexpected --help".into(),
        },
        Ok(ParseOutcome::Run(parsed)) => {
            let opts = StepOpts {
                cwd: Some(cwd),
                deadline: Some(deadline),
                stopped: Some(stopped),
                log: Some(log),
                precomputed_i,
                asm_dedup,
                quiet: false,
            };
            match dispatch(&parsed, &opts) {
                Ok(CompileOutcome::Assembled(asm_hash)) => InProcessOutcome::Ok { asm_hash },
                Ok(CompileOutcome::AsmDedupHit) => InProcessOutcome::AsmDedupHit,
                Err(StepError::Failed(msg)) => {
                    write_err(&msg);
                    InProcessOutcome::Failed { retry: true, message: msg }
                }
                Err(StepError::Aborted(msg)) => {
                    write_err(&msg);
                    InProcessOutcome::Failed { retry: false, message: msg }
                }
            }
        }
        Err(msg) => {
            write_err(&msg);
            InProcessOutcome::Failed { retry: true, message: msg }
        }
    }
}

/// Pre-preprocess `prelude_source` (`plan.prelude + #include "context.h" + #line ...`) once per turn for in-process SN64 C compiles,
/// and collect all `#define` macro names in scope via `cpp -dM`. Returns `None` if this SN64 mode is ineligible or probing fails.
pub(crate) fn prepare_prelude(
    args: &[String],
    prelude_source: &str,
    cwd: &Path,
    probe_dir: &Path,
    deadline: Instant,
    stopped: &AtomicBool,
) -> Option<crate::deep_judge::PreprocessedPrelude> {
    let Ok(ParseOutcome::Run(parsed)) = parse_args(args) else {
        return None;
    };
    if parsed.gcc.is_some() || is_cpp_source(&parsed.source) {
        return None;
    }
    let cpp = parsed.cpp.as_deref()?;
    if !cpp.is_file() {
        return None;
    }
    let include = resolve_path(&parsed.include, Some(cwd)).ok()?;
    fs::create_dir_all(probe_dir).ok()?;
    struct Cleanup<'a>(&'a Path);
    impl Drop for Cleanup<'_> {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(self.0);
        }
    }
    let _cleanup = Cleanup(probe_dir);

    let probe_src = resolve_path(&probe_dir.join("prelude.c"), Some(cwd)).ok()?;
    let probe_i = resolve_path(&probe_dir.join("prelude.sn.i"), Some(cwd)).ok()?;
    let probe_dm = resolve_path(&probe_dir.join("macros.txt"), Some(cwd)).ok()?;
    fs::write(&probe_src, prelude_source).ok()?;

    let (defines, _) = split_flags(&parsed.flags);
    let mut base_args: Vec<OsString> = Vec::with_capacity(12 + defines.len());
    base_args.push("-P".into());
    base_args.push("-undef".into());
    base_args.push("-nostdinc".into());
    base_args.push("-D_LANGUAGE_C".into());
    base_args.push("-D__GNUC__=2".into());
    base_args.push(ROUND_DEFINE.into());
    base_args.push(ROUND_STORE_DEFINE.into());
    let mut inc_flag = OsString::from("-I");
    inc_flag.push(include.as_os_str());
    base_args.push(inc_flag);
    for d in &defines {
        base_args.push(OsString::from(d.as_str()));
    }

    let opts = StepOpts {
        cwd: Some(cwd),
        deadline: Some(deadline),
        stopped: Some(stopped),
        log: None,
        precomputed_i: None,
        asm_dedup: None,
        quiet: true,
    };

    let preprocess = |extra: Option<&str>, out_path: &Path| -> Option<()> {
        let mut arguments = Vec::with_capacity(base_args.len() + 4);
        if let Some(flag) = extra {
            arguments.push(flag.into());
        }
        arguments.extend(base_args.iter().cloned());
        arguments.push(probe_src.as_os_str().to_os_string());
        arguments.push("-o".into());
        arguments.push(out_path.as_os_str().to_os_string());

        if parsed.native {
            let mut argv = Vec::with_capacity(1 + arguments.len());
            argv.push(cpp.as_os_str().to_os_string());
            argv.extend(arguments);
            run_step(&argv, STEP_TIMEOUT, &opts).ok()
        } else {
            let runner = parsed.runner.as_deref()?;
            if !runner.is_file() {
                return None;
            }
            preprocess_original(cpp, runner, parsed.native_cpp.as_deref(), arguments, out_path, &opts).ok()
        }
    };

    // 1. Preprocess prelude -> prelude.sn.i
    preprocess(None, &probe_i)?;
    let prelude_bytes = fs::read(&probe_i).ok()?;

    // 2. Collect all defined macro names via `-dM`
    preprocess(Some("-dM"), &probe_dm)?;
    let dm_bytes = fs::read(&probe_dm).ok()?;
    let macros = crate::deep_judge::parse_defined_macros(&dm_bytes);

    Some(crate::deep_judge::PreprocessedPrelude::new(prelude_bytes, None, macros, !parsed.native))
}

fn caller_deadline() -> Option<Instant> {
    let seconds: f64 = std::env::var(CALLER_TIMEOUT).ok()?.parse().ok()?;
    Instant::now().checked_add(Duration::try_from_secs_f64(seconds).ok()?)
}

pub fn serve(args: &[String]) -> i32 {
    match parse_args(args) {
        Ok(ParseOutcome::Help) => {
            print!("{HELP_TEXT}");
            0
        }
        Ok(ParseOutcome::Run(parsed)) => match dispatch(&parsed, &StepOpts { deadline: caller_deadline(), ..StepOpts::default() }) {
            Ok(_) => 0,
            Err(error) => {
                eprintln!("SN64 compilation failed: {}", error.into_message());
                1
            }
        },
        Err(error) => {
            eprintln!("SN64 compilation failed: {error}");
            2
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[cfg(unix)]
    #[test]
    fn a_hanging_native_tool_falls_back_within_the_deadline() {
        use std::os::unix::fs::PermissionsExt;
        let dir = std::env::temp_dir().join(format!("decomp_sn64_hang_{}", std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let script = |name: &str, body: &str| {
            let path = dir.join(name);
            fs::write(&path, format!("#!/bin/sh\n{body}\n")).unwrap();
            fs::set_permissions(&path, fs::Permissions::from_mode(0o755)).unwrap();
            path
        };
        let native = script("cc1-native", "exec sleep 60");
        let runner = script("wibo", "echo assembly > \"$2\"");
        let output = dir.join("out.s");
        let mut argv = vec![runner.into_os_string(), output.clone().into_os_string()];
        // The original is called as `runner original args...`; the native one as `native original args...`.
        argv.insert(1, "cc1n64.exe".into());
        let deadline = Instant::now() + Duration::from_secs(5);
        let opts = StepOpts { deadline: Some(deadline), ..StepOpts::default() };
        let result = run_with_fallback(&mut argv, Some(native), &output, Some(b""), &opts);
        assert!(result.is_ok());
        assert!(Instant::now() < deadline);
        fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn a_pack_without_companions_uses_another_installed_packs_for_the_same_tools() {
        let root = std::env::temp_dir().join(format!("decomp_sn64_siblings_{}", std::process::id()));
        let _ = fs::remove_dir_all(&root);
        let pack = |name: &str, files: &[(&str, &[u8])]| {
            let folder = root.join(name);
            fs::create_dir_all(&folder).unwrap();
            fs::write(folder.join(TOOLCHAIN_MANIFEST), "{}").unwrap();
            for (file, content) in files {
                fs::write(folder.join(file), content).unwrap();
            }
            folder
        };
        let combined = pack(
            "sn-n64-272-0001-as0004",
            &[("cc1n64.exe", b"cc1 0001"), ("cppn64.exe", b"cpp 0001"), ("asn64-0004.exe", b"asn 0004")],
        );
        let p0001 = pack("sn-n64-272-0001", &[("cc1n64.exe", b"cc1 0001"), ("cc1-native", b""), ("cppn64.exe", b"cpp 0001")]);
        let p0004 = pack("sn-n64-272-0004", &[("asn64.exe", b"asn 0004"), ("asn64-native", b"")]);
        pack("sn-n64-272-0006", &[("cc1n64.exe", b"cc1 0006"), ("cc1-native", b""), ("asn64.exe", b"asn 0006"), ("asn64-native", b"")]);
        let hex = |data: &[u8]| Sha256::digest(data).iter().map(|b| format!("{b:02x}")).collect::<String>();
        let (cc1, cpp, asn) = (hex(b"cc1 0001"), hex(b"cpp 0001"), hex(b"asn 0004"));

        assert_eq!(native_tool_in(&combined.join("cc1n64.exe"), "cc1-native", &[&cc1]), Some(p0001.join("cc1-native")));
        assert_eq!(native_tool_in(&combined.join("asn64-0004.exe"), "asn64-native", &[&asn]), Some(p0004.join("asn64-native")));
        assert_eq!(native_tool_in(&combined.join("cppn64.exe"), "cppn64-native", &[&cpp]), None);
        assert_eq!(native_tool_in(&combined.join("cc1n64.exe"), "cc1-native", &[&hex(b"other")]), None);
        let loose = root.join("loose");
        fs::create_dir_all(&loose).unwrap();
        fs::write(loose.join("cc1n64.exe"), b"cc1 0001").unwrap();
        assert_eq!(installed_companion(&loose.join("cc1n64.exe"), "cc1-native", &cc1), None);
        fs::remove_dir_all(&root).unwrap();
    }

    fn s(items: &[&str]) -> Vec<String> {
        items.iter().map(|v| (*v).to_string()).collect()
    }

    #[test]
    fn assembler_input_strips_metadata_and_normalizes_crlf() {
        let text = ".version \"2.7\"\n.type probe,@function\n.size probe,8\n.ent probe\nprobe:\n j $31\n nop\n.end probe\n";
        let converted = assembler_input(text);
        assert!(!converted.contains(".version"));
        assert!(!converted.contains(".size"));
        assert!(!converted.contains(".type"));
        assert!(converted.contains(".ent probe\r\n"));
        assert!(converted.contains("j $31\r\n"));
        assert!(!converted.replace("\r\n", "").contains('\n'));
    }

    #[test]
    fn assembler_input_rewrites_rodata_sections_only() {
        let asm = ".section .rodata\n.rodata\n.section \".rodata\", \"a\"\n  .section '.rodata'\n  .rodata  \njtbl:\n.word .L1\n.text\n.L1:\nj $31\nnop\n# .rodata is data, not an identifier replacement\n.section .rodata.str1.4\n";
        let converted = assembler_input(asm);
        assert!(converted.contains(".section .rdata\r\n"));
        assert!(converted.contains("\r\n.rdata\r\n"));
        assert!(converted.contains(".section .rdata, \"a\"\r\n"));
        assert!(converted.contains("  .section .rdata\r\n"));
        assert!(converted.contains("# .rodata is data"));
        // `.rodata.str1.4` is not followed by whitespace, comma, or end-of-line: untouched
        assert!(converted.contains(".section .rodata.str1.4\r\n"));
    }

    #[test]
    fn parse_args_help() {
        assert_eq!(parse_args(&s(&["--help"])).unwrap(), ParseOutcome::Help);
        assert_eq!(parse_args(&s(&["-h"])).unwrap(), ParseOutcome::Help);
    }

    #[test]
    fn parse_args_original_sn64_mode() {
        let argv = s(&[
            "--cc",
            "/t/cc1n64.exe",
            "--cxx",
            "/t/cc1pln64.exe",
            "--cpp",
            "/t/cppn64.exe",
            "--native-cpp",
            "",
            "--assembler",
            "/t/asn64.exe",
            "--converter",
            "/t/psyq-obj-parser",
            "--runner",
            "/t/wibo",
            "src/a.c",
            "build/a.o",
            "include",
            "-O2",
            "-G0",
            "-DTEST=1",
        ]);
        let ParseOutcome::Run(parsed) = parse_args(&argv).unwrap() else {
            panic!("expected Run");
        };
        assert_eq!(parsed.cc, Some(PathBuf::from("/t/cc1n64.exe")));
        assert_eq!(parsed.cxx, Some(PathBuf::from("/t/cc1pln64.exe")));
        assert_eq!(parsed.cpp, Some(PathBuf::from("/t/cppn64.exe")));
        assert_eq!(parsed.native_cpp, None);
        assert_eq!(parsed.assembler, Some(PathBuf::from("/t/asn64.exe")));
        assert_eq!(parsed.converter, Some(PathBuf::from("/t/psyq-obj-parser")));
        assert_eq!(parsed.runner, Some(PathBuf::from("/t/wibo")));
        assert!(!parsed.native);
        assert_eq!(parsed.source, PathBuf::from("src/a.c"));
        assert_eq!(parsed.output, PathBuf::from("build/a.o"));
        assert_eq!(parsed.include, PathBuf::from("include"));
        assert_eq!(parsed.flags, s(&["-O2", "-G0", "-DTEST=1"]));
    }

    #[test]
    fn parse_args_native_mode() {
        let argv = s(&[
            "--python",
            "/opt/py312",
            "--native",
            "--cc",
            "/t/cc1",
            "--cpp",
            "/t/cpp",
            "--assembler",
            "/t/as",
            "--wrapper",
            "/t/modern-asn64.py",
            "probe.c",
            "probe.o",
            "inc",
            "-O2",
            "-G8",
        ]);
        let ParseOutcome::Run(parsed) = parse_args(&argv).unwrap() else {
            panic!("expected Run");
        };
        assert!(parsed.native);
        assert_eq!(parsed.python.as_deref(), Some("/opt/py312"));
        assert_eq!(parsed.wrapper, Some(PathBuf::from("/t/modern-asn64.py")));
        assert_eq!(parsed.flags, s(&["-O2", "-G8"]));
    }

    #[test]
    fn parse_args_gcc_mode() {
        let argv = s(&[
            "--gcc",
            "/t/gcc",
            "--assembler",
            "/t/asn64.exe",
            "--converter",
            "/t/psyq-obj-parser",
            "--runner",
            "/t/wibo",
            "probe.c",
            "probe.o",
            "inc",
            "-O2",
            "-mips3",
        ]);
        let ParseOutcome::Run(parsed) = parse_args(&argv).unwrap() else {
            panic!("expected Run");
        };
        assert_eq!(parsed.gcc, Some(PathBuf::from("/t/gcc")));
        assert_eq!(parsed.flags, s(&["-O2", "-mips3"]));
    }

    #[test]
    fn native_cpp_checks_macos_and_sha256() {
        let dir = std::env::temp_dir().join(format!("sn64-test-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let compared = dir.join("cppn64.exe");
        let other = dir.join("other.exe");
        let native = dir.join("cpp");
        fs::write(&compared, b"compared build").unwrap();
        fs::write(&other, b"another build").unwrap();
        fs::write(&native, b"native").unwrap();
        let expected_hash = sha256_file_hex(&compared).unwrap();
        let hashes = [expected_hash.as_str()];

        assert_eq!(
            native_cpp_with(&compared, Some(&native), true, &hashes),
            Some(native.clone())
        );
        assert_eq!(native_cpp_with(&other, Some(&native), true, &hashes), None);
        assert_eq!(native_cpp_with(&compared, None, true, &hashes), None);
        assert_eq!(
            native_cpp_with(&compared, Some(&dir.join("missing")), true, &hashes),
            None
        );
        assert_eq!(native_cpp_with(&compared, Some(&native), false, &hashes), None);

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn elf32_be_header_validation() {
        let dir = std::env::temp_dir().join(format!("sn64-elf-{}", std::process::id()));
        let _ = fs::create_dir_all(&dir);
        let good = dir.join("good.o");
        let bad_le = dir.join("bad_le.o");
        let short = dir.join("short.o");
        let missing = dir.join("missing.o");

        fs::write(&good, b"\x7fELF\x01\x02\x01\x00").unwrap();
        fs::write(&bad_le, b"\x7fELF\x01\x01\x01\x00").unwrap();
        fs::write(&short, b"\x7fELF").unwrap();

        assert!(check_elf32_be(&good, "bad").is_ok());
        assert!(check_elf32_be(&bad_le, "bad").is_err());
        assert!(check_elf32_be(&short, "bad").is_err());
        assert!(check_elf32_be(&missing, "bad").is_err());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn lf_to_crlf_matches_python_replace() {
        assert_eq!(
            lf_to_crlf_bytes(b"int probe(void)\n{return 0;}\n"),
            b"int probe(void)\r\n{return 0;}\r\n"
        );
    }

    #[test]
    fn untrapped_divisions_writes_the_two_operand_instruction_and_its_move() {
        let text = "\tdiv\t$2,$4,$5\r\n\tmfhi\t$3\n\tdivu\t$2,$4,$5\n\trem\t$6,$7,$8\n\tremu\t$9,$10,$11\n\
                    \tddivu\t$2,$4,$5\n\tdiv\t$0,$4,$5\n\tdiv.s\t$f0,$f2,$f4\n\tdivu\t$4,$5\n";
        assert_eq!(
            untrapped_divisions(text),
            "\tdiv\t$4,$5\n\tmflo\t$2\n\tmfhi\t$3\n\tdivu\t$4,$5\n\tmflo\t$2\n\tdiv\t$7,$8\n\tmfhi\t$6\n\
             \tdivu\t$10,$11\n\tmfhi\t$9\n\tddivu\t$4,$5\n\tmflo\t$2\n\tdiv\t$4,$5\n\
             \tdiv.s\t$f0,$f2,$f4\n\tdivu\t$4,$5\n"
        );
        assert!(is_driver_flag("-mno-check-zero-division") && !is_driver_flag("-mfp32"));
    }

    #[test]
    fn rounded_casts_turns_the_next_truncation_into_a_round() {
        let text = "\tlwc1\t$f0,0($4)\n#APP\n#SNROUND\n#NO_APP\n\ttrunc.w.s\t$f2,$f0\n\ttrunc.w.d\t$f4,$f0\n";
        assert_eq!(rounded_casts(text), "\tlwc1\t$f0,0($4)\n\tround.w.s\t$f2,$f0\n\ttrunc.w.d\t$f4,$f0\n");
    }
}
