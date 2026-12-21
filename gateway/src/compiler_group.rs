//! A compiler is stopped together with everything it started.
use std::process::{Child, Command};

/// Start the compiler in a process group of its own, so `stop` reaches what it starts. IDO's `cc` is a driver: it runs
/// `cfe`, `uopt`, `ugen` and `as1` as processes of their own. Stopping only `cc` at the compile's deadline left `uopt`
/// running, and `uopt` never ends on some sources: three of them had each used a processor for nine hours, in one
/// compile slot, until the app was restarted. The group stays in the session, so the app's own stop (limits.stop_group,
/// which reads the session) still finds it.
pub fn own_group(cmd: &mut Command) {
    #[cfg(unix)]
    {
        use std::os::unix::process::CommandExt;
        cmd.process_group(0);
    }
    #[cfg(not(unix))]
    let _ = cmd;
}

/// Signal the group `own_group` made for the process `pid`. Only while that process is not reaped: until then its
/// number, and so its group's, cannot have gone to another process.
pub fn stop_group(pid: u32) {
    #[cfg(unix)]
    {
        extern "C" {
            fn killpg(pgrp: i32, sig: i32) -> i32;
        }
        const SIGKILL: i32 = 9;
        if pid > 1 {
            unsafe { killpg(pid as i32, SIGKILL) };
        }
    }
    #[cfg(not(unix))]
    let _ = pid;
}

/// Stop a compiler started with `own_group` and everything it started, and reap it.
pub fn stop(child: &mut Child) {
    stop_group(child.id());
    let _ = child.kill();
    let _ = child.wait();
}

#[cfg(all(test, unix))]
mod tests {
    use super::*;
    use std::time::{Duration, Instant};

    fn alive(pid: &str) -> bool {
        Command::new("kill").args(["-0", pid]).stderr(std::process::Stdio::null()).status().map(|s| s.success()).unwrap_or(false)
    }

    #[test]
    fn stopping_a_driver_stops_the_compiler_it_started() {
        let work = std::env::temp_dir().join(format!("compiler-group-test-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&work);
        std::fs::create_dir_all(&work).unwrap();
        let note = work.join("pid");
        // A driver that starts a pass which never ends, as `cc` starts `uopt`, and waits for it.
        let script = format!("sleep 600 & echo $! > '{}'; wait", note.display());
        let mut cmd = Command::new("sh");
        cmd.args(["-c", &script]);
        own_group(&mut cmd);
        let mut child = cmd.spawn().unwrap();
        let deadline = Instant::now() + Duration::from_secs(10);
        let pass = loop {
            let text = std::fs::read_to_string(&note).unwrap_or_default();
            if text.ends_with('\n') {
                break text.trim().to_string();
            }
            assert!(Instant::now() < deadline, "the driver never started its pass");
            std::thread::sleep(Duration::from_millis(10));
        };
        assert!(alive(&pass));
        stop(&mut child);
        let deadline = Instant::now() + Duration::from_secs(10);
        while alive(&pass) {
            assert!(Instant::now() < deadline, "the pass outlived its driver");
            std::thread::sleep(Duration::from_millis(10));
        }
        std::fs::remove_dir_all(&work).unwrap();
    }
}
