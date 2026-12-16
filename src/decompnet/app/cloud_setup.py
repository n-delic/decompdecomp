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
SPOT_PARALLEL = 4  # searches at once on its 16 cores
SPOT_IDLE_MINUTES = 15
TUNNEL_PORT = 18080
SOURCE_ARCHIVE = "https://github.com/RetroReversing/decompdecomp/archive/refs/heads/main.tar.gz"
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


def _run(log, args: list[str], what: str, quiet: bool = False, check: bool = True) -> str:
    """One gcloud command; its output goes to the log line by line, and Stop ends it."""
    log.check_cancel()
    process = subprocess.Popen([gcloud(), *args, "--quiet"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                               text=True, env={**os.environ, "CLOUDSDK_CORE_DISABLE_PROMPTS": "1"})
    lines = []
    try:
        for line in process.stdout:
            lines.append(line.rstrip())
            if not quiet and line.strip():
                log(line.rstrip())
            if log.cancel_event.is_set():
                process.terminate()
        process.wait()
    finally:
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


def _source(log) -> tuple[Path, Path | None]:
    """The folder to build from, and a temporary folder to remove after."""
    root = Path(__file__).resolve().parents[3]
    if (root / "packaging" / "offload" / "Dockerfile").is_file() and (root / "gateway").is_dir():
        return root, None
    import httpx
    log("Downloading the worker's source from GitHub")
    temp = Path(tempfile.mkdtemp(prefix="decomp-offload-src-"))
    archive = temp / "source.tar.gz"
    with httpx.stream("GET", SOURCE_ARCHIVE, follow_redirects=True, timeout=300) as response:
        response.raise_for_status()
        with open(archive, "wb") as out:
            for chunk in response.iter_bytes():
                out.write(chunk)
    with tarfile.open(archive) as tar:
        tar.extractall(temp, filter="data")
    folder = next(p for p in temp.iterdir() if p.is_dir())
    return folder, temp


def _proprietary() -> str:
    """IDO goes in the (private) image only when the user already accepted and installed it here."""
    from .. import toolchains
    from ..hosted_judge import _installed
    return "ido" if any(t.startswith("ido") and _installed(toolchains, t) for t in toolchains.registry()) else ""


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


def _spot(net, log, project: str, image: str, source: Path, token: str) -> str:
    """Make the spot VM, or give the one there the new image and token; it powers itself off when idle."""
    metadata = f"offload-image={image}:latest,offload-token={token},offload-idle-minutes={SPOT_IDLE_MINUTES}"
    script = str(source / "packaging" / "offload" / "spot-vm-startup.sh")
    where = [f"--zone={ZONE}", f"--project={project}"]
    if _run(log, ["compute", "instances", "describe", VM, *where, "--format=value(name)"], "find the VM",
            quiet=True, check=False).strip():
        _run(log, ["compute", "instances", "add-metadata", VM, *where, f"--metadata={metadata}",
                   f"--metadata-from-file=startup-script={script}"], "update the VM", quiet=True)
        # its next boot runs the new image with the new token
        _run(log, ["compute", "instances", "stop", VM, *where], "stop the VM", quiet=True, check=False)
    else:
        _run(log, ["compute", "instances", "create", VM, *where, f"--machine-type={MACHINE}",
                   "--provisioning-model=SPOT", "--instance-termination-action=STOP", "--image-family=cos-stable",
                   "--image-project=cos-cloud", "--scopes=cloud-platform", "--boot-disk-size=50GB",
                   f"--metadata={metadata}", f"--metadata-from-file=startup-script={script}"], "create the spot VM", quiet=True)
    log(f"Spot VM {VM} ({MACHINE}) ready; it powers off after {SPOT_IDLE_MINUTES} idle minutes")
    return f"http://127.0.0.1:{TUNNEL_PORT}"


_tunnel: dict = {}
_tunnel_lock = threading.Lock()


def prepare(net, log) -> None:
    """Before a run on the spot VM: start it (it powered off after the last run), open the SSH tunnel, and wait until
    the worker answers. Nothing for Cloud Run."""
    state = _state(net)
    if state.get("target") != "spot":
        return
    from . import cloud_offload
    project, where = state["project"], [f"--zone={ZONE}", f"--project={state['project']}"]
    status = _run(log, ["compute", "instances", "describe", VM, *where, "--format=value(status)"], "find the spot VM", quiet=True).strip()
    if status != "RUNNING":
        log("Starting the spot VM (it powered off after the last run)")
        _run(log, ["compute", "instances", "start", VM, *where], "start the spot VM", quiet=True)
    with _tunnel_lock:
        process = _tunnel.get(project)
        if process is None or process.poll() is not None:
            log("Opening the SSH tunnel to the spot VM")
            _tunnel[project] = subprocess.Popen(
                [gcloud(), "compute", "ssh", VM, *where, "--quiet", "--", "-N", "-o", "ExitOnForwardFailure=yes",
                 "-o", "ServerAliveInterval=30", "-L", f"{TUNNEL_PORT}:127.0.0.1:8080"],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    current = cloud_offload.settings(net)
    deadline = time.monotonic() + 15 * 60  # a first boot pulls the image
    while True:
        log.check_cancel()
        try:
            cloud_offload.Client(current["url"], current["token"]).health()
            log("The spot VM's worker answers")
            return
        except Exception as error:
            if time.monotonic() > deadline:
                raise NetworkError(f"The spot VM's worker did not answer within 15 minutes: {error}") from error
            if _tunnel[project].poll() is not None:  # the tunnel fails until sshd is up: open it again
                with _tunnel_lock:
                    _tunnel[project] = subprocess.Popen(
                        [gcloud(), "compute", "ssh", VM, *where, "--quiet", "--", "-N", "-o", "ExitOnForwardFailure=yes",
                         "-o", "ServerAliveInterval=30", "-L", f"{TUNNEL_PORT}:127.0.0.1:8080"],
                        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            time.sleep(10)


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
    _run(log, ["services", "enable", *SERVICES, f"--project={project}"], "turn on Cloud Run and Cloud Build")
    if not _run(log, ["artifacts", "repositories", "describe", REPOSITORY, f"--location={REGION}", f"--project={project}",
                      "--format=value(name)"], "find the image repository", quiet=True, check=False).strip():
        _run(log, ["artifacts", "repositories", "create", REPOSITORY, "--repository-format=docker",
                   f"--location={REGION}", f"--project={project}"], "make the image repository")
    image = f"{REGION}-docker.pkg.dev/{project}/{REPOSITORY}/{SERVICE}"
    log.progress({"phase": "Building the worker (about 20 minutes the first time, less after)", "done": 3, "total": 6})
    source, temp = _source(log)
    try:
        ido = _proprietary()
        if ido:
            log("Including the IDO compilers you accepted here; the image stays private to your project")
        _run(log, ["builds", "submit", str(source), f"--project={project}",
                   "--config", str(source / "packaging" / "offload" / "cloudbuild.yaml"),
                   f"--substitutions=_IMAGE={image},_ACCEPT_PROPRIETARY={ido}"], "build the worker", quiet=True)
        log("Built the worker's image")
        log.progress({"phase": "Deploying", "done": 4, "total": 6})
        token = secrets.token_urlsafe(32)
        if target == "spot":
            url = _spot(net, log, project, image, source, token)
            cloud_offload.save_settings(net, url, token, SPOT_PARALLEL)
            _write_state(net, target="spot", url=url.rstrip("/"))
            log.progress({"phase": "Starting the spot VM", "done": 5, "total": 6})
            prepare(net, log)
            log.progress({"phase": "Ready", "done": 6, "total": 6})
            return {"url": url, "project": project, "reason": f"Spot VM ready in project {project}"}
    finally:
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
    _run(log, ["run", "deploy", SERVICE, f"--image={image}", f"--region={REGION}", f"--project={project}",
               "--cpu=4", "--memory=8Gi", "--timeout=3600", "--concurrency=1", "--max-instances=8", "--min-instances=0",
               f"--set-env-vars=DECOMP_OFFLOAD_TOKEN={token}", "--allow-unauthenticated"], "deploy the worker", quiet=True)
    url = _run(log, ["run", "services", "describe", SERVICE, f"--region={REGION}", f"--project={project}",
                     "--format=value(status.url)"], "read the worker's address", quiet=True).strip()
    cloud_offload.save_settings(net, url, token, 8)
    _write_state(net, target="run", url=url.rstrip("/"))
    log.progress({"phase": "Checking the worker", "done": 5, "total": 6})
    health = cloud_offload.Client(url, token).health()
    log.progress({"phase": "Ready", "done": 6, "total": 6})
    log(f"Ready: {url} ({len(health.get('toolchains') or [])} compilers). It costs nothing while no search runs.")
    return {"url": url, "project": project, "reason": f"Worker ready in project {project}"}
