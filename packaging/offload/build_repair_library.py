"""Build the pinned decomp-repair Rust library for the offload worker's image, in a build stage of its own.

It reads only src/decompnet/repair_library.toml, so the stage (and its ten minutes of rustc) is reused until the pin
moves; the app's own build (app/native_library.py) needs the whole package, which changes with every commit. The
library file goes to OUT/<ref>/, the folder native_library keeps it in, so the app only copies it in.
Standard library only: it runs before the app is installed.
"""
import hashlib
import shutil
import subprocess
import sys
import tarfile
import tomllib
import urllib.request
from pathlib import Path

pin_file, out = Path(sys.argv[1]), Path(sys.argv[2])
pin = tomllib.loads(pin_file.read_text())["source"]
work = Path("/tmp/repair-library")
work.mkdir(parents=True, exist_ok=True)
archive = work / "source.tar.gz"
with urllib.request.urlopen(pin["url"], timeout=300) as response:
    archive.write_bytes(response.read())
if hashlib.sha256(archive.read_bytes()).hexdigest() != pin["sha256"]:
    sys.exit(f"the repair library's archive does not match its pinned SHA-256 ({pin['ref']})")
with tarfile.open(archive) as tar:
    tar.extractall(work / "source")  # Debian's Python 3.11 has no filter=; the archive matched its pinned SHA-256
(source,) = [path for path in (work / "source").iterdir() if path.is_dir()]
if sys.argv[3:4] == ["--fetch-only"]:  # the image builds it in a later stage, after its dependencies are cooked
    shutil.copytree(source, sys.argv[4])
    print(f"repair library {pin['version']} ({pin['ref'][:12]}) fetched")
    sys.exit(0)
subprocess.run(["cargo", "build", "--release", "--lib", "--locked", "--manifest-path", str(source / "Cargo.toml"),
                "--target-dir", str(work / "target")], check=True)
folder = out / pin["ref"]
folder.mkdir(parents=True, exist_ok=True)
shutil.copy2(work / "target" / "release" / "libdecomprepair_core.so", folder / "libdecomprepair_core.so")
print(f"repair library {pin['version']} ({pin['ref'][:12]}) built")
