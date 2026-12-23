"""The app compiles the repair library itself: kernels before it is imported, the plain modules in the background.

A fake native_build.py stands in for the library's, so no test compiles anything."""
import io
import subprocess
import sys

import pytest

from decompnet.app import native_library

# modules are "built" by writing <name>.built; every run is recorded
FAKE = '''import sys
from pathlib import Path
package = Path(sys.argv[sys.argv.index("--package") + 1])
with open(package / "runs", "a") as runs:
    runs.write(" ".join(sys.argv[3:]) + "\\n")
names = ["kernel", "one", "two", "three"] if "--all" in sys.argv else ["kernel"]
if "--only" in sys.argv:
    names = sys.argv[sys.argv.index("--only") + 1].split(",")
names = [name for name in names if not (package / (name + ".built")).exists()]
if "--list-missing" in sys.argv:
    print("\\n".join(names))
elif "--missing" in sys.argv:
    for name in names:
        # without linking, a plain module is only compiled: still missing until the library is linked
        (package / (name + (".object" if "--no-link" in sys.argv else ".built"))).touch()
'''


@pytest.fixture
def package(tmp_path, monkeypatch):
    folder = tmp_path / "decomprepair"
    folder.mkdir()
    (folder / "native_build.py").write_text(FAKE)
    monkeypatch.delenv("DECOMP_NATIVE_LIBRARY", raising=False)
    monkeypatch.setattr(native_library, "_has_c_compiler", lambda: True)
    monkeypatch.setattr(native_library.importlib.util, "find_spec", lambda name: object())
    return folder


def built(package):
    return sorted(path.stem for path in package.glob("*.built"))


def test_kernels_are_built_once(package):
    assert native_library.ensure_kernels(package)
    assert built(package) == ["kernel"]
    assert native_library.ensure_kernels(package)
    assert (package / "runs").read_text().splitlines().count("--missing") == 1


def test_the_rest_is_compiled_in_the_background_after_the_kernels(package):
    native_library.ensure_kernels(package)
    compiler = native_library.Compiler(package, delay=0, jobs=1)
    compiler.start()
    compiler.thread.join(60)
    assert built(package) == ["kernel", "one", "three", "two"]
    runs = (package / "runs").read_text().splitlines()
    assert [run for run in runs if "--only" in run and "--no-link" not in run] == []
    assert runs[-2] == "--all --missing"  # linked once, after the batches; then what is left is read
    assert compiler.snapshot() is None  # no row once it is done


def test_without_kernels_nothing_else_is_tried(package):
    compiler = native_library.Compiler(package, delay=0)
    compiler.start()
    compiler.thread.join(60)
    assert built(package) == []


def test_stop_ends_it_and_the_row_says_so(package):
    compiler = native_library.Compiler(package, delay=30)
    compiler.total, compiler.done = 4, 1
    assert compiler.snapshot()["state"] == "running" and "1 of 4" in compiler.snapshot()["detail"]
    compiler.stop()
    assert compiler.snapshot()["state"] == "stopping"
    compiler.start()
    compiler.thread.join(10)
    assert not compiler.thread.is_alive()


@pytest.mark.parametrize("reason", ["opt out", "old library", "bundle", "no compiler"])
def test_copies_that_cannot_compile_are_left_alone(package, tmp_path, monkeypatch, reason):
    if reason == "opt out":
        monkeypatch.setenv("DECOMP_NATIVE_LIBRARY", "0")
    elif reason == "old library":
        (package / "native_build.py").write_text("raise SystemExit('would remove every build')\n")
    elif reason == "bundle":
        package = package.rename(tmp_path / "x.app")
    else:
        monkeypatch.setattr(native_library, "_has_c_compiler", lambda: False)
    assert native_library.unavailable(package)
    assert not native_library.ensure_kernels(package)
    assert not (package / "runs").exists()


def test_the_app_builds_the_kernels_before_anything_imports_the_library():
    code = ("import sys\n"
            "from decompnet.app import cli, native_library\n"
            "def kernels():\n"
            "    print(sorted(name for name in sys.modules if name.split('.')[0] == 'decomprepair'))\n"
            "    raise SystemExit(0)\n"
            "native_library.ensure_kernels = kernels\n"
            "cli.run(None)\n")
    out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True).stdout
    assert out.strip() == "[]"


def test_a_library_from_another_ref_is_outdated(package, monkeypatch):
    monkeypatch.setattr(native_library, 'repair_library_pin', lambda: {'ref': 'new', 'url': 'https://x', 'sha256': 'y'})
    bin_folder = package / 'bin'
    bin_folder.mkdir(exist_ok=True)
    (bin_folder / native_library._rust_lib_name()).write_bytes(b'lib')
    (bin_folder / native_library.REPAIR_LIBRARY_MARK).write_text('old', encoding='ascii')
    assert native_library.repair_library_outdated(package)
    (bin_folder / native_library.REPAIR_LIBRARY_MARK).write_text('new', encoding='ascii')
    assert not native_library.repair_library_outdated(package)


# ---- the pinned Rust library's Cargo build: its own memory cap (#6874), and a failure that is not repeated at every start

GB = 1 << 30


@pytest.mark.parametrize("total, cap, jobs", [(64 * GB, 16 * GB, None), (32 * GB, 16 * GB, None), (16 * GB, 12 * GB, None),
                                              (12 * GB, 8 * GB, 2), (8 * GB, 4 * GB, 1), (4 * GB, 2 * GB, 1)])
def test_the_library_build_gets_a_cap_the_machine_can_afford(monkeypatch, total, cap, jobs):
    monkeypatch.delenv("DECOMP_REPAIR_LIBRARY_MEMORY_MB", raising=False)
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: total)
    assert native_library.repair_build_memory() == cap
    assert native_library.repair_build_jobs(cap) == jobs
    monkeypatch.setenv("DECOMP_REPAIR_LIBRARY_MEMORY_MB", "20480")
    assert native_library.repair_build_memory() == 20 * GB


@pytest.fixture
def cargo_build(tmp_path, monkeypatch):
    """A pinned library whose download, unpacking and cargo are stand-ins; `runs` records each cargo command with the
    environment it got, and `result` is what cargo does: (returncode, stderr), the library file made on 0."""
    from decompnet import toolchains
    for name in ("DECOMP_NATIVE_LIBRARY", "DECOMP_RUST_CORE", "DECOMP_BUILD_RUST", "DECOMP_REPAIR_LIBRARY_MEMORY_MB"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(toolchains, "data_dir", lambda: tmp_path / "data")
    pin = {"ref": "c" * 40, "url": "https://example.invalid/x.tar.gz", "sha256": "0" * 64}
    monkeypatch.setattr(native_library, "repair_library_pin", lambda: pin)
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: 32 * GB)
    monkeypatch.setattr(native_library.limits, "_systemd_run", lambda: "/usr/bin/systemd-run")
    monkeypatch.setattr(native_library.shutil, "which", lambda name: f"/usr/bin/{name}")
    monkeypatch.setattr(native_library, "_fetch", lambda url, sha, archive: True)

    def unpack(archive, folder):
        (folder / "crate").mkdir(parents=True)
        (folder / "crate" / "Cargo.toml").write_text('[package]\nname = "decomprepair-core"\nversion = "1.0.0"\n')
        return folder / "crate"

    monkeypatch.setattr(native_library, "_unpack", unpack)
    state = {"runs": [], "result": (0, "")}

    def run(argv, **kwargs):
        if "cargo" not in " ".join(argv):
            return subprocess.CompletedProcess(argv, 0, "", "")
        state["runs"].append((argv, kwargs["env"]))
        code, stderr = state["result"]
        if code == 0:
            target = argv[argv.index("--target-dir") + 1]
            library = native_library.Path(target) / "release" / native_library._rust_lib_name()
            library.parent.mkdir(parents=True, exist_ok=True)
            library.write_bytes(b"lib")
        return subprocess.CompletedProcess(argv, code, "", stderr)

    class Popen:
        """`_execute`'s process: ended by the time it is asked."""
        pid, stdout, stderr = 0, io.StringIO(), io.StringIO()

        def __init__(self, argv, **kwargs):
            self.done = run(argv, **kwargs)
            self.returncode = self.done.returncode

        def communicate(self, timeout=None):
            return self.done.stdout, self.done.stderr

    monkeypatch.setattr(native_library.subprocess, "Popen", Popen)
    monkeypatch.setattr(native_library.limits, "attach_job", lambda proc: None)
    package = tmp_path / "site" / "decomprepair"
    (package / "bin").mkdir(parents=True)
    state["package"] = package
    return state


def test_the_cargo_build_runs_under_its_own_cap_and_other_commands_keep_theirs(cargo_build):
    assert native_library.ensure_repair_library(cargo_build["package"])
    (argv, env), = cargo_build["runs"]
    assert "MemoryMax=16384M" in argv and "MemorySwapMax=0" in argv  # #6874: the build peaks at 11.3 GB
    assert "CARGO_BUILD_JOBS" not in env and env["CARGO_PROFILE_RELEASE_INCREMENTAL"] == "true"
    assert "MemoryMax=8192M" in native_library.limits.capped(["make"])  # everything else: half the memory, at most 8 GB


def test_a_small_machine_builds_with_fewer_jobs(cargo_build, monkeypatch):
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: 8 * GB)
    assert native_library.ensure_repair_library(cargo_build["package"])
    (argv, env), = cargo_build["runs"]
    assert "MemoryMax=4096M" in argv and env["CARGO_BUILD_JOBS"] == "1"


def test_a_build_killed_at_its_cap_is_not_tried_again_at_every_start(cargo_build, monkeypatch, caplog):
    cargo_build["result"] = (101, "error: could not compile `decomprepair-core`\n(signal: 9, SIGKILL: kill)")
    package = cargo_build["package"]
    assert not native_library.ensure_repair_library(package)
    assert "ran out of its 16384 MiB memory cap" in caplog.text and "DECOMP_REPAIR_LIBRARY_MEMORY_MB" in caplog.text
    for _ in range(3):  # the next starts
        assert not native_library.ensure_repair_library(package)
    assert len(cargo_build["runs"]) == 1
    # more memory to give it (or a new pin): it is tried again, and a success forgets the failure
    monkeypatch.setenv("DECOMP_REPAIR_LIBRARY_MEMORY_MB", "20480")
    cargo_build["result"] = (0, "")
    assert native_library.ensure_repair_library(package)
    assert len(cargo_build["runs"]) == 2 and "MemoryMax=20480M" in cargo_build["runs"][1][0]
    assert native_library.failed_before(native_library.repair_library_pin()) is None


def test_a_machine_with_more_memory_tries_again(cargo_build, monkeypatch):
    cargo_build["result"] = (101, "(signal: 9, SIGKILL: kill)")
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: 16 * GB)
    assert not native_library.ensure_repair_library(cargo_build["package"])
    assert native_library.failed_before(native_library.repair_library_pin())
    monkeypatch.setattr(native_library.limits, "_total_memory", lambda: 32 * GB)
    assert native_library.failed_before(native_library.repair_library_pin()) is None


def test_a_build_that_could_not_start_is_not_remembered(cargo_build, monkeypatch):
    def broken(argv, **kwargs):
        raise OSError("no such file")

    monkeypatch.setattr(native_library.subprocess, "Popen", broken)
    assert not native_library.ensure_repair_library(cargo_build["package"])
    assert native_library.failed_before(native_library.repair_library_pin()) is None
