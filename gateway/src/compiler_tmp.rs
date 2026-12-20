//! A compiler's own scratch files go in its compile folder, never the user's temp folder.
use std::path::Path;
use std::process::Command;

/// The folder inside a compile folder that holds the compiler's own temp files (compiler.py's `PRIVATE_TMP`).
pub const FOLDER: &str = ".tmp";

/// IDO's `cc` (`ctm*` files) and SN's `cc1n64.exe` (`cta<pid>`) write scratch to TMPDIR and delete it as they exit.
/// A compile stopped part-way (a timeout, a stopped search) left it in the user's temp folder: 118,000 files in a
/// day of Autopilot. Inside the compile folder it goes when the folder does, on the compiler RAM disk when there is one.
pub fn private_tmp(cmd: &mut Command, cwd: &Path) {
    let folder = cwd.join(FOLDER);
    if std::fs::create_dir_all(&folder).is_err() {
        return; // (the compiler's own temp folder still works; only cleanup after a stop is lost)
    }
    // Absolute: a relative TMPDIR would be read against the compiler's working directory, which is `cwd` itself.
    let folder = std::fs::canonicalize(&folder).unwrap_or(folder);
    for key in ["TMPDIR", "TMP", "TEMP"] {
        cmd.env(key, &folder);
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compiler_temp_files_land_in_the_compile_folder() {
        let work = std::env::temp_dir().join(format!("compiler-tmp-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&work);
        std::fs::create_dir_all(&work).unwrap();
        let mut cmd = Command::new("sh");
        cmd.args(["-c", "echo x > \"$TMPDIR/ctmTEST\" && printf %s \"$TMP|$TEMP\""]).current_dir(&work);
        private_tmp(&mut cmd, &work);
        let out = cmd.output().unwrap();
        assert!(out.status.success());
        let folder = std::fs::canonicalize(work.join(FOLDER)).unwrap();
        assert!(folder.join("ctmTEST").is_file());
        assert_eq!(String::from_utf8(out.stdout).unwrap(), format!("{0}|{0}", folder.display()));
        std::fs::remove_dir_all(&work).unwrap();
    }
}
