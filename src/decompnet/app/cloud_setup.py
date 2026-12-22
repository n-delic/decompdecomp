"""One click sets up the Deep Permuter's cloud worker on the user's own Google Cloud account (cloud_offload.py).

The user's Google Cloud CLI (gcloud) does the work, signed in as them, so the app never holds a Google credential:
1. sign in (gcloud opens the browser) unless an account is already active;
2. use the project from the last setup, or create one and link it to the user's first open billing account;
3. turn on Cloud Run, Artifact Registry and Cloud Build, and make the image repository;
4. build the worker's image in Cloud Build from this app's source (or, for an installed app without its source,
   GitHub's archive of main), with the IDO compilers only when the user already accepted them here, since the image
   stays private to their project;
5. deploy it to Cloud Run (scales to zero: no search, no bill) with a new random token, and save address and token.

Running it again updates the worker in the same project. Everything runs as a job with a log and Stop.

`target="spot"` puts the same image on one spot VM instead (a fifth to a tenth of the price per core, but Google may
take it back): the VM runs packaging/offload/spot-vm-startup.sh, which powers it off once the worker has been idle,
and before each run `prepare` starts it and opens an SSH tunnel to it, so the worker is never on the internet.
"""
from __future__ import annotations

import json
import os
import re
import secrets
import shutil
import subprocess
import tarfile
import tempfile
import threading
import time
from pathlib import Path

from ..network import NetworkError

REGION = "us-central1"
REPOSITORY = "decomp"
SERVICE = "offload-worker"
VM = "decomp-offload"
ZONE = "us-central1-a"
MACHINE = "c2d-highcpu-16"
# A project whose compilers all have Linux Arm builds (KMC GCC, IDO: #8014) runs on an Arm spot VM from the arm64 image
# (#8034): its 16 vCPUs are 16 whole cores (C2D's are 8, two threads each) at about the same spot price per vCPU.
ARM_MACHINE = "t2a-standard-16"
ARM_TAG = "arm64"
SPOT_PARALLEL = 4  # searches at once on its 16 cores
SPOT_IDLE_MINUTES = 15
SPOT_URL = "http://127.0.0.1:18080"  # what the settings show for spot VMs; each run's tunnel gets its own free port
SOURCE_REPOSITORY = "RetroReversing/decompdecomp"
SERVICES = ("compute.googleapis.com", "run.googleapis.com", "artifactregistry.googleapis.com", "cloudbuild.googleapis.com")
GCLOUD_PLACES = ("/opt/homebrew/bin/gcloud", "/usr/local/bin/gcloud", "~/google-cloud-sdk/bin/gcloud",
                 "/usr/lib/google-cloud-sdk/bin/gcloud", "/snap/bin/gcloud")


def gcloud() -> str:
    found = shutil.which("gcloud") or next((str(Path(p).expanduser()) for p in GCLOUD_PLACES
                                            if Path(p).expanduser().is_file()), None)
    if not found:
        raise NetworkError("Install the Google Cloud CLI first (https://cloud.google.com/sdk/docs/install; on a Mac: "
                           "brew install --cask google-cloud-sdk), then click Set up again.")
    return found


def _state_path(net) -> Path:
    return Path(net.workspace) / ".decomp" / "offload-gcp.json"


def _state(net) -> dict:
    try:
        return json.loads(_state_path(net).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


STAGES = {"chef": "Building the Rust build tools", "gateway-source": "Reading the Rust gateway's dependencies",
          "gateway": "Compiling the Rust gateway", "repair-source": "Downloading the repair library's source",
          "repair": "Compiling the repair library (Rust)", "compilers-manifest": "Listing the compilers to install",
          "python": "Installing the Python packages"}
STEP = re.compile(r"^#(\d+) \[([\w.-]+) +(\d+)/(\d+)\] (.*)$")


class BuildNarrator:
    """Turns Cloud Build's raw BuildKit output into lines a person can follow: which part starts, which was reused
    from the last build, how long each took, the upload; and a "still working" line when a step runs for long, so a
    20-minute build never looks frozen."""

    def __init__(self, log, every: float = 60.0, clock=time.monotonic):
        self.log, self.every, self.clock = log, every, clock
        self.steps: dict[str, str] = {}
        self.started = self.last = clock()
        self.current = "Uploading this app's source to Cloud Build"
        self.said: set[str] = set()

    def _say(self, line: str) -> None:
        minutes = int((self.clock() - self.started) // 60)
        self.log(f"[{minutes:>2} min] {line}")
        self.last = self.clock()

    def _part(self, stage: str, text: str) -> str:
        if stage.startswith("stage-"):  # the final image's own steps
            if "install_free.py" in text:
                return "Installing the compilers (about 80 downloads)"
            if "uv sync" in text:
                return "Installing this app into the image"
            return "Assembling the image"
        return STAGES.get(stage, stage)

    def __call__(self, raw: str) -> None:
        line = re.sub(r"^Step #\d+(?: - \"[^\"]*\")?: ", "", raw.strip())  # a build of several steps prefixes each line
        if line.startswith("Reusing the compilers image"):
            self._say("Reused the compilers image: the compiler list hasn't changed, so nothing to install or upload")
        elif line.startswith("Building the compilers image"):
            self.current = "Building the compilers image (the compiler list changed; about 10 minutes, then reused)"
            self._say(f"{self.current}…")
        elif match := STEP.match(line):
            number, stage, _, _, text = match.groups()
            if number not in self.steps:
                self.steps[number] = self._part(stage, text)
                if text.startswith("RUN") and (part := self.steps[number]) not in self.said:
                    self.said.add(part)
                    self.current = part
                    self._say(f"{part}…")
        elif (match := re.match(r"^#(\d+) CACHED$", line)) and match.group(1) in self.steps:
            part = self.steps[match.group(1)]
            if part not in self.said:
                self.said.add(part)
                self._say(f"Reused from the last build: {part}")
        elif (match := re.match(r"^#(\d+) DONE (\d+)\.\d+s$", line)) and match.group(1) in self.steps \
                and int(match.group(2)) >= 20:
            self._say(f"Done: {self.steps[match.group(1)]} ({int(match.group(2)) // 60} min {int(match.group(2)) % 60} s)")
        elif "pushing layers" in line and "upload" not in self.said:
            self.said.add("upload")
            self.current = "Uploading the image to your project's registry"
            self._say(f"{self.current} (the compilers make it several GB; unchanged parts are skipped)…")
        elif "exporting cache" in line and "cache" not in self.said:
            self.said.add("cache")
            self.current = "Saving the build cache, so the next build reuses what didn't change"
            self._say(f"{self.current}…")
        elif line.startswith("Created [https://cloudbuild"):
            self._say("Cloud Build started the build")
        if self.clock() - self.last >= self.every:
            self._say(f"Still working: {self.current}")


# Each build leaves its image behind (70 GB in a week of updates, billed per GB): keep the build cache, the newest
# image (`latest`, which a spot VM pulls; `arm64`, an Arm VM's), the one Cloud Run runs (`deployed`), the compilers images (`c-<fingerprint>`,
# rebuilt only when the compiler list changes) and the 3 newest; the rest go after a day.
CLEANUP_POLICY = [
    {"name": "keep-tagged", "action": {"type": "Keep"},
     "condition": {"tagState": "TAGGED", "tagPrefixes": ["latest", "arm64", "buildcache", "deployed", "c-"]}},
    {"name": "keep-recent", "action": {"type": "Keep"}, "mostRecentVersions": {"keepCount": 3}},
    {"name": "delete-old", "action": {"type": "Delete"}, "condition": {"tagState": "ANY", "olderThan": "1d"}},
]


def _cleanup(log, project: str) -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as policy:
        json.dump(CLEANUP_POLICY, policy)
    try:
        _run(log, ["artifacts", "repositories", "set-cleanup-policies", REPOSITORY, f"--location={REGION}",
                   f"--project={project}", f"--policy={policy.name}", "--no-dry-run"], "set the image cleanup", quiet=True)
    finally:
        os.unlink(policy.name)


def _run(log, args: list[str], what: str, quiet: bool = False, check: bool = True, narrate=None) -> str:
    """One gcloud command; its output goes to the log line by line (or through `narrate`), and Stop ends it."""
    log.check_cancel()
    process = subprocess.Popen([gcloud(), *args, "--quiet"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env={**os.environ, "CLOUDSDK_CORE_DISABLE_PROMPTS": "1"})
    lines = []
    quiet_done = threading.Event()
    if narrate:  # a step can print nothing for minutes (an upload): the narrator still says it is working
        lock = threading.Lock()
        plain = narrate

        def narrate(line, plain=plain, lock=lock):
            with lock:
                plain(line)

        def beat():
            while not quiet_done.wait(15):
                narrate("")
        threading.Thread(target=beat, daemon=True).start()
    try:
        for line in process.stdout:
            lines.append(line.rstrip())
            if narrate:
                narrate(line)
            elif not quiet and line.strip():
                log(line.rstrip())
            if log.cancel_event.is_set():
                process.terminate()
        process.wait()
    finally:
        quiet_done.set()
        if process.poll() is None:
            process.kill()
    log.check_cancel()
    if process.returncode:
        if check:
            tail = "\n".join(lines[-5:])
            raise NetworkError(f"Could not {what}: {tail or 'gcloud failed'}")
        # stderr is merged into the output, so a failed lookup ("describe" of a VM that isn't there) would otherwise
        # answer with its error text, and the caller would take the missing VM for one that exists
        return ""
    return "\n".join(lines)


def _account(log) -> str:
    account = _run(log, ["auth", "list", "--filter=status:ACTIVE", "--format=value(account)"], "read your account", quiet=True).strip()
    if not account:
        log("Sign in to Google Cloud in the browser window that opens")
        _run(log, ["auth", "login", "--brief"], "sign in")
        account = _run(log, ["auth", "list", "--filter=status:ACTIVE", "--format=value(account)"], "read your account", quiet=True).strip()
    return account.splitlines()[0] if account else ""


def _project(net, log) -> str:
    project = _state(net).get("project")
    if project and _run(log, ["projects", "describe", project, "--format=value(projectId)"], "find the project",
                        quiet=True, check=False).strip() == project:
        log(f"Using the project from the last setup, {project}")
        return project
    billing = _run(log, ["billing", "accounts", "list", "--filter=open=true", "--format=value(name)"],
                   "list your billing accounts", quiet=True).split()
    if not billing:
        raise NetworkError("Your Google account has no open billing account. Add one at "
                           "https://console.cloud.google.com/billing (Cloud Run's free allowance still applies), then click Set up again.")
    project = f"decompdecomp-offload-{secrets.randbelow(9000) + 1000}"
    log(f"Creating the project {project}")
    _run(log, ["projects", "create", project, "--name=decompdecomp offload"], "create a project")
    _run(log, ["billing", "projects", "link", project, f"--billing-account={billing[0].split('/')[-1]}"], "link billing")
    return project


def _checkout_commit(root: Path) -> str | None:
    """The checkout's commit when it has no uncommitted change to a tracked file, else None (always build)."""
    try:
        head = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        dirty = subprocess.run(["git", "-C", str(root), "status", "--porcelain", "--untracked-files=no"],
                               capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return None
    return head.stdout.strip() if head.returncode == 0 and dirty.returncode == 0 and not dirty.stdout.strip() else None


def _main_commit() -> str:
    import httpx
    response = httpx.get(f"https://api.github.com/repos/{SOURCE_REPOSITORY}/commits/main",
                         headers={"Accept": "application/vnd.github.sha"}, timeout=60, follow_redirects=True)
    response.raise_for_status()
    return response.text.strip()


def _source(log) -> tuple[Path, Path | None, str | None]:
    """The folder to build from, a temporary folder to remove after, and the commit it is (None: not known)."""
    root = Path(__file__).resolve().parents[3]
    if (root / "packaging" / "offload" / "Dockerfile").is_file() and (root / "gateway").is_dir():
        return root, None, _checkout_commit(root)
    import httpx
    log("Downloading the worker's source from GitHub")
    commit = _main_commit()
    temp = Path(tempfile.mkdtemp(prefix="decomp-offload-src-"))
    archive = temp / "source.tar.gz"
    with httpx.stream("GET", f"https://github.com/{SOURCE_REPOSITORY}/archive/{commit}.tar.gz",
                      follow_redirects=True, timeout=300) as response:
        response.raise_for_status()
        with open(archive, "wb") as out:
            for chunk in response.iter_bytes():
                out.write(chunk)
    with tarfile.open(archive) as tar:
        tar.extractall(temp, filter="data")
    folder = next(p for p in temp.iterdir() if p.is_dir())
    return folder, temp, commit


FAMILIES = {"ido": "IDO", "sn": "SN Systems"}  # proprietary families install_free.py takes by name


def _proprietary() -> str:
    """IDO and SN Systems' compilers go in the (private) image only when the user already accepted and installed
    them here: one installed compiler of a family brings the whole family, so every game built with it can run."""
    from .. import toolchains
    from ..hosted_judge import _installed
    have = [t for t in toolchains.registry() if _installed(toolchains, t)]
    return ",".join(f for f in FAMILIES if any(t.startswith(f + "-") for t in have))


def target(net) -> str | None:
    """Which worker the last one-click setup made: "run", "spot" or None."""
    return _state(net).get("target")


def url(net) -> str | None:
    """The address the last one-click setup gave its worker, to tell it from one the user entered themselves."""
    return _state(net).get("url")


def _write_state(net, **values) -> None:
    path = _state_path(net)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({**_state(net), **values}), encoding="utf-8")


def vm_name(slug: str) -> str:
    """Each project's own spot VM, so several projects run at once without sharing one machine's cores."""
    clean = re.sub(r"[^a-z0-9-]+", "-", slug.lower()).strip("-")[:40].rstrip("-") or "project"
    return f"{VM}-{clean}"


def _spot(net, log, project: str, image: str, source: Path, token: str) -> str:
    """Keep what each project's spot VM is made with (the start script and image); the VMs themselves are made when a
    run starts and deleted when it ends (`prepare`, `finish`), so none bills for a disk between runs. The one shared
    VM older setups made is deleted once it is off."""
    script = (source / "packaging" / "offload" / "spot-vm-startup.sh").read_text(encoding="utf-8")
    _write_state(net, spot_script=script, spot_image=f"{image}:latest")
    where = [f"--zone={ZONE}", f"--project={project}"]
    if _run(log, ["compute", "instances", "describe", VM, *where, "--format=value(status)"], "find the old VM",
            quiet=True, check=False).strip() in ("TERMINATED", "STOPPED", "SUSPENDED"):
        log(f"Deleting the shared spot VM {VM}: each project now gets its own while it runs")
        _run(log, ["compute", "instances", "delete", VM, *where], "delete the old VM", quiet=True, check=False)
    log(f"Spot VMs ({MACHINE}) are made for each project's run and deleted when it ends")
    return SPOT_URL


def _vm_recipe(net, log, project: str) -> tuple[str, str]:
    """The start script and image a project's VM is made with: from setup, or (a setup from before per-project VMs)
    read from the shared VM it made."""
    state = _state(net)
    shipped = Path(__file__).resolve().parents[3] / "packaging" / "offload" / "spot-vm-startup.sh"
    script = shipped.read_text(encoding="utf-8") if shipped.is_file() else None  # this copy's, so a fix needs no Update
    if state.get("spot_image") and (script or state.get("spot_script")):
        return script or state["spot_script"], state["spot_image"]
    found = _run(log, ["compute", "instances", "describe", VM, f"--zone={ZONE}", f"--project={project}", "--format=json"],
                 "read the spot VM's settings", quiet=True, check=False)
    try:
        items = {i["key"]: i["value"] for i in json.loads(found)["metadata"]["items"]}
        return script or items["startup-script"], items["offload-image"]
    except (ValueError, KeyError, TypeError):
        raise NetworkError("Click Update the spot VM in the cloud card first: it records what each project's VM is made with.") from None


def _project_compilers(net, slug: str) -> set[str]:
    """The toolchains a project's functions are judged with: its compiler, its ranges' and single functions'."""
    from ..project import settings
    cfg = settings(net._project(slug)["config"])
    profiles = [cfg.get("compiler"), *(cfg.get("compiler_ranges") or []), *(cfg.get("function_compilers") or {}).values()]
    return {p["toolchain"] for p in profiles if isinstance(p, dict) and isinstance(p.get("toolchain"), str)}


def _arm_image(net, log, slug: str, image: str, project: str) -> str | None:
    """The arm64 image for this project's VM, when every compiler it uses has a Linux Arm build and that image has
    been built (cloudbuild.yaml with _PLATFORM=linux/arm64); otherwise None, and the VM is x86-64 as before."""
    from .. import toolchains
    try:
        used = _project_compilers(net, slug)
        x86_only = sorted(t for t in used if not (toolchains.known(t) and toolchains.get(t).parts_for("linux-aarch64")))
    except Exception as error:  # the x86 VM always works: say why Arm was passed over rather than fail the run
        log(f"Using an x86 VM: couldn't read this project's compilers for the Arm check ({error})")
        return None
    if not used or x86_only:
        if x86_only:
            log(f"Using an x86 VM: {', '.join(x86_only)} has no Linux Arm build")
        return None
    if ":" not in image.rsplit("/", 1)[-1]:
        return None
    candidate = image.rsplit(":", 1)[0] + ":" + ARM_TAG
    found = _run(log, ["artifacts", "docker", "images", "describe", candidate, f"--project={project}",
                       "--format=value(image_summary.digest)"], "find the Arm image", quiet=True, check=False).strip()
    if not found:
        log(f"Using an x86 VM: no Arm image {candidate} has been built yet")
    return candidate if found else None


_tunnel: dict = {}
_tunnel_lock = threading.Lock()


def _free_port() -> int:
    import socket
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def _open_tunnel(name: str, where: list[str], port: int):
    return subprocess.Popen(
        [gcloud(), "compute", "ssh", name, *where, "--quiet", "--", "-N", "-o", "ExitOnForwardFailure=yes",
         "-o", "ServerAliveInterval=30", "-L", f"{port}:127.0.0.1:8080"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def prepare(net, log, slug: str = "") -> str | None:
    """Before a run on a spot VM: make the project's own VM (or start it), open an SSH tunnel to it on a free local
    port, and wait until the worker answers. The worker's address, or None for Cloud Run."""
    state = _state(net)
    if state.get("target") != "spot":
        return None
    from . import cloud_offload
    project, where = state["project"], [f"--zone={ZONE}", f"--project={state['project']}"]
    name = vm_name(slug)
    token = cloud_offload.settings(net)["token"]
    status = _run(log, ["compute", "instances", "describe", name, *where, "--format=value(status)"], "find the spot VM",
                  quiet=True, check=False).strip()
    if not status:
        script, image = _vm_recipe(net, log, project)
        arm = _arm_image(net, log, slug, image, project)
        machine, family = (ARM_MACHINE, "cos-arm64-stable") if arm else (MACHINE, "cos-stable")
        image = arm or image
        log(f"Creating this project's spot VM {name} ({machine}, {ZONE})"
            + (": its compilers all run natively on Arm" if arm else ""))
        folder = Path(tempfile.mkdtemp(prefix="decomp-vm-"))
        try:
            (folder / "startup.sh").write_text(script, encoding="utf-8")
            (folder / "token").write_text(token, encoding="utf-8")  # a file, so the token never shows in a process list
            _run(log, ["compute", "instances", "create", name, *where, f"--machine-type={machine}",
                       "--provisioning-model=SPOT", "--instance-termination-action=STOP", f"--image-family={family}",
                       "--image-project=cos-cloud", "--scopes=cloud-platform", "--boot-disk-size=50GB",
                       "--boot-disk-type=pd-balanced",  # the standard disk kept the cores waiting
                       f"--metadata=offload-image={image},offload-idle-minutes={SPOT_IDLE_MINUTES}",
                       f"--metadata-from-file=startup-script={folder / 'startup.sh'},offload-token={folder / 'token'}"],
                 "create the spot VM", quiet=True)
        finally:
            shutil.rmtree(folder, ignore_errors=True)
    elif status != "RUNNING":
        log(f"Starting this project's spot VM {name}")
        _run(log, ["compute", "instances", "start", name, *where], "start the spot VM", quiet=True)
    with _tunnel_lock:
        process, port = _tunnel.get(slug, (None, None))
        if process is None or process.poll() is not None:
            port = port or _free_port()
            log(f"Opening the SSH tunnel to {name}")
            _tunnel[slug] = (_open_tunnel(name, where, port), port)
    url = f"http://127.0.0.1:{port}"
    started = time.monotonic()
    deadline = started + 15 * 60  # a first boot pulls the image
    while True:
        log.check_cancel()
        try:
            cloud_offload.Client(url, token).health()
            log("The spot VM's worker answers")
            return url
        except Exception as error:
            # A VM that powered itself off again never got its worker running (its start script failed): say so
            # now instead of waiting out the deadline.
            if time.monotonic() - started > 90 and _run(
                    log, ["compute", "instances", "describe", name, *where, "--format=value(status)"], "check the spot VM",
                    quiet=True, check=False).strip() not in ("RUNNING", "STAGING", "PROVISIONING", ""):
                raise NetworkError("The spot VM stopped before its worker answered. Its start-up log is in Cloud Logging "
                                   f"(Compute Engine VM instance {name}); click Update the spot VM to set it up again.")
            if time.monotonic() > deadline:
                raise NetworkError(f"The spot VM's worker did not answer within 15 minutes: {error}") from error
            with _tunnel_lock:
                if _tunnel[slug][0].poll() is not None:  # the tunnel fails until sshd is up: open it again
                    _tunnel[slug] = (_open_tunnel(name, where, port), port)
            time.sleep(10)


def finish(net, slug: str) -> None:
    """After a run on a spot VM: close its tunnel and delete the project's VM, disk and all, so nothing bills until
    the next run makes it again. Not when the app's own shutdown ended the run: it goes on after the restart."""
    state = _state(net)
    if state.get("target") != "spot" or getattr(net, "shutting_down", False):
        return
    with _tunnel_lock:
        process, _ = _tunnel.pop(slug, (None, None))
    if process is not None and process.poll() is None:
        process.terminate()
    subprocess.Popen([gcloud(), "compute", "instances", "delete", vm_name(slug), f"--zone={ZONE}",
                      f"--project={state['project']}", "--quiet"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def run(net, log, target: str = "run") -> dict:
    from . import cloud_offload
    if target not in ("run", "spot"):
        raise NetworkError("Choose Cloud Run or a spot VM.")
    log.progress({"phase": "Signing in", "done": 0, "total": 6})
    account = _account(log)
    log(f"Signed in to Google Cloud{' as ' + account if account else ''}")
    log.progress({"phase": "Project", "done": 1, "total": 6})
    project = _project(net, log)
    _write_state(net, project=project)
    log.progress({"phase": "Turning on the services", "done": 2, "total": 6})
    log("Turning on Cloud Run, Cloud Build, Compute Engine and Artifact Registry in the project (a minute the first time)")
    _run(log, ["services", "enable", *SERVICES, f"--project={project}"], "turn on Cloud Run and Cloud Build")
    if not _run(log, ["artifacts", "repositories", "describe", REPOSITORY, f"--location={REGION}", f"--project={project}",
                      "--format=value(name)"], "find the image repository", quiet=True, check=False).strip():
        _run(log, ["artifacts", "repositories", "create", REPOSITORY, "--repository-format=docker",
                   f"--location={REGION}", f"--project={project}"], "make the image repository")
    _cleanup(log, project)
    image = f"{REGION}-docker.pkg.dev/{project}/{REPOSITORY}/{SERVICE}"
    log.progress({"phase": "Building the worker (about 20 minutes the first time, less after)", "done": 3, "total": 6})
    source, temp, commit = _source(log)
    try:
        ido = _proprietary()
        built = {"commit": commit, "ido": ido, "image": image}
        if commit and _state(net).get("built") == built:
            log(f"The image already holds this code ({commit[:12]}): no build needed")
        else:
            if ido:
                names = " and ".join(FAMILIES[f] for f in ido.split(","))
                log(f"Including the {names} compilers you accepted here; the image stays private to your project")
            log("Building the worker in Cloud Build: about 20 minutes the first time, a few after; each step is listed below")
            _run(log, ["builds", "submit", str(source), f"--project={project}",
                       "--config", str(source / "packaging" / "offload" / "cloudbuild.yaml"),
                       f"--substitutions=^~^_IMAGE={image}~_ACCEPT_PROPRIETARY={ido}"], "build the worker", narrate=BuildNarrator(log))
            _write_state(net, built=built)
            log("Built the worker's image")
        log.progress({"phase": "Deploying", "done": 4, "total": 6})
        token = secrets.token_urlsafe(32)
        if target == "spot":
            url = _spot(net, log, project, image, source, token)
            cloud_offload.save_settings(net, url, token, SPOT_PARALLEL)
            _write_state(net, target="spot", url=url)
            log.progress({"phase": "Ready", "done": 6, "total": 6})
            return {"url": url, "project": project,
                    "reason": f"Spot VMs ready in project {project}: each project's run makes its own"}
    finally:
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
    log("Deploying the worker to Cloud Run (a minute or two)")
    _run(log, ["run", "deploy", SERVICE, f"--image={image}", f"--region={REGION}", f"--project={project}",
               "--cpu=4", "--memory=8Gi", "--timeout=3600", "--concurrency=1", "--max-instances=8", "--min-instances=0",
               f"--set-env-vars=DECOMP_OFFLOAD_TOKEN={token}", "--allow-unauthenticated"], "deploy the worker", quiet=True)
    url = _run(log, ["run", "services", "describe", SERVICE, f"--region={REGION}", f"--project={project}",
                     "--format=value(status.url)"], "read the worker's address", quiet=True).strip()
    # Tag what Cloud Run now runs, so the cleanup never deletes the image its new instances start from.
    revision = _run(log, ["run", "services", "describe", SERVICE, f"--region={REGION}", f"--project={project}",
                          "--format=value(status.latestReadyRevisionName)"], "read the worker's revision", quiet=True).strip()
    digest = _run(log, ["run", "revisions", "describe", revision, f"--region={REGION}", f"--project={project}",
                        "--format=value(status.imageDigest)"], "read the worker's image", quiet=True, check=False).strip()
    if "@sha256:" in digest:
        _run(log, ["artifacts", "docker", "tags", "add", digest, f"{image}:deployed"], "tag the deployed image",
             quiet=True, check=False)
    cloud_offload.save_settings(net, url, token, 8)
    _write_state(net, target="run", url=url.rstrip("/"))
    log.progress({"phase": "Checking the worker", "done": 5, "total": 6})
    health = cloud_offload.Client(url, token).health()
    log.progress({"phase": "Ready", "done": 6, "total": 6})
    log(f"Ready: {url} ({len(health.get('toolchains') or [])} compilers). It costs nothing while no search runs.")
    return {"url": url, "project": project, "reason": f"Worker ready in project {project}"}
