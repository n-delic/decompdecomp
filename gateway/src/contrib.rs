//! `match`: help match a game on decompile.wtf with no decompdecomp install, from your own ROM.
//!
//! `match setup --rom PATH` hashes the ROM (in .z64 byte order, as the app names a game), checks the site lists
//! open functions for it, signs in through GitHub's device flow (the site's session, never GitHub's token, is
//! kept), and installs the pinned compilers the game's work file names (toolchains.toml, checked by SHA-256).
//! `match serve` is a stdio MCP server for an agent (Claude Code, Codex): it claims functions on the site, cuts
//! their code from the user's own ROM, compiles candidate C with the pinned compiler, links it at the function's
//! address with the app's own linker (`mips_rom`) and scores it with the app's judge (`mips_diff`).
//! Only C source, a function's key and the locally measured score ever leave the computer: never ROM bytes or
//! assembly (docs/DECOMP_MATCH.md).

use std::collections::{BTreeMap, HashMap};
use std::io::Write as _;
use std::path::{Path, PathBuf};
use std::time::Duration;

use serde_json::{json, Value};
use sha2::{Digest, Sha256};

use crate::{mips_diff, mips_rom, rom_project};

const TOOLCHAINS: &str = include_str!("../../src/decompnet/toolchains.toml");
const DEFAULT_SITE: &str = "https://decompile.wtf";
const PROTOCOL_FALLBACK: &str = "2025-06-18";
const MAX_SOURCE: usize = 256 * 1024;
const COMPILE_SECONDS: u64 = 60;
const DIFF_ROWS: usize = 80;

const INSTRUCTIONS: &str = "You help match functions of an N64 game on decompile.wtf: write C that the game's own \
compiler turns into exactly the bytes in the ROM. Work loop: claim_function (or claim a named one) -> read the \
assembly, context header and others' best attempt it returns -> write the C -> compile_and_score until the score \
is 0 -> submit_result. Lower scores are closer; submit your best even when it isn't 0. Release functions you give \
up on with release_function and a note of what you tried. Use only types and names from the context header or \
declare what you need in your source.";

// ---------------------------------------------------------------- places and settings

pub(crate) fn home() -> Result<PathBuf, String> {
    if let Some(dir) = std::env::var_os("DECOMP_MATCH_HOME").filter(|d| !d.is_empty()) {
        return Ok(PathBuf::from(dir));
    }
    let user = std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE")).ok_or("no home folder: set DECOMP_MATCH_HOME")?;
    Ok(PathBuf::from(user).join(".decomp-match"))
}

#[derive(Clone, Debug, Default, serde::Serialize, serde::Deserialize)]
struct Config {
    rom: String,
    game: String,
    site: String,
    #[serde(default)]
    token: String,
    #[serde(default)]
    login: String,
    /// The user accepted installing proprietary compilers (`--accept-license`): the background fetch may.
    #[serde(default)]
    accept_license: bool,
}

fn config_path() -> Result<PathBuf, String> {
    Ok(home()?.join("config.json"))
}

fn load_config() -> Result<Config, String> {
    let path = config_path()?;
    let text = std::fs::read_to_string(&path)
        .map_err(|_| format!("Not set up yet: run `decomp-mcp-gateway match setup --rom <your ROM>` first ({} is missing).", path.display()))?;
    serde_json::from_str(&text).map_err(|e| format!("{} is damaged ({e}): run match setup again.", path.display()))
}

fn save_config(config: &Config) -> Result<(), String> {
    let path = config_path()?;
    std::fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    let text = serde_json::to_string_pretty(config).map_err(|e| e.to_string())?;
    let mut options = std::fs::OpenOptions::new();
    options.write(true).create(true).truncate(true);
    #[cfg(unix)]
    {
        use std::os::unix::fs::OpenOptionsExt;
        options.mode(0o600);
    }
    let mut file = options.open(&path).map_err(|e| format!("can't write {}: {e}", path.display()))?;
    #[cfg(unix)]
    {
        use std::os::unix::fs::PermissionsExt;
        let _ = std::fs::set_permissions(&path, std::fs::Permissions::from_mode(0o600));
    }
    file.write_all(text.as_bytes()).map_err(|e| e.to_string())
}

// ---------------------------------------------------------------- the ROM

/// The ROM in .z64 (big-endian) byte order, as the app hashes it: .v64 swaps each 16-bit pair, .n64 each 32-bit word.
pub(crate) fn normalise(mut rom: Vec<u8>) -> Result<Vec<u8>, String> {
    match rom.get(..4) {
        Some([0x80, 0x37, 0x12, 0x40]) => {}
        Some([0x37, 0x80, 0x40, 0x12]) => rom.as_chunks_mut::<2>().0.iter_mut().for_each(|pair| pair.swap(0, 1)),
        Some([0x40, 0x12, 0x37, 0x80]) => rom.as_chunks_mut::<4>().0.iter_mut().for_each(|word| word.reverse()),
        _ => return Err("That file isn't an N64 ROM (.z64, .v64 or .n64).".into()),
    }
    Ok(rom)
}

pub(crate) fn sha1_hex(data: &[u8]) -> String {
    use sha1::Digest as _;
    hex(&sha1::Sha1::digest(data))
}

fn hex(data: &[u8]) -> String {
    data.iter().map(|b| format!("{b:02x}")).collect()
}

fn read_rom(path: &str) -> Result<Vec<u8>, String> {
    let raw = std::fs::read(path).map_err(|e| format!("Can't read the ROM {path}: {e}"))?;
    normalise(raw)
}

// ---------------------------------------------------------------- the game's work file

#[derive(Clone, Debug)]
pub(crate) struct Row {
    key: String,
    name: String,
    unit: String,
    vram: i64,
    rom: i64,
    size: i64,
    compiler: usize,
    relocs: Vec<(i64, u8, i64)>,
}

#[derive(Debug)]
pub(crate) struct Work {
    platform: String,
    big_endian: bool,
    gp: i64,
    compilers: Vec<(String, Vec<String>)>,
    names: HashMap<String, i64>,
    /// address -> (name, size): what `name_at` labels relocations with.
    addresses: BTreeMap<i64, (String, i64)>,
    rows: Vec<Row>,
}

pub(crate) fn parse_work(value: &Value) -> Result<Work, String> {
    let bad = |what: &str| format!("the site's work file has no valid {what}");
    let compilers = value["compilers"].as_array().ok_or_else(|| bad("compilers"))?.iter().map(|c| {
        let id = c["toolchain"].as_str().ok_or_else(|| bad("compiler"))?.to_string();
        let flags = c["flags"].as_array().map(|f| f.iter().filter_map(|x| x.as_str().map(str::to_string)).collect()).unwrap_or_default();
        Ok((id, flags))
    }).collect::<Result<Vec<_>, String>>()?;
    let mut rows = Vec::new();
    for r in value["rows"].as_array().ok_or_else(|| bad("rows"))? {
        let r = r.as_array().filter(|r| r.len() >= 8).ok_or_else(|| bad("row"))?;
        let relocs = r[7].as_array().map(|list| list.iter().filter_map(|x| {
            let x = x.as_array()?;
            Some((x.first()?.as_i64()?, u8::try_from(x.get(1)?.as_i64()?).ok()?, x.get(2)?.as_i64()?))
        }).collect()).unwrap_or_default();
        rows.push(Row {
            key: r[0].as_str().ok_or_else(|| bad("key"))?.to_string(),
            name: r[1].as_str().ok_or_else(|| bad("name"))?.to_string(),
            unit: r[2].as_str().unwrap_or("").to_string(),
            vram: r[3].as_i64().ok_or_else(|| bad("vram"))?,
            rom: r[4].as_i64().ok_or_else(|| bad("rom offset"))?,
            size: r[5].as_i64().filter(|s| *s > 0 && *s <= 1 << 20).ok_or_else(|| bad("size"))?,
            compiler: r[6].as_u64().unwrap_or(0) as usize,
            relocs,
        });
    }
    let mut names = HashMap::new();
    let mut sized: BTreeMap<i64, (String, Option<i64>)> = BTreeMap::new();
    if let Some(symbols) = value["symbols"].as_object() {
        for (name, at) in symbols {
            // A symbol is its address, or [address, size].
            let (address, size) = match at {
                Value::Array(pair) => (pair.first().and_then(Value::as_i64), pair.get(1).and_then(Value::as_i64)),
                other => (other.as_i64(), None),
            };
            if let Some(address) = address {
                names.insert(name.clone(), address);
                sized.entry(address).or_insert((name.clone(), size));
            }
        }
    }
    for row in &rows {
        names.insert(row.name.clone(), row.vram);
        sized.insert(row.vram, (row.name.clone(), Some(row.size)));
    }
    // A symbol without a size reaches to the next one (at most 64 KiB): a field of a struct is named from its base.
    let starts: Vec<i64> = sized.keys().copied().collect();
    let addresses = sized.into_iter().enumerate().map(|(i, (at, (name, size)))| {
        let gap = starts.get(i + 1).map_or(0x10000, |next| (next - at).min(0x10000));
        (at, (name, size.unwrap_or(gap).max(1)))
    }).collect();
    Ok(Work {
        platform: value["platform"].as_str().unwrap_or("N64").to_string(),
        big_endian: value["big_endian"].as_bool().unwrap_or(true),
        gp: value["gp"].as_i64().unwrap_or(0),
        compilers,
        names,
        addresses,
        rows,
    })
}

impl Work {
    fn row(&self, name: &str) -> Result<&Row, String> {
        let name = name.trim();
        self.rows.iter().find(|r| r.name == name || r.key == name)
            .ok_or_else(|| format!("{name} isn't one of this game's open functions (list_functions shows them)."))
    }

    fn name_at(&self, address: i64) -> (String, i64) {
        if let Some((&start, (name, size))) = self.addresses.range(..=address).next_back() {
            let offset = address - start;
            if offset == 0 || offset < *size {
                return (name.clone(), offset);
            }
        }
        (if address < 0 { format!("D_-{:07X}", address.unsigned_abs()) } else { format!("D_{address:08X}") }, 0)
    }

    fn label(&self, address: i64) -> String {
        match self.name_at(address) {
            (name, 0) => name,
            (name, offset) => format!("{name}+0x{offset:X}"),
        }
    }
}

/// The ROM lookups the app's linker asks for, answered from the work file and the user's own ROM.
struct WorkReader<'a> {
    work: &'a Work,
    rom: &'a [u8],
    /// rom - vram of the function being linked: data outside every listed function is read as in its segment.
    delta: i64,
}

impl WorkReader<'_> {
    fn read(&self, address: i64, size: usize) -> Option<Vec<u8>> {
        let delta = self.work.rows.iter().find(|r| address >= r.vram && address < r.vram + r.size)
            .map_or(self.delta, |r| r.rom - r.vram);
        let start = usize::try_from(address + delta).ok()?;
        self.rom.get(start..start.checked_add(size)?).map(<[u8]>::to_vec)
    }
}

impl mips_rom::Reader for WorkReader<'_> {
    async fn ask(&mut self, request: Value) -> Result<Value, String> {
        if let Some(range) = request.get("read") {
            let (address, size): (i64, usize) = serde_json::from_value(range.clone()).map_err(|e| e.to_string())?;
            return Ok(json!(self.read(address, size).map(|b| hex(&b))));
        }
        // `read` above already maps unclaimed addresses at the function's own offset.
        if request.get("own_read").is_some() {
            return Ok(Value::Null);
        }
        if let Some(name) = request["library_name"].as_str() {
            return Ok(json!(rom_project::compiler_library_name(name)));
        }
        if let Some(name) = request["resolve"].as_str() {
            return Ok(json!(self.work.names.get(name).copied().or_else(|| rom_project::automatic_address(name))));
        }
        if let Some(address) = request["name_at"].as_i64() {
            return Ok(json!(self.work.name_at(address)));
        }
        if let Some(address) = request["label"].as_i64() {
            return Ok(json!(self.work.label(address)));
        }
        if let Some(address) = request["next_start"].as_i64() {
            return Ok(json!(self.work.addresses.range(address..).next().map(|(&a, _)| a)));
        }
        Err("unsupported ROM lookup".into())
    }
}

// ---------------------------------------------------------------- compilers (toolchains.toml)

fn registry() -> Result<toml::Table, String> {
    TOOLCHAINS.parse::<toml::Table>().map_err(|e| format!("toolchains.toml: {e}"))
}

pub(crate) fn platform() -> &'static str {
    match (std::env::consts::OS, std::env::consts::ARCH) {
        ("macos", "aarch64") => "macos-arm64",
        ("macos", _) => "macos-x86_64",
        ("windows", _) => "windows-x86_64",
        ("linux", "aarch64") => "linux-arm64",
        _ => "linux-x86_64",
    }
}

fn str_list(value: Option<&toml::Value>) -> Vec<String> {
    value.and_then(toml::Value::as_array).map(|a| a.iter().filter_map(|v| v.as_str().map(str::to_string)).collect()).unwrap_or_default()
}

/// The parts to download for this computer: no local builds. On Apple Silicon a toolchain whose own parts are
/// built from source uses its Intel Mac release through Rosetta (the same objects; toolchains.toml says so).
pub(crate) fn parts_for(table: &toml::Table, plat: &str) -> Result<Vec<toml::Table>, String> {
    let all: Vec<toml::Table> = table.get("parts").and_then(toml::Value::as_array)
        .map(|a| a.iter().filter_map(|p| p.as_table().cloned()).collect()).unwrap_or_default();
    let pick = |p: &str| -> Vec<toml::Table> { all.iter().filter(|t| str_list(t.get("platforms")).iter().any(|x| x == p)).cloned().collect() };
    let built = |parts: &[toml::Table]| parts.iter().any(|t| t.contains_key("build"));
    let mut parts = pick(plat);
    if plat == "macos-arm64" && (parts.is_empty() || built(&parts)) {
        parts = pick("macos-x86_64");
    }
    if parts.is_empty() {
        return Err(format!("has no build for this computer ({plat})"));
    }
    if built(&parts) || table.contains_key("build") {
        return Err("needs a local build, which decomp-match doesn't do yet".into());
    }
    if parts.iter().any(|t| t.get("url").and_then(toml::Value::as_str).is_none() || t.get("sha256").and_then(toml::Value::as_str).unwrap_or("").len() != 64) {
        return Err("has a part without a pinned checksum".into());
    }
    if parts.iter().any(|t| t.contains_key("keep") || t.contains_key("inner") || t.contains_key("edits") || t.contains_key("into")) {
        return Err("needs an install step decomp-match doesn't do yet".into());
    }
    Ok(parts)
}

/// Whether decomp-match can install and run a toolchain here; the reason when not.
pub(crate) fn supported(reg: &toml::Table, id: &str) -> Result<(), String> {
    let table = reg.get(id).and_then(toml::Value::as_table).ok_or_else(|| format!("{id} isn't a compiler decompdecomp knows"))?;
    let no = |why: &str| Err(format!("{id} is not supported by decomp-match yet: it {why}. Use decompdecomp itself for this game."));
    if table.contains_key("driver") || table.contains_key("wine") || table.contains_key("linux_vm") || table.contains_key("git") {
        return no("runs through a helper program only the app has");
    }
    if let Err(why) = parts_for(table, platform()) {
        return no(&why);
    }
    for dep in str_list(table.get("requires")) {
        supported(reg, &dep).map_err(|e| format!("{id} needs {dep}: {e}"))?;
    }
    Ok(())
}

fn toolchain_dir(id: &str) -> Result<PathBuf, String> {
    Ok(home()?.join("toolchains").join(id))
}

async fn download(client: &reqwest::Client, url: &str, sha256: &str, to: &Path) -> Result<(), String> {
    if let Ok(data) = std::fs::read(to) {
        if hex(&Sha256::digest(&data)) == sha256 {
            return Ok(());
        }
    }
    let response = client.get(url).timeout(Duration::from_secs(1800)).send().await
        .map_err(|e| format!("couldn't download {url}: {e}"))?;
    if !response.status().is_success() {
        return Err(format!("couldn't download {url}: {}", response.status()));
    }
    let data = response.bytes().await.map_err(|e| format!("couldn't download {url}: {e}"))?;
    let got = hex(&Sha256::digest(&data));
    if got != sha256 {
        return Err(format!("checksum mismatch for {url}: expected {sha256}, got {got}; nothing was installed"));
    }
    std::fs::write(to, &data).map_err(|e| e.to_string())
}

fn extract(archive: &Path, dest: &Path, subdir: Option<&str>) -> Result<(), String> {
    let data = std::fs::read(archive).map_err(|e| e.to_string())?;
    let tmp = dest.with_file_name(format!(".{}.unpack", dest.file_name().and_then(|n| n.to_str()).unwrap_or("part")));
    let _ = std::fs::remove_dir_all(&tmp);
    std::fs::create_dir_all(&tmp).map_err(|e| e.to_string())?;
    let result = (|| {
        // The system's tar (bsdtar on macOS and Windows, GNU tar on Linux), as the app's tarfile: the Mac releases
        // hold PAX sparse files and hard links that the tar crate unpacks wrongly. Both refuse paths with `..`.
        let gzip = data.starts_with(&[0x1f, 0x8b]);
        if !gzip && !(data.len() > 262 && &data[257..262] == b"ustar") {
            return Err(format!("{} is an archive kind decomp-match can't unpack yet", archive.display()));
        }
        let output = std::process::Command::new("tar").arg(if gzip { "-xzf" } else { "-xf" }).arg(archive)
            .arg("-C").arg(&tmp).output().map_err(|e| format!("couldn't run tar to unpack {}: {e}", archive.display()))?;
        if !output.status.success() {
            return Err(format!("couldn't unpack {}: {}", archive.display(), String::from_utf8_lossy(&output.stderr).trim()));
        }
        let from = match subdir { Some(s) => tmp.join(s.trim_matches('/')), None => tmp.clone() };
        if !from.is_dir() {
            return Err(format!("{} has no {}/", archive.display(), subdir.unwrap_or("")));
        }
        for item in std::fs::read_dir(&from).map_err(|e| e.to_string())? {
            let item = item.map_err(|e| e.to_string())?;
            let target = dest.join(item.file_name());
            if target.is_dir() { let _ = std::fs::remove_dir_all(&target); } else { let _ = std::fs::remove_file(&target); }
            std::fs::rename(item.path(), &target).map_err(|e| e.to_string())?;
        }
        Ok(())
    })();
    let _ = std::fs::remove_dir_all(&tmp);
    result
}

#[cfg(unix)]
fn make_executable(path: &Path) {
    use std::os::unix::fs::PermissionsExt;
    let _ = std::fs::set_permissions(path, std::fs::Permissions::from_mode(0o755));
}
#[cfg(not(unix))]
fn make_executable(_: &Path) {}

fn chmod_all(dir: &Path) {
    if let Ok(items) = std::fs::read_dir(dir) {
        for item in items.flatten() {
            let path = item.path();
            if path.is_dir() { chmod_all(&path) } else { make_executable(&path) }
        }
    }
}

/// Install a toolchain and what it requires, once: a folder holds a marker naming the parts it was made from.
fn install<'a>(client: &'a reqwest::Client, reg: &'a toml::Table, id: &'a str, accept_license: bool)
    -> std::pin::Pin<Box<dyn std::future::Future<Output = Result<PathBuf, String>> + 'a>> {
    Box::pin(async move {
        supported(reg, id)?;
        let table = reg[id].as_table().unwrap();
        for dep in str_list(table.get("requires")) {
            install(client, reg, &dep, accept_license).await?;
        }
        let parts = parts_for(table, platform())?;
        let fingerprint: String = parts.iter().map(|p| p["sha256"].as_str().unwrap_or("")).collect::<Vec<_>>().join(",");
        let dest = toolchain_dir(id)?;
        let marker = dest.join(".decomp-match-installed");
        if std::fs::read_to_string(&marker).ok().as_deref() == Some(fingerprint.as_str()) {
            return Ok(dest);
        }
        let name = table.get("name").and_then(toml::Value::as_str).unwrap_or(id);
        if table.get("license").and_then(toml::Value::as_str) == Some("proprietary") && !accept_license {
            return Err(format!("{id} ({name}) is proprietary software. Installing it is your own licensing decision: \
                run setup again with --accept-license if you accept that."));
        }
        eprintln!("Installing {id} ({name})...");
        let downloads = home()?.join("downloads");
        std::fs::create_dir_all(&downloads).map_err(|e| e.to_string())?;
        let _ = std::fs::remove_dir_all(&dest);
        std::fs::create_dir_all(&dest).map_err(|e| e.to_string())?;
        for part in &parts {
            let url = part["url"].as_str().unwrap();
            let file = part.get("file").and_then(toml::Value::as_str).map(str::to_string)
                .unwrap_or_else(|| url.rsplit('/').next().unwrap_or("part").to_string());
            let archive = downloads.join(&file);
            download(client, url, part["sha256"].as_str().unwrap(), &archive).await?;
            if let Some(binary) = part.get("binary").and_then(toml::Value::as_str) {
                std::fs::copy(&archive, dest.join(binary)).map_err(|e| e.to_string())?;
                make_executable(&dest.join(binary));
            } else if let Some(copy) = part.get("copy").and_then(toml::Value::as_str) {
                std::fs::copy(&archive, dest.join(copy)).map_err(|e| e.to_string())?;
            } else {
                extract(&archive, &dest, part.get("subdir").and_then(toml::Value::as_str))?;
                for folder in str_list(part.get("mkdir")) {
                    let _ = std::fs::create_dir_all(dest.join(folder));
                }
                if part.get("executable").and_then(toml::Value::as_bool) == Some(true) {
                    chmod_all(&dest);
                }
            }
        }
        std::fs::write(&marker, &fingerprint).map_err(|e| e.to_string())?;
        Ok(dest)
    })
}

/// The compile command, as the app builds it (forks/project.py): `cmd` with {flags}, else cc + flags + -I include
/// + source -o object; {tc} is the install folder and {tc:dep} a required tool's.
fn command(reg: &toml::Table, id: &str, flags: &[String], src: &Path, obj: &Path, include: &Path) -> Result<Vec<String>, String> {
    let table = reg.get(id).and_then(toml::Value::as_table).ok_or_else(|| format!("{id} isn't a known compiler"))?;
    let flags: Vec<String> = if flags.is_empty() { str_list(table.get("flags")) } else { flags.to_vec() };
    let template = str_list(table.get("cmd"));
    let base: Vec<String> = if template.is_empty() {
        let cc = str_list(table.get("cc"));
        if cc.is_empty() {
            return Err(format!("{id} has no compile command"));
        }
        cc.into_iter().chain(flags.iter().cloned())
            .chain(["-I{include}".into(), "{src}".into(), "-o".into(), "{obj}".into()]).collect()
    } else {
        template.into_iter().flat_map(|a| if a == "{flags}" { flags.clone() } else { vec![a] }).collect()
    };
    let tc = toolchain_dir(id)?.display().to_string();
    let deps: Vec<(String, String)> = str_list(table.get("requires")).into_iter()
        .map(|d| Ok((format!("{{tc:{d}}}"), toolchain_dir(&d)?.display().to_string()))).collect::<Result<_, String>>()?;
    Ok(base.into_iter().map(|a| {
        let mut a = a.replace("{tc}", &tc).replace("{src}", &src.display().to_string())
            .replace("{obj}", &obj.display().to_string()).replace("{include}", &include.display().to_string());
        for (mark, path) in &deps {
            a = a.replace(mark, path);
        }
        a
    }).collect())
}

/// Compile one function's C as the app does (compiler.py `_compile_as`): the unit's header is include/context.h.
async fn compile(reg: &toml::Table, id: &str, flags: &[String], header: &str, source: &str) -> Result<Vec<u8>, String> {
    supported(reg, id)?;
    if !installed(id) {
        return Err(format!("{id} isn't installed: run `decomp-mcp-gateway match fetch-compilers`."));
    }
    let work = std::env::temp_dir().join(format!("decomp-match-{}-{}", std::process::id(), hex(&getrandom_bytes())));
    std::fs::create_dir_all(work.join("include")).map_err(|e| e.to_string())?;
    let result = async {
        std::fs::write(work.join("include/context.h"), header).map_err(|e| e.to_string())?;
        std::fs::write(work.join("func.c"), format!("#include \"context.h\"\n#line 1 \"func.c\"\n{source}\n")).map_err(|e| e.to_string())?;
        let argv = command(reg, id, flags, Path::new("func.c"), Path::new("func.o"), Path::new("include"))?;
        let mut process = tokio::process::Command::new(&argv[0]);
        process.args(&argv[1..]).current_dir(&work).kill_on_drop(true).stdin(std::process::Stdio::null());
        let output = tokio::time::timeout(Duration::from_secs(COMPILE_SECONDS), process.output()).await
            .map_err(|_| format!("the compiler took longer than {COMPILE_SECONDS}s"))?
            .map_err(|e| format!("couldn't run {}: {e}", argv[0]))?;
        let log = format!("{}{}", String::from_utf8_lossy(&output.stdout), String::from_utf8_lossy(&output.stderr));
        let object = std::fs::read(work.join("func.o")).ok();
        match object {
            Some(object) if output.status.success() => Ok(object),
            _ => {
                let tail: String = log.chars().rev().take(4000).collect::<Vec<_>>().into_iter().rev().collect();
                Err(format!("It doesn't compile:\n{}", if tail.trim().is_empty() { format!("compiler exited with {}", output.status) } else { tail }))
            }
        }
    }.await;
    let _ = std::fs::remove_dir_all(&work);
    result
}

fn getrandom_bytes() -> [u8; 6] {
    let mut bytes = [0u8; 6];
    let _ = getrandom::getrandom(&mut bytes);
    bytes
}

// ---------------------------------------------------------------- judging

pub(crate) struct Verdict {
    pub score: i64,
    pub rows: Vec<[String; 3]>,
    pub problems: Vec<String>,
}

/// Link the candidate's function at its address with the app's linker and score it with the app's judge.
pub(crate) async fn judge(work: &Work, rom: &[u8], row: &Row, object: &[u8]) -> Result<Verdict, String> {
    let start = usize::try_from(row.rom).map_err(|_| "bad ROM offset")?;
    let code = rom.get(start..start + row.size as usize).ok_or("this function lies outside your ROM: is it the right ROM?")?;
    let target = json!({"name": row.name, "vram": row.vram, "code": hex(code), "big_endian": work.big_endian,
                        "gp": work.gp, "relocs": row.relocs});
    let prepared = mips_rom::PreparedTarget::from_value(&target)?;
    let mut reader = WorkReader { work, rom, delta: row.rom - row.vram };
    let Some(linked) = mips_rom::link_bytes_prepared(object, &prepared, &mut reader).await? else {
        return Err(format!("The object has no function named {}: name your function exactly that.", row.name));
    };
    if linked.exact {
        return Ok(Verdict { score: 0, rows: Vec::new(), problems: linked.problems });
    }
    let named: Vec<Value> = row.relocs.iter().map(|&(off, kind, address)| {
        let (name, addend) = work.name_at(address);
        json!([off, kind, name, addend])
    }).collect();
    let comparison = mips_diff::PreparedComparison::from_value(
        &json!({"name": row.name, "big_endian": work.big_endian, "code": hex(code), "relocs": named}))?
        .ok_or("this function is too large to compare")?;
    let clean = linked.problems.is_empty();
    let (score, rows) = comparison.detailed_bytes(&linked.code, linked.relocs, true, clean)?
        .ok_or("the comparison produced no score")?;
    Ok(Verdict { score: score.max(1), rows, problems: linked.problems })
}

// ---------------------------------------------------------------- disassembly

fn disassemble(work: &Work, rom: &[u8], row: &Row) -> Result<String, String> {
    use capstone::prelude::*;
    let start = usize::try_from(row.rom).map_err(|_| "bad ROM offset")?;
    let code = rom.get(start..start + row.size as usize).ok_or("this function lies outside your ROM")?;
    let cs = Capstone::new().mips().mode(arch::mips::ArchMode::Mips64)
        .endian(if work.big_endian { capstone::Endian::Big } else { capstone::Endian::Little })
        .build().map_err(|e| e.to_string())?;
    let relocs: HashMap<i64, Vec<(u8, i64)>> = row.relocs.iter().fold(HashMap::new(), |mut m, &(off, kind, at)| {
        m.entry(off).or_default().push((kind, at));
        m
    });
    let kind = |k: u8| match k { 2 => "R_MIPS_32", 4 => "R_MIPS_26", 5 => "R_MIPS_HI16", 6 => "R_MIPS_LO16", 7 => "R_MIPS_GPREL16", _ => "reloc" };
    let mut out = String::new();
    for (i, word) in code.chunks(4).enumerate() {
        let offset = (i * 4) as i64;
        let address = row.vram + offset;
        let text = cs.disasm_count(word, address as u64, 1).ok()
            .and_then(|insns| insns.iter().next().map(|x| format!("{} {}", x.mnemonic().unwrap_or(""), x.op_str().unwrap_or(""))))
            .unwrap_or_else(|| format!(".word 0x{}", hex(word)));
        out.push_str(&format!("/* {offset:04X} {address:08X} {} */  {}", hex(word), text.trim()));
        for (k, at) in relocs.get(&offset).into_iter().flatten() {
            out.push_str(&format!("    # {} {}", kind(*k), work.label(*at)));
        }
        out.push('\n');
    }
    Ok(out)
}

// ---------------------------------------------------------------- the site

struct Site {
    client: reqwest::Client,
    url: String,
    token: String,
}

impl Site {
    fn new(url: &str, token: &str) -> Result<Site, String> {
        let client = reqwest::Client::builder().user_agent(concat!("decomp-match/", env!("CARGO_PKG_VERSION")))
            .timeout(Duration::from_secs(120)).build().map_err(|e| e.to_string())?;
        Ok(Site { client, url: url.trim_end_matches('/').to_string(), token: token.to_string() })
    }

    async fn answer(response: Result<reqwest::Response, reqwest::Error>, url: &str) -> Result<Option<Value>, String> {
        let response = response.map_err(|e| format!("Couldn't reach {url}: {e}"))?;
        let status = response.status();
        if status == reqwest::StatusCode::NOT_FOUND {
            return Ok(None);
        }
        let text = response.text().await.map_err(|e| format!("Couldn't read the site's answer: {e}"))?;
        let value: Value = serde_json::from_str(&text).unwrap_or(Value::Null);
        if !status.is_success() {
            let said = value["error"].as_str().map(str::to_string).unwrap_or_else(|| format!("the site answered {status}"));
            if status == reqwest::StatusCode::UNAUTHORIZED {
                return Err(format!("{said} (sign in again: decomp-mcp-gateway match setup)"));
            }
            return Err(said);
        }
        Ok(Some(if value.is_null() { Value::String(text) } else { value }))
    }

    async fn get(&self, path: &str) -> Result<Option<Value>, String> {
        let url = format!("{}{path}", self.url);
        let mut request = self.client.get(&url);
        if !self.token.is_empty() && path.starts_with("/api/") {
            request = request.bearer_auth(&self.token);
        }
        Self::answer(request.send().await, &url).await
    }

    async fn post(&self, path: &str, body: Value) -> Result<Value, String> {
        let url = format!("{}{path}", self.url);
        let mut request = self.client.post(&url).json(&body);
        if !self.token.is_empty() {
            request = request.bearer_auth(&self.token);
        }
        Self::answer(request.send().await, &url).await?.ok_or_else(|| format!("{url} isn't there: is the site address right?"))
    }
}

fn base64_gunzip(text: &str) -> Option<Vec<u8>> {
    use base64::Engine as _;
    use std::io::Read as _;
    let packed = base64::engine::general_purpose::STANDARD.decode(text.trim()).ok()?;
    let mut raw = Vec::new();
    flate2::read::GzDecoder::new(&packed[..]).read_to_end(&mut raw).ok()?;
    Some(raw)
}

#[derive(Default, serde::Serialize, serde::Deserialize)]
struct Bundle {
    headers: HashMap<String, String>,
    attempts: HashMap<String, (String, i64)>,
}

/// The game's published headers and best attempts (public_progress.download), cached on disk by manifest.
async fn bundle(site: &Site, game: &str) -> Bundle {
    let Ok(Some(manifest)) = site.get(&format!("/g/{game}/bundle")).await else { return Bundle::default() };
    let digests: Vec<String> = manifest["parts"].as_array().into_iter().flatten()
        .filter_map(|p| p.as_str().or_else(|| p["digest"].as_str()).map(str::to_string))
        .filter(|d| d.len() == 32 && d.bytes().all(|b| b.is_ascii_hexdigit())).collect();
    let cache = home().ok().map(|h| h.join("cache").join(game).join(format!("bundle-{}.json", &hex(&Sha256::digest(digests.join(",")))[..16])));
    if let Some(found) = cache.as_ref().and_then(|c| std::fs::read(c).ok()).and_then(|t| serde_json::from_slice(&t).ok()) {
        return found;
    }
    let mut out = Bundle::default();
    for digest in &digests {
        let Ok(Some(part)) = site.get(&format!("/g/{game}/bundle/{digest}")).await else { continue };
        let text = part["data"].as_str().or_else(|| part.as_str()).unwrap_or("");
        let Some(raw) = base64_gunzip(text) else { continue };
        if hex(&Sha256::digest(&raw))[..32] != *digest {
            continue; // not what was listed: not used
        }
        let Ok(group) = serde_json::from_slice::<Value>(&raw) else { continue };
        if let Some(headers) = group["headers"].as_object() {
            out.headers.extend(headers.iter().filter_map(|(k, v)| Some((k.clone(), v.as_str()?.to_string()))));
        }
        for attempt in group["attempts"].as_array().into_iter().flatten() {
            let (Some(name), Some(code), Some(score)) = (attempt["name"].as_str(), attempt["code"].as_str(), attempt["score"].as_i64()) else { continue };
            let better = out.attempts.get(name).is_none_or(|(_, s)| score < *s);
            if score > 0 && better {
                out.attempts.insert(name.to_string(), (code.to_string(), score));
            }
        }
    }
    if let Some(cache) = cache {
        let _ = std::fs::create_dir_all(cache.parent().unwrap());
        let _ = std::fs::write(&cache, serde_json::to_vec(&out).unwrap_or_default());
    }
    out
}

async fn fetch_work(site: &Site, game: &str) -> Result<Value, String> {
    let cache = home()?.join("cache").join(game).join("work.json");
    match site.get(&format!("/g/{game}/data/work")).await {
        Ok(Some(work)) => {
            let _ = std::fs::create_dir_all(cache.parent().unwrap());
            let _ = std::fs::write(&cache, work.to_string());
            Ok(work)
        }
        Ok(None) => Err(format!("This game ({game}) isn't on {} or has no open functions to match.", site.url)),
        Err(error) => std::fs::read(&cache).ok().and_then(|t| serde_json::from_slice(&t).ok())
            .ok_or(error),
    }
}

// ---------------------------------------------------------------- sign-in (GitHub's device flow)

fn form(pairs: &[(&str, &str)]) -> String {
    let enc = |s: &str| s.bytes().map(|b| if b.is_ascii_alphanumeric() || b"-_.~".contains(&b) { (b as char).to_string() } else { format!("%{b:02X}") }).collect::<String>();
    pairs.iter().map(|(k, v)| format!("{}={}", enc(k), enc(v))).collect::<Vec<_>>().join("&")
}

async fn github(client: &reqwest::Client, url: &str, pairs: &[(&str, &str)]) -> Result<Value, String> {
    let response = client.post(url).header("Accept", "application/json")
        .header("Content-Type", "application/x-www-form-urlencoded").body(form(pairs)).send().await
        .map_err(|e| format!("Couldn't reach GitHub: {e}"))?;
    response.json().await.map_err(|e| format!("GitHub's answer wasn't JSON: {e}"))
}

/// As the app's Publish sign-in (public_progress.sign_in): no scope is asked for, and GitHub's token isn't kept.
async fn sign_in(site: &Site) -> Result<(String, String), String> {
    let config = site.get("/api/config").await?.unwrap_or(Value::Null);
    let client_id = config["client_id"].as_str().filter(|c| !c.is_empty()).ok_or("Sign-in isn't set up on that site yet.")?;
    let started = github(&site.client, "https://github.com/login/device/code", &[("client_id", client_id), ("scope", "")]).await?;
    let (Some(code), Some(device)) = (started["user_code"].as_str(), started["device_code"].as_str()) else {
        return Err("GitHub didn't start the sign-in. Try again later.".into());
    };
    let copied = crate::contrib_easy::copy(code);
    eprintln!("Sign in: enter {code} at https://github.com/login/device{}", if copied { " (the code is on your clipboard)" } else { "" });
    crate::contrib_easy::open_url("https://github.com/login/device");
    let mut interval = started["interval"].as_u64().unwrap_or(5).max(1);
    let deadline = std::time::Instant::now() + Duration::from_secs(started["expires_in"].as_u64().unwrap_or(900));
    while std::time::Instant::now() < deadline {
        tokio::time::sleep(Duration::from_secs(interval)).await;
        let answer = github(&site.client, "https://github.com/login/oauth/access_token", &[("client_id", client_id),
            ("device_code", device), ("grant_type", "urn:ietf:params:oauth:grant-type:device_code")]).await?;
        if let Some(token) = answer["access_token"].as_str() {
            let session = site.post("/api/session", json!({"access_token": token})).await?;
            let Some(key) = session["session"].as_str() else {
                return Err("The site didn't accept the sign-in.".into());
            };
            return Ok((key.to_string(), session["login"].as_str().unwrap_or("").to_string()));
        }
        match answer["error"].as_str() {
            Some("slow_down") => interval += 5,
            Some("authorization_pending") => {}
            other => return Err(format!("GitHub refused the sign-in ({}).", other.unwrap_or("no answer"))),
        }
    }
    Err("The sign-in code expired: run setup again.".into())
}

// ---------------------------------------------------------------- the MCP server

pub(crate) struct Server {
    config: Config,
    site: Site,
    reg: toml::Table,
    work: Work,
    rom: Vec<u8>,
    bundle: Option<Bundle>,
}

fn text_result(text: String, error: bool) -> Value {
    json!({"content": [{"type": "text", "text": text}], "isError": error})
}

fn tool_list() -> Value {
    let string = |d: &str| json!({"type": "string", "description": d});
    let function = string("the function's name (as list_functions shows it)");
    let source = string("the complete C of the function (types it needs that the context header lacks declared too)");
    json!([
        {"name": "project_info", "description": "The game, its compilers, how many functions are open and how to work.",
         "inputSchema": {"type": "object", "properties": {}}},
        {"name": "list_functions", "description": "Open functions to match: name, address, size, compiler.",
         "inputSchema": {"type": "object", "properties": {"limit": {"type": "integer"}, "offset": {"type": "integer"},
             "max_size": {"type": "integer", "description": "only functions at most this many bytes"}}}},
        {"name": "claim_function", "description": "Claim a function so nobody else works on it, and get its assembly, context and others' best attempt. Without a name the site picks an open one.",
         "inputSchema": {"type": "object", "properties": {"function": string("optional: a specific function")}}},
        {"name": "get_function", "description": "A function's assembly (from your own ROM), its file's context header, its compiler and flags, and the best attempt others published.",
         "inputSchema": {"type": "object", "properties": {"function": function}, "required": ["function"]}},
        {"name": "compile_and_score", "description": "Compile C with the game's own compiler, link it at the function's address and compare with your ROM. Score 0 is a match; otherwise lower is closer, with the differing instructions.",
         "inputSchema": {"type": "object", "properties": {"function": function, "source": source}, "required": ["function", "source"]}},
        {"name": "submit_result", "description": "Score the C here, then send it (C only, with its score) to the site; the game's owner verifies it.",
         "inputSchema": {"type": "object", "properties": {"function": function, "source": source}, "required": ["function", "source"]}},
        {"name": "get_claims", "description": "The functions you hold.", "inputSchema": {"type": "object", "properties": {}}},
        {"name": "release_function", "description": "Give a function back, with a note of what you tried and what is left.",
         "inputSchema": {"type": "object", "properties": {"function": function, "note": string("what you tried")}, "required": ["function"]}},
        {"name": "my_submissions", "description": "What you submitted and whether the owner's judge verified it.",
         "inputSchema": {"type": "object", "properties": {}}},
    ])
}

fn arg<'a>(args: &'a Value, names: &[&str]) -> Option<&'a str> {
    names.iter().find_map(|n| args[*n].as_str()).filter(|s| !s.trim().is_empty())
}

impl Server {
    async fn open() -> Result<Server, String> {
        let config = load_config()?;
        let rom = read_rom(&config.rom)?;
        if sha1_hex(&rom) != config.game {
            return Err(format!("{} isn't the ROM setup was run with any more: run match setup again.", config.rom));
        }
        let site = Site::new(&config.site, &config.token)?;
        let work = parse_work(&fetch_work(&site, &config.game).await?)?;
        Ok(Server { config, site, reg: registry()?, work, rom, bundle: None })
    }

    async fn bundle(&mut self) -> &Bundle {
        if self.bundle.is_none() {
            self.bundle = Some(bundle(&self.site, &self.config.game).await);
        }
        self.bundle.as_ref().unwrap()
    }

    fn compiler(&self, row: &Row) -> Result<(String, Vec<String>), String> {
        self.work.compilers.get(row.compiler).cloned().ok_or_else(|| "the work file names no compiler for this function".into())
    }

    async fn header(&mut self, row: &Row) -> String {
        let unit = row.unit.clone();
        let bundle = self.bundle().await;
        bundle.headers.get(&unit).or_else(|| bundle.headers.get("")).cloned().unwrap_or_default()
    }

    async fn describe(&mut self, row: &Row) -> Result<String, String> {
        let asm = disassemble(&self.work, &self.rom, row)?;
        let (compiler, flags) = self.compiler(row)?;
        let header = self.header(row).await;
        let attempt = self.bundle().await.attempts.get(&row.name).cloned();
        let mut out = format!("{} at 0x{:08X}, {} bytes ({} instructions), file {}\nCompiler: {compiler} {}\n\n## Assembly\n{asm}",
            row.name, row.vram, row.size, row.size / 4, if row.unit.is_empty() { "?" } else { &row.unit }, flags.join(" "));
        out.push_str(&format!("\n## Context header (included before your C as context.h)\n{}\n",
            if header.is_empty() { "(none published)".to_string() } else { header }));
        if let Some((code, score)) = attempt {
            out.push_str(&format!("\n## Best attempt others published (score {score})\n{code}\n"));
        }
        Ok(out)
    }

    async fn score(&mut self, name: &str, source: &str) -> Result<(i64, String), String> {
        if source.len() > MAX_SOURCE {
            return Err("That source is too long.".into());
        }
        let row = self.work.row(name)?.clone();
        let (compiler, flags) = self.compiler(&row)?;
        let header = self.header(&row).await;
        let note = ensure(&self.site.client, &self.reg, &compiler, self.config.accept_license).await?;
        let object = compile(&self.reg, &compiler, &flags, &header, source).await?;
        let verdict = judge(&self.work, &self.rom, &row, &object).await?;
        if verdict.score == 0 {
            return Ok((0, format!("{note}Score 0: {} matches byte for byte. Send it with submit_result.", row.name)));
        }
        let mut text = format!("{note}Score {} (0 is a match). Rows: marker, target, yours.\n", verdict.score);
        for problem in &verdict.problems {
            text.push_str(&format!("link: {problem}\n"));
        }
        let shown: Vec<&[String; 3]> = verdict.rows.iter().filter(|r| !r[0].trim().is_empty()).take(DIFF_ROWS).collect();
        for r in &shown {
            text.push_str(&format!("{:2} {:<40} | {}\n", r[0], r[1], r[2]));
        }
        let differing = verdict.rows.iter().filter(|r| !r[0].trim().is_empty()).count();
        if differing > shown.len() {
            text.push_str(&format!("... {} more differing rows\n", differing - shown.len()));
        }
        Ok((verdict.score, text))
    }

    fn need_token(&self) -> Result<(), String> {
        if self.config.token.is_empty() {
            return Err("You aren't signed in: run `decomp-mcp-gateway match setup` again.".into());
        }
        Ok(())
    }

    pub(crate) async fn call(&mut self, tool: &str, args: &Value) -> Result<String, String> {
        let game = self.config.game.clone();
        match tool {
            "project_info" => {
                let compilers: Vec<String> = self.work.compilers.iter().map(|(id, f)| {
                    let state = match supported(&self.reg, id) { Ok(()) => "", Err(_) => " (not supported here)" };
                    format!("{id} {}{state}", f.join(" "))
                }).collect();
                Ok(format!("Game {game} ({}), on {}.\nOpen functions: {}.\nCompilers: {}.\nSigned in as: {}.\n\n{INSTRUCTIONS}",
                    self.work.platform, self.site.url, self.work.rows.len(), compilers.join("; "),
                    if self.config.login.is_empty() { "?" } else { &self.config.login }))
            }
            "list_functions" => {
                let limit = args["limit"].as_u64().unwrap_or(50).min(500) as usize;
                let offset = args["offset"].as_u64().unwrap_or(0) as usize;
                let max = args["max_size"].as_i64().unwrap_or(i64::MAX);
                let mut rows: Vec<&Row> = self.work.rows.iter().filter(|r| r.size <= max).collect();
                rows.sort_by_key(|r| (r.size, r.vram));
                let total = rows.len();
                let mut out = format!("{total} open functions (smallest first); showing {}..{}\n", offset, (offset + limit).min(total));
                for r in rows.into_iter().skip(offset).take(limit) {
                    let compiler = self.work.compilers.get(r.compiler).map_or("?", |c| c.0.as_str());
                    out.push_str(&format!("{}  0x{:08X}  {} bytes  {compiler}\n", r.name, r.vram, r.size));
                }
                Ok(out)
            }
            "claim_function" => {
                self.need_token()?;
                let mut body = json!({"game": game});
                if let Some(name) = arg(args, &["function", "name"]) {
                    body["key"] = json!(self.work.row(name)?.key);
                }
                let claim = self.site.post("/api/contrib/claim", body).await?;
                let key = claim["key"].as_str().unwrap_or("");
                let row = self.work.rows.iter().find(|r| r.key == key).cloned()
                    .ok_or("The site gave a function this copy of the work file doesn't have: restart the MCP server.")?;
                let expires = claim["expires"].to_string();
                Ok(format!("Claimed {} (until {expires}).\n\n{}", row.name, self.describe(&row).await?))
            }
            "get_function" => {
                let row = self.work.row(arg(args, &["function", "name"]).ok_or("Which function?")?)?.clone();
                self.describe(&row).await
            }
            "compile_and_score" => {
                let name = arg(args, &["function", "name"]).ok_or("Which function?")?.to_string();
                Ok(self.score(&name, args["source"].as_str().ok_or("No source given.")?).await?.1)
            }
            "submit_result" => {
                self.need_token()?;
                let name = arg(args, &["function", "name"]).ok_or("Which function?")?.to_string();
                let source = args["source"].as_str().ok_or("No source given.")?.to_string();
                let (score, text) = self.score(&name, &source).await?;
                let key = self.work.row(&name)?.key.clone();
                let sent = self.site.post("/api/contrib/submit", json!({"game": game, "key": key, "source": source, "score": score})).await?;
                Ok(format!("Sent (submission {}, {}): the game's owner verifies it.\n{text}", sent["id"], sent["state"].as_str().unwrap_or("pending")))
            }
            "get_claims" => {
                self.need_token()?;
                let found = self.site.get(&format!("/api/contrib/claims?game={game}")).await?.unwrap_or(Value::Null);
                let claims = found["claims"].as_array().cloned().unwrap_or_default();
                if claims.is_empty() {
                    return Ok("You hold no functions.".into());
                }
                Ok(claims.iter().map(|c| format!("{} until {}\n", c["name"].as_str().unwrap_or("?"), c["expires"])).collect())
            }
            "release_function" => {
                self.need_token()?;
                let row = self.work.row(arg(args, &["function", "name"]).ok_or("Which function?")?)?.clone();
                let note = args["note"].as_str().unwrap_or("");
                self.site.post("/api/contrib/release", json!({"game": game, "key": row.key, "note": note})).await?;
                Ok(format!("Released {}.", row.name))
            }
            "my_submissions" => {
                self.need_token()?;
                let found = self.site.get(&format!("/api/contrib/submissions?game={game}")).await?.unwrap_or(Value::Null);
                let list = found["submissions"].as_array().cloned().unwrap_or_default();
                if list.is_empty() {
                    return Ok("No submissions yet.".into());
                }
                Ok(list.iter().map(|s| format!("#{} {} score {} -> {} (verified {})\n", s["id"], s["name"].as_str().unwrap_or("?"),
                    s["score"], s["state"].as_str().unwrap_or("?"), s["verified_score"])).collect())
            }
            other => Err(format!("unknown tool {other}")),
        }
    }
}

/// One JSON-RPC message; None for a notification. `server` is None when it couldn't open (the reason is `broken`).
async fn handle(server: &mut Result<Server, String>, message: Value) -> Option<Value> {
    let id = message.get("id").cloned()?;
    let method = message.get("method").and_then(Value::as_str).unwrap_or("");
    let result = |r: Value| json!({"jsonrpc": "2.0", "id": id, "result": r});
    Some(match method {
        "ping" => result(json!({})),
        "initialize" => {
            let version = message.pointer("/params/protocolVersion").and_then(Value::as_str).unwrap_or(PROTOCOL_FALLBACK);
            result(json!({"protocolVersion": version, "capabilities": {"tools": {"listChanged": false}},
                          "serverInfo": {"name": "decomp-match", "title": "decompile.wtf matching", "version": env!("CARGO_PKG_VERSION")},
                          "instructions": INSTRUCTIONS}))
        }
        "tools/list" => result(json!({"tools": tool_list()})),
        "tools/call" => {
            let tool = message.pointer("/params/name").and_then(Value::as_str).unwrap_or("").to_string();
            let args = message.pointer("/params/arguments").cloned().unwrap_or_else(|| json!({}));
            match server {
                Ok(server) => match server.call(&tool, &args).await {
                    Ok(text) => result(text_result(text, false)),
                    Err(text) => result(text_result(text, true)),
                },
                Err(why) => result(text_result(why.clone(), true)),
            }
        }
        _ => json!({"jsonrpc": "2.0", "id": id, "error": {"code": -32601, "message": "method not found"}}),
    })
}

async fn serve() -> i32 {
    use tokio::io::{AsyncBufReadExt, AsyncWriteExt};
    let mut server = Server::open().await;
    if let Err(why) = &server {
        eprintln!("decomp-match: {why}");
    }
    let mut lines = tokio::io::BufReader::new(tokio::io::stdin()).lines();
    let mut out = tokio::io::stdout();
    while let Ok(Some(line)) = lines.next_line().await {
        if line.trim().is_empty() {
            continue;
        }
        let reply = match serde_json::from_str::<Value>(&line) {
            Ok(Value::Array(batch)) => {
                let mut replies = Vec::new();
                for message in batch {
                    replies.extend(handle(&mut server, message).await);
                }
                (!replies.is_empty()).then_some(Value::Array(replies))
            }
            Ok(message) => handle(&mut server, message).await,
            Err(_) => Some(json!({"jsonrpc": "2.0", "id": null, "error": {"code": -32700, "message": "parse error"}})),
        };
        if let Some(reply) = reply {
            let mut text = reply.to_string();
            text.push('\n');
            if out.write_all(text.as_bytes()).await.is_err() || out.flush().await.is_err() {
                break;
            }
        }
    }
    0
}

// ---------------------------------------------------------------- the commands

fn flag(args: &[String], name: &str) -> Option<String> {
    args.iter().position(|a| a == name).and_then(|i| args.get(i + 1)).cloned()
        .or_else(|| args.iter().find_map(|a| a.strip_prefix(&format!("{name}=")).map(str::to_string)))
}

fn installed(id: &str) -> bool {
    toolchain_dir(id).map(|d| d.join(".decomp-match-installed").exists()).unwrap_or(false)
}

/// The install lock `fetch-compilers` and a first compile share: one installer at a time. A lock older than an
/// hour is from an installer that died.
struct Lock(PathBuf);

impl Lock {
    fn path() -> Result<PathBuf, String> {
        Ok(home()?.join("fetch.lock"))
    }

    fn held() -> bool {
        Self::path().ok().and_then(|p| std::fs::metadata(p).ok()).and_then(|m| m.modified().ok())
            .and_then(|t| t.elapsed().ok()).is_some_and(|age| age < Duration::from_secs(3600))
    }

    fn take() -> Result<Option<Lock>, String> {
        let path = Self::path()?;
        std::fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
        if !Self::held() {
            let _ = std::fs::remove_file(&path);
        }
        match std::fs::OpenOptions::new().write(true).create_new(true).open(&path) {
            Ok(mut file) => {
                let _ = write!(file, "{}", std::process::id());
                Ok(Some(Lock(path)))
            }
            Err(_) => Ok(None),
        }
    }
}

impl Drop for Lock {
    fn drop(&mut self) {
        let _ = std::fs::remove_file(&self.0);
    }
}

/// Make sure one compiler is installed before a compile: wait for the background fetch, or install it here. The
/// note says so, since the first compile then takes a while.
async fn ensure(client: &reqwest::Client, reg: &toml::Table, id: &str, accept: bool) -> Result<String, String> {
    supported(reg, id)?;
    if installed(id) {
        return Ok(String::new());
    }
    eprintln!("decomp-match: installing compiler {id}; the first compile takes a minute.");
    loop {
        if installed(id) {
            return Ok(format!("(Installed compiler {id} first: that compile took longer.)\n"));
        }
        if let Some(_lock) = Lock::take()? {
            install(client, reg, id, accept).await?;
            return Ok(format!("(Installed compiler {id} first: that compile took longer.)\n"));
        }
        tokio::time::sleep(Duration::from_secs(2)).await;
    }
}

/// `match fetch-compilers`: install every compiler the game names, logged to fetch.log, under the lock.
async fn fetch_compilers() -> Result<(), String> {
    let config = load_config()?;
    let site = Site::new(&config.site, "")?;
    let work = parse_work(&fetch_work(&site, &config.game).await?)?;
    let reg = registry()?;
    let mut waited = 0;
    let _lock = loop {
        if let Some(lock) = Lock::take()? {
            break lock;
        }
        waited += 1;
        if waited > 900 {
            return Err("another install has held the lock for half an hour".into());
        }
        tokio::time::sleep(Duration::from_secs(2)).await;
    };
    let mut ids: Vec<&str> = work.compilers.iter().map(|c| c.0.as_str()).collect();
    ids.sort_unstable();
    ids.dedup();
    for id in ids {
        match install(&site.client, &reg, id, config.accept_license).await {
            Ok(path) => eprintln!("{id}: ready in {}", path.display()),
            Err(why) => eprintln!("{id}: {why}"),
        }
    }
    Ok(())
}

/// Start `match fetch-compilers` in the background, logging to fetch.log, so setup doesn't wait for downloads.
fn spawn_fetch() -> Result<PathBuf, String> {
    let log = home()?.join("fetch.log");
    let out = std::fs::File::create(&log).map_err(|e| e.to_string())?;
    let err = out.try_clone().map_err(|e| e.to_string())?;
    let me = std::env::current_exe().map_err(|e| e.to_string())?;
    let mut command = std::process::Command::new(me);
    command.args(["match", "fetch-compilers"]).stdin(std::process::Stdio::null()).stdout(out).stderr(err);
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        command.process_group(0); // not stopped by the terminal's Ctrl-C
    }
    command.spawn().map_err(|e| e.to_string())?;
    Ok(log)
}

fn user_home() -> Result<PathBuf, String> {
    std::env::var_os("HOME").or_else(|| std::env::var_os("USERPROFILE")).map(PathBuf::from).ok_or_else(|| "no home folder".into())
}

/// The ROM to use: `--rom`, the configured one, or a search of the usual folders for the game's SHA-1 (or, with no
/// game named, for any ROM the site knows). A ROM found in a zip is kept as ~/.decomp-match/roms/<id>.z64.
async fn locate_rom(args: &[String], game: Option<&str>, previous: Option<&Config>, site: &Site) -> Result<String, String> {
    if let Some(rom) = flag(args, "--rom") {
        return Ok(rom);
    }
    if let Some(prev) = previous.filter(|p| game.is_none_or(|g| g.eq_ignore_ascii_case(&p.game)) && Path::new(&p.rom).is_file()) {
        return Ok(prev.rom.clone());
    }
    let roots = crate::contrib_easy::search_roots(&user_home()?);
    eprintln!("Looking for your ROM in Downloads, Documents, Desktop, ROMs, Games and emulator folders...");
    let handle = tokio::runtime::Handle::current();
    let wanted = game.map(str::to_string);
    let client = Site::new(&site.url, "")?;
    let found = tokio::task::spawn_blocking(move || {
        crate::contrib_easy::find_rom(&roots, wanted.as_deref(), |sha1| {
            handle.block_on(client.get(&format!("/g/{sha1}/data/work"))).ok().flatten().is_some()
        })
    }).await.map_err(|e| e.to_string())?;
    let Some(found) = found else {
        return Err(match game {
            Some(g) => format!("Couldn't find a ROM of game {g} in the usual folders. Give it: decomp-mcp-gateway match setup {g} --rom PATH"),
            None => format!("Couldn't find a ROM that {} has work for. Give it: decomp-mcp-gateway match setup --rom PATH", site.url),
        });
    };
    eprintln!("Found {}", found.path.display());
    let Some(rom) = found.zipped else { return Ok(found.path.display().to_string()) };
    let path = home()?.join("roms").join(format!("{}.z64", found.sha1));
    std::fs::create_dir_all(path.parent().unwrap()).map_err(|e| e.to_string())?;
    std::fs::write(&path, rom).map_err(|e| e.to_string())?;
    eprintln!("Unzipped it to {}", path.display());
    Ok(path.display().to_string())
}

async fn setup(args: &[String]) -> Result<(), String> {
    let previous = load_config().ok();
    let game_arg = args.first().filter(|a| a.len() == 40 && a.bytes().all(|b| b.is_ascii_hexdigit())).map(|a| a.to_ascii_lowercase());
    let site_url = flag(args, "--site").or_else(|| previous.as_ref().map(|c| c.site.clone())).unwrap_or_else(|| DEFAULT_SITE.into());
    let anonymous = Site::new(&site_url, "")?;
    let rom_path = locate_rom(args, game_arg.as_deref(), previous.as_ref(), &anonymous).await?;
    let rom_path = std::fs::canonicalize(&rom_path).map_err(|e| format!("Can't find {rom_path}: {e}"))?.display().to_string();
    let game = sha1_hex(&read_rom(&rom_path)?);
    eprintln!("ROM {rom_path}: SHA-1 {game}");
    if let Some(wanted) = game_arg.as_deref().filter(|g| *g != game) {
        return Err(format!("That ROM is game {game}, not {wanted}."));
    }
    let work = parse_work(&fetch_work(&anonymous, &game).await?)?;
    eprintln!("{} open functions on {site_url}.", work.rows.len());
    let accept = args.iter().any(|a| a == "--accept-license") || previous.as_ref().is_some_and(|p| p.accept_license);
    let mut config = Config { rom: rom_path, game, site: anonymous.url.clone(), accept_license: accept, ..Config::default() };
    if let Some(token) = flag(args, "--token") {
        config.token = token;
    } else if let Some(prev) = previous.filter(|p| p.site == config.site && !p.token.is_empty()) {
        (config.token, config.login) = (prev.token, prev.login);
    } else if args.iter().any(|a| a == "--no-sign-in") {
        eprintln!("Not signing in: you can look and score, but not claim or submit.");
    } else {
        let (token, login) = sign_in(&anonymous).await?;
        eprintln!("Signed in as {login}.");
        (config.token, config.login) = (token, login);
    }
    let reg = registry()?;
    let proprietary: Vec<&String> = work.compilers.iter().map(|(id, _)| id)
        .filter(|id| supported(&reg, id).is_ok()
            && reg[id.as_str()].get("license").and_then(toml::Value::as_str) == Some("proprietary")).collect();
    if !config.accept_license && !proprietary.is_empty() && std::io::IsTerminal::is_terminal(&std::io::stdin()) {
        // (asked here, at the terminal: the one-line install from the game's page passes no flag, and accepting is
        // the user's own decision, as in the app's Setup)
        eprint!("This game is built with {}, proprietary software. Installing it is your own licensing decision. \
            Install it? [y/N] ", proprietary.iter().map(|s| s.as_str()).collect::<Vec<_>>().join(", "));
        let mut answer = String::new();
        let _ = std::io::stdin().read_line(&mut answer);
        config.accept_license = matches!(answer.trim(), "y" | "Y" | "yes" | "Yes");
    }
    let accept = config.accept_license;
    save_config(&config)?;
    for (id, _) in &work.compilers {
        if let Err(why) = supported(&reg, id) {
            eprintln!("{why}");
        } else if !accept && reg[id.as_str()].get("license").and_then(toml::Value::as_str) == Some("proprietary") {
            eprintln!("{id} is proprietary software: installing it is your own licensing decision. Run setup again \
                with --accept-license if you accept that.");
        }
    }
    match spawn_fetch() {
        Ok(log) => eprintln!("Installing the game's compilers in the background (log: {}).", log.display()),
        Err(why) => eprintln!("Couldn't start the compiler download ({why}): the first compile will install it."),
    }
    let home_dir = user_home()?;
    let binary = crate::contrib_easy::stable_binary(&home_dir);
    if args.iter().any(|a| a == "--no-register") {
        println!("Add it to your agent:\n  claude mcp add --scope user decomp-match -- \"{}\" match serve", binary.display());
    } else {
        let agents = crate::contrib_easy::register(&home_dir, &binary);
        if agents.is_empty() {
            println!("No agent found to set up. Add it to yours:\n  claude mcp add --scope user decomp-match -- \"{}\" match serve", binary.display());
        } else {
            println!("Set up the decomp-match tools in: {}.", agents.join(", "));
        }
    }
    if args.iter().any(|a| a == "--start") {
        let code = crate::contrib_easy::start(flag(args, "--agent").as_deref())?;
        if code != 0 {
            return Err(format!("the agent exited with {code}"));
        }
        return Ok(());
    }
    println!("Next: decomp-mcp-gateway match start");
    Ok(())
}

async fn signout() -> Result<(), String> {
    let mut config = load_config()?;
    if !config.token.is_empty() {
        let site = Site::new(&config.site, &config.token)?;
        let _ = site.post("/api/signout", json!({})).await;
    }
    config.token.clear();
    config.login.clear();
    save_config(&config)?;
    eprintln!("Signed out.");
    Ok(())
}

pub async fn main(args: Vec<String>) -> i32 {
    let result = match args.first().map(String::as_str) {
        Some("setup") => setup(&args[1..]).await,
        Some("serve") => return serve().await,
        Some("signout") => signout().await,
        Some("fetch-compilers") => fetch_compilers().await,
        Some("start") => return match crate::contrib_easy::start(flag(&args, "--agent").as_deref()) {
            Ok(code) => code,
            Err(why) => {
                eprintln!("{why}");
                1
            }
        },
        _ => Err("usage: decomp-mcp-gateway match setup [GAME_ID] [--rom PATH] [--site URL] [--token T] [--accept-license] \
            [--no-register] [--start [--agent claude|codex]] | start [--agent claude|codex] | serve | fetch-compilers | signout".into()),
    };
    match result {
        Ok(()) => 0,
        Err(why) => {
            eprintln!("{why}");
            1
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn normalises_every_n64_byte_order_to_the_same_hash() {
        let z64: Vec<u8> = vec![0x80, 0x37, 0x12, 0x40, 1, 2, 3, 4];
        let v64: Vec<u8> = vec![0x37, 0x80, 0x40, 0x12, 2, 1, 4, 3];
        let n64: Vec<u8> = vec![0x40, 0x12, 0x37, 0x80, 4, 3, 2, 1];
        let want = sha1_hex(&z64);
        for rom in [v64, n64, z64] {
            assert_eq!(sha1_hex(&normalise(rom).unwrap()), want);
        }
        assert!(normalise(vec![0; 8]).is_err());
        assert_eq!(sha1_hex(b"abc"), "a9993e364706816aba3e25717850c26c9cd0d89d");
    }

    #[test]
    fn picks_parts_for_the_platform_and_falls_back_to_intel_on_apple_silicon() {
        let reg = registry().unwrap();
        let kmc = reg["gcc-2.7.2-kmc"].as_table().unwrap();
        let arm = parts_for(kmc, "macos-arm64").unwrap();
        assert_eq!(arm.len(), 2);
        assert!(arm.iter().all(|p| p["url"].as_str().unwrap().ends_with("-mac.tar.gz")));
        assert_eq!(parts_for(kmc, "linux-x86_64").unwrap().len(), 2);
        assert!(parts_for(reg["ido-7.1"].as_table().unwrap(), "macos-arm64").unwrap()[0]["url"].as_str().unwrap().contains("macos"));
        assert!(parts_for(kmc, "linux-arm64").is_err());
        // The SN64 builds run through the app's Python driver.
        let sn = supported(&reg, "sn-n64-281").unwrap_err();
        assert!(sn.contains("not supported by decomp-match"), "{sn}");
    }

    #[test]
    fn builds_the_apps_compile_command() {
        let reg = registry().unwrap();
        let argv = command(&reg, "ido-7.1", &["-O2".into()], Path::new("func.c"), Path::new("func.o"), Path::new("include")).unwrap();
        assert!(argv[0].ends_with("toolchains/ido-7.1/cc"));
        assert_eq!(&argv[1..], ["-c", "-O2", "-Iinclude", "func.c", "-o", "func.o"]);
    }

    fn work() -> Work {
        parse_work(&json!({"version": 1, "platform": "N64", "arch": "mips", "big_endian": true,
            "compilers": [{"toolchain": "ido-7.1", "flags": ["-O2"]}],
            "symbols": {"D_80100000": 0x8010_0000u32, "sized": [0x8010_0100u32, 8]},
            "rows": [["a".repeat(24), "func_80000400", "main", 0x8000_0400u32, 0x1000, 8, 0, [[0, 4, 0x8010_0000u32]]]]})).unwrap()
    }

    #[test]
    fn parses_the_work_file_and_names_addresses() {
        let work = work();
        assert_eq!(work.rows[0].relocs, vec![(0, 4, 0x8010_0000)]);
        assert_eq!(work.compilers[0].0, "ido-7.1");
        assert_eq!(work.label(0x8010_0004), "D_80100000+0x4");
        assert_eq!(work.label(0x8010_0100), "sized");
        assert_eq!(work.label(0x8010_0108), "D_80100108");
        assert_eq!(work.label(0x8000_0404), "func_80000400+0x4");
        assert!(work.row("nope").is_err());
    }

    #[test]
    fn disassembles_from_the_rom_with_relocation_names() {
        let work = work();
        let mut rom = vec![0u8; 0x1008];
        rom[0x1000..0x1008].copy_from_slice(&[0x0c, 0x04, 0x00, 0x00, 0x03, 0xe0, 0x00, 0x08]);
        let text = disassemble(&work, &rom, &work.rows[0]).unwrap();
        assert!(text.contains("jal") && text.contains("R_MIPS_26 D_80100000"), "{text}");
        assert!(text.contains("jr $ra"), "{text}");
    }

    #[tokio::test]
    async fn answers_json_rpc_without_a_setup() {
        let mut server: Result<Server, String> = Err("not set up".into());
        let init = handle(&mut server, json!({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {"protocolVersion": "2025-03-26"}})).await.unwrap();
        assert_eq!(init["result"]["protocolVersion"], "2025-03-26");
        let list = handle(&mut server, json!({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})).await.unwrap();
        let names: Vec<&str> = list["result"]["tools"].as_array().unwrap().iter().map(|t| t["name"].as_str().unwrap()).collect();
        assert!(names.contains(&"compile_and_score") && names.contains(&"submit_result"));
        let call = handle(&mut server, json!({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": {"name": "project_info"}})).await.unwrap();
        assert_eq!(call["result"]["isError"], true);
        assert!(handle(&mut server, json!({"jsonrpc": "2.0", "method": "notifications/initialized"})).await.is_none());
    }

    #[test]
    fn reads_bundle_parts() {
        use base64::Engine as _;
        let raw = br#"{"headers":{"main":"int x;"}}"#;
        let mut gz = flate2::write::GzEncoder::new(Vec::new(), flate2::Compression::default());
        gz.write_all(raw).unwrap();
        let text = base64::engine::general_purpose::STANDARD.encode(gz.finish().unwrap());
        assert_eq!(base64_gunzip(&text).unwrap(), raw);
    }
}
