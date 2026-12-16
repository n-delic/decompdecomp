//! What makes `match setup` nearly effortless (contrib.rs): finding the user's ROM by its SHA-1, opening the sign-in
//! page, registering the MCP server with the agents installed, a stable copy of the binary, and starting an agent.
//! Everything here only reads the ROM locally; nothing in it sends anything anywhere.

use std::io::Read as _;
use std::path::{Path, PathBuf};

use serde_json::{json, Value};

pub(crate) const MIN_ROM: u64 = 4 << 20;
pub(crate) const MAX_ROM: u64 = 128 << 20;
const DEPTH: usize = 4;
const EXTENSIONS: [&str; 5] = ["z64", "n64", "v64", "rom", "bin"];
pub(crate) const PROMPT: &str = "Use the decomp-match tools: claim a function in this game, write C until \
compile_and_score gives 0, then submit_result. Repeat.";

/// Where people keep ROMs and where emulators keep theirs.
pub(crate) fn search_roots(home: &Path) -> Vec<PathBuf> {
    let mut roots: Vec<PathBuf> = ["Downloads", "Documents", "Desktop", "ROMs", "roms", "Games"].iter().map(|d| home.join(d)).collect();
    for app in ["OpenEmu", "Ares", "mupen64plus", "simple64"] {
        roots.push(home.join("Library/Application Support").join(app));
    }
    for app in ["mupen64plus", "ares", "RMG", "simple64"] {
        roots.push(home.join(".local/share").join(app));
    }
    for app in ["mupen64plus", "RMG"] {
        roots.push(home.join(".config").join(app));
    }
    roots
}

fn extension(name: &str) -> Option<String> {
    Path::new(name).extension().and_then(|e| e.to_str()).map(str::to_ascii_lowercase)
}

/// A ROM found: where it is, its normalised SHA-1, and the bytes when it came out of a zip.
pub(crate) struct Found {
    pub path: PathBuf,
    pub sha1: String,
    pub zipped: Option<Vec<u8>>,
}

fn walk(dir: &Path, depth: usize, out: &mut Vec<PathBuf>) {
    let Ok(items) = std::fs::read_dir(dir) else { return };
    for item in items.flatten() {
        let path = item.path();
        let Ok(kind) = item.file_type() else { continue };
        if kind.is_dir() {
            if depth > 0 && !item.file_name().to_string_lossy().starts_with('.') {
                walk(&path, depth - 1, out);
            }
        } else if kind.is_file() {
            let ext = extension(&item.file_name().to_string_lossy()).unwrap_or_default();
            let size = item.metadata().map(|m| m.len()).unwrap_or(0);
            let rom = EXTENSIONS.contains(&ext.as_str()) && (MIN_ROM..=MAX_ROM).contains(&size);
            if rom || (ext == "zip" && size <= MAX_ROM * 2) {
                out.push(path);
            }
        }
    }
}

/// Every N64 ROM under the roots (zips opened in memory), each with its SHA-1 in .z64 order. `wanted` stops at the
/// first match for it; `accept` decides for the others (a site that knows the game), in the order found.
pub(crate) fn find_rom(roots: &[PathBuf], wanted: Option<&str>, mut accept: impl FnMut(&str) -> bool) -> Option<Found> {
    let mut files = Vec::new();
    for root in roots {
        walk(root, DEPTH, &mut files);
    }
    let mut good = |sha1: &str| wanted.map_or_else(|| accept(sha1), |w| w.eq_ignore_ascii_case(sha1));
    for path in files {
        if extension(&path.to_string_lossy()).as_deref() == Some("zip") {
            let Ok(file) = std::fs::File::open(&path) else { continue };
            let Ok(mut archive) = zip::ZipArchive::new(file) else { continue };
            for i in 0..archive.len() {
                let Ok(mut entry) = archive.by_index(i) else { continue };
                let ext = extension(entry.name()).unwrap_or_default();
                if !EXTENSIONS.contains(&ext.as_str()) || !(MIN_ROM..=MAX_ROM).contains(&entry.size()) {
                    continue;
                }
                let mut data = Vec::with_capacity(entry.size() as usize);
                if entry.read_to_end(&mut data).is_err() {
                    continue;
                }
                let Ok(rom) = crate::contrib::normalise(data) else { continue };
                let sha1 = crate::contrib::sha1_hex(&rom);
                if good(&sha1) {
                    return Some(Found { path, sha1, zipped: Some(rom) });
                }
            }
        } else {
            let Ok(data) = std::fs::read(&path) else { continue };
            let Ok(rom) = crate::contrib::normalise(data) else { continue };
            let sha1 = crate::contrib::sha1_hex(&rom);
            if good(&sha1) {
                return Some(Found { path, sha1, zipped: None });
            }
        }
    }
    None
}

// ---------------------------------------------------------------- the desktop

/// Open a page in the browser; a failure is fine (the address is printed too).
pub(crate) fn open_url(url: &str) {
    let opener = if cfg!(target_os = "macos") { "open" } else if cfg!(windows) { "explorer" } else { "xdg-open" };
    let _ = std::process::Command::new(opener).arg(url).stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null()).spawn();
}

pub(crate) fn on_path(program: &str) -> Option<PathBuf> {
    let paths = std::env::var_os("PATH")?;
    std::env::split_paths(&paths).map(|d| d.join(program)).find(|p| p.is_file())
}

/// Put the sign-in code on the clipboard when a clipboard tool is there. True when it was.
pub(crate) fn copy(text: &str) -> bool {
    use std::io::Write as _;
    for (tool, args) in [("pbcopy", &[][..]), ("wl-copy", &[][..]), ("xclip", &["-selection", "clipboard"][..])] {
        if on_path(tool).is_none() {
            continue;
        }
        let Ok(mut child) = std::process::Command::new(tool).args(args).stdin(std::process::Stdio::piped())
            .stdout(std::process::Stdio::null()).stderr(std::process::Stdio::null()).spawn() else { continue };
        let wrote = child.stdin.take().map(|mut s| s.write_all(text.as_bytes()).is_ok()).unwrap_or(false);
        if wrote && child.wait().map(|s| s.success()).unwrap_or(false) {
            return true;
        }
    }
    false
}

/// Install the binary at ~/.local/bin, so the agents' settings name a path that stays. Returns the path to register.
pub(crate) fn stable_binary(home: &Path) -> PathBuf {
    let Ok(me) = std::env::current_exe() else { return PathBuf::from("decomp-mcp-gateway") };
    let name = if cfg!(windows) { "decomp-mcp-gateway.exe" } else { "decomp-mcp-gateway" };
    let target = home.join(".local/bin").join(name);
    let same = |a: &Path, b: &Path| std::fs::canonicalize(a).ok().zip(std::fs::canonicalize(b).ok()).is_some_and(|(a, b)| a == b);
    if same(&me, &target) {
        return target;
    }
    let partial = target.with_extension("partial");
    let copied = std::fs::create_dir_all(target.parent().unwrap()).is_ok()
        && std::fs::copy(&me, &partial).is_ok()
        && std::fs::rename(&partial, &target).is_ok();
    if copied {
        eprintln!("Installed this program at {}.", target.display());
        target
    } else {
        eprintln!("Couldn't copy this program to {}: the agents will use {}.", target.display(), me.display());
        me
    }
}

// ---------------------------------------------------------------- the agents

/// The Claude Code command that registers the server for every folder (`--scope user`).
pub(crate) fn claude_add(binary: &Path) -> Vec<String> {
    ["mcp", "add", "--scope", "user", "decomp-match", "--"].iter().map(|s| s.to_string())
        .chain([binary.display().to_string(), "match".into(), "serve".into()]).collect()
}

fn toml_string(text: &str) -> String {
    serde_json::to_string(text).unwrap_or_default() // a JSON string is a valid TOML basic string
}

/// Codex's config.toml with the server's table added, or None when it's already there.
pub(crate) fn codex_merge(text: &str, binary: &Path) -> Option<String> {
    if text.lines().any(|l| l.trim() == "[mcp_servers.decomp-match]" || l.trim() == "[mcp_servers.\"decomp-match\"]") {
        return None;
    }
    let mut out = text.to_string();
    if !out.is_empty() && !out.ends_with('\n') {
        out.push('\n');
    }
    out.push_str(&format!("\n[mcp_servers.decomp-match]\ncommand = {}\nargs = [\"match\", \"serve\"]\n",
        toml_string(&binary.display().to_string())));
    Some(out)
}

/// A JSON settings file with `entry` at `section`.decomp-match; None when it's already exactly that.
pub(crate) fn json_merge(text: &str, section: &str, entry: Value) -> Result<Option<String>, String> {
    let mut value: Value = if text.trim().is_empty() { json!({}) } else {
        serde_json::from_str(text).map_err(|e| format!("isn't valid JSON ({e}), so it was left alone"))?
    };
    let root = value.as_object_mut().ok_or("isn't a JSON object, so it was left alone")?;
    let servers = root.entry(section).or_insert_with(|| json!({}));
    let servers = servers.as_object_mut().ok_or("has a section that isn't an object, so it was left alone")?;
    if servers.get("decomp-match") == Some(&entry) {
        return Ok(None);
    }
    servers.insert("decomp-match".into(), entry);
    Ok(Some(serde_json::to_string_pretty(&value).unwrap() + "\n"))
}

pub(crate) fn cursor_entry(binary: &Path) -> Value {
    json!({"command": binary.display().to_string(), "args": ["match", "serve"]})
}

pub(crate) fn opencode_entry(binary: &Path) -> Value {
    json!({"type": "local", "command": [binary.display().to_string(), "match", "serve"], "enabled": true})
}

fn update(path: &Path, merged: Result<Option<String>, String>, agent: &str, done: &mut Vec<String>) {
    match merged {
        Ok(Some(text)) => match std::fs::write(path, text) {
            Ok(()) => done.push(agent.to_string()),
            Err(e) => eprintln!("{agent}: couldn't write {}: {e}", path.display()),
        },
        Ok(None) => done.push(format!("{agent} (already)")),
        Err(why) => eprintln!("{agent}: {} {why}", path.display()),
    }
}

/// Register `binary match serve` with every agent installed here. Returns the agents set up.
pub(crate) fn register(home: &Path, binary: &Path) -> Vec<String> {
    let mut done = Vec::new();
    if let Some(claude) = on_path("claude") {
        let run = |args: &[String]| std::process::Command::new(&claude).args(args).output();
        let mut result = run(&claude_add(binary));
        if result.as_ref().is_ok_and(|o| !o.status.success()) {
            // Already there (perhaps at another path): replace it.
            let _ = run(&["mcp", "remove", "--scope", "user", "decomp-match"].map(String::from));
            result = run(&claude_add(binary));
        }
        match result {
            Ok(o) if o.status.success() => done.push("Claude Code".into()),
            Ok(o) => eprintln!("Claude Code: {}", String::from_utf8_lossy(&o.stderr).trim()),
            Err(e) => eprintln!("Claude Code: {e}"),
        }
    }
    if home.join(".codex").is_dir() {
        let path = home.join(".codex/config.toml");
        let text = std::fs::read_to_string(&path).unwrap_or_default();
        update(&path, Ok(codex_merge(&text, binary)), "Codex", &mut done);
    }
    if home.join(".cursor").is_dir() {
        let path = home.join(".cursor/mcp.json");
        let text = std::fs::read_to_string(&path).unwrap_or_default();
        update(&path, json_merge(&text, "mcpServers", cursor_entry(binary)), "Cursor", &mut done);
    }
    if home.join(".config/opencode").is_dir() {
        let path = home.join(".config/opencode/opencode.json");
        let text = std::fs::read_to_string(&path).unwrap_or_default();
        update(&path, json_merge(&text, "mcp", opencode_entry(binary)), "opencode", &mut done);
    }
    done
}

/// Start an agent in this folder with the matching prompt: the one named, else the first installed.
pub(crate) fn start(agent: Option<&str>) -> Result<i32, String> {
    let agents = ["claude", "codex"];
    let chosen = match agent {
        Some(a) if agents.contains(&a) => on_path(a).ok_or_else(|| format!("{a} isn't installed (not on PATH)."))?,
        Some(a) => return Err(format!("decomp-match can start claude or codex, not {a}.")),
        None => agents.iter().find_map(|a| on_path(a))
            .ok_or("Neither Claude Code (claude) nor Codex (codex) is installed: install one, then run match start.")?,
    };
    // In a folder of its own, where the agent keeps its drafts: not wherever the user happens to be (their home folder
    // made Claude Code ask whether to trust all of it).
    let work = super::contrib::home()?.join("work");
    std::fs::create_dir_all(&work).map_err(|e| format!("{}: {e}", work.display()))?;
    eprintln!("Starting {} in {}", chosen.display(), work.display());
    let status = std::process::Command::new(chosen).arg(PROMPT).current_dir(&work).status().map_err(|e| e.to_string())?;
    Ok(status.code().unwrap_or(1))
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::io::Write as _;

    fn rom(seed: u8) -> Vec<u8> {
        let mut data = vec![seed; MIN_ROM as usize];
        data[..4].copy_from_slice(&[0x80, 0x37, 0x12, 0x40]);
        data[4] = seed.wrapping_add(1);
        data
    }

    fn scratch(name: &str) -> PathBuf {
        let dir = std::env::temp_dir().join(format!("decomp-match-test-{name}-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(&dir).unwrap();
        dir
    }

    #[test]
    fn finds_roms_by_hash_plain_byteswapped_and_zipped() {
        let dir = scratch("roms");
        let nested = dir.join("Downloads/a/b");
        std::fs::create_dir_all(&nested).unwrap();
        let (one, two, three) = (rom(1), rom(2), rom(3));
        std::fs::write(nested.join("one.z64"), &one).unwrap();
        let mut swapped = two.clone();
        swapped.as_chunks_mut::<2>().0.iter_mut().for_each(|p| p.swap(0, 1));
        std::fs::write(dir.join("Downloads/two.v64"), &swapped).unwrap();
        let mut writer = zip::ZipWriter::new(std::fs::File::create(dir.join("Downloads/three.zip")).unwrap());
        writer.start_file("Game (USA).n64", zip::write::SimpleFileOptions::default()).unwrap();
        let mut little = three.clone();
        little.as_chunks_mut::<4>().0.iter_mut().for_each(|w| w.reverse());
        writer.write_all(&little).unwrap();
        writer.finish().unwrap();
        std::fs::write(dir.join("Downloads/small.z64"), &one[..1024]).unwrap();
        let roots = search_roots(&dir);
        let sha = |r: &[u8]| crate::contrib::sha1_hex(r);
        let found = find_rom(&roots, Some(&sha(&one)), |_| false).unwrap();
        assert!(found.path.ends_with("a/b/one.z64") && found.zipped.is_none());
        let found = find_rom(&roots, Some(&sha(&two).to_uppercase()), |_| false).unwrap();
        assert!(found.path.ends_with("two.v64"));
        let found = find_rom(&roots, Some(&sha(&three)), |_| false).unwrap();
        assert!(found.path.ends_with("three.zip"));
        assert_eq!(found.zipped.unwrap(), three);
        // Without a game: the first the site knows.
        let known = sha(&two);
        assert_eq!(find_rom(&roots, None, |s| s == known).unwrap().sha1, known);
        assert!(find_rom(&roots, Some("0000"), |_| true).is_none());
        let _ = std::fs::remove_dir_all(&dir);
    }

    #[test]
    fn merges_agent_settings_once() {
        let bin = Path::new("/home/u/.local/bin/decomp-mcp-gateway");
        let codex = codex_merge("model = \"x\"", bin).unwrap();
        assert!(codex.starts_with("model = \"x\"\n"));
        assert!(codex.contains("[mcp_servers.decomp-match]\ncommand = \"/home/u/.local/bin/decomp-mcp-gateway\"\nargs = [\"match\", \"serve\"]"));
        assert!(codex.parse::<toml::Table>().is_ok());
        assert!(codex_merge(&codex, bin).is_none());

        let cursor = json_merge(r#"{"mcpServers": {"other": {"command": "x"}}}"#, "mcpServers", cursor_entry(bin)).unwrap().unwrap();
        let value: Value = serde_json::from_str(&cursor).unwrap();
        assert_eq!(value["mcpServers"]["other"]["command"], "x");
        assert_eq!(value["mcpServers"]["decomp-match"]["args"], json!(["match", "serve"]));
        assert!(json_merge(&cursor, "mcpServers", cursor_entry(bin)).unwrap().is_none());

        let open = json_merge("", "mcp", opencode_entry(bin)).unwrap().unwrap();
        let value: Value = serde_json::from_str(&open).unwrap();
        assert_eq!(value["mcp"]["decomp-match"]["type"], "local");
        assert_eq!(value["mcp"]["decomp-match"]["command"][1], "match");
        assert!(json_merge(&open, "mcp", opencode_entry(bin)).unwrap().is_none());
        assert!(json_merge("[1]", "mcp", opencode_entry(bin)).is_err());
    }

    #[test]
    fn builds_the_claude_command() {
        assert_eq!(claude_add(Path::new("/b/decomp-mcp-gateway")),
            ["mcp", "add", "--scope", "user", "decomp-match", "--", "/b/decomp-mcp-gateway", "match", "serve"]);
    }
}
