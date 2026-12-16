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
"""
from __future__ import annotations

import json
import os
import secrets
import shutil
import subprocess
import tarfile
import tempfile
from pathlib import Path

from ..network import NetworkError

REGION = "us-central1"
REPOSITORY = "decomp"
SERVICE = "offload-worker"
SOURCE_ARCHIVE = "https://github.com/RetroReversing/decompdecomp/archive/refs/heads/main.tar.gz"
SERVICES = ("run.googleapis.com", "artifactregistry.googleapis.com", "cloudbuild.googleapis.com")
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
    if check and process.returncode:
        tail = "\n".join(lines[-5:])
        raise NetworkError(f"Could not {what}: {tail or 'gcloud failed'}")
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


def run(net, log) -> dict:
    from . import cloud_offload
    log.progress({"phase": "Signing in", "done": 0, "total": 6})
    account = _account(log)
    log(f"Signed in to Google Cloud{' as ' + account if account else ''}")
    log.progress({"phase": "Project", "done": 1, "total": 6})
    project = _project(net, log)
    _state_path(net).parent.mkdir(parents=True, exist_ok=True)
    _state_path(net).write_text(json.dumps({"project": project}), encoding="utf-8")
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
    finally:
        if temp:
            shutil.rmtree(temp, ignore_errors=True)
    log("Built the worker's image")
    log.progress({"phase": "Deploying", "done": 4, "total": 6})
    token = secrets.token_urlsafe(32)
    _run(log, ["run", "deploy", SERVICE, f"--image={image}", f"--region={REGION}", f"--project={project}",
               "--cpu=4", "--memory=8Gi", "--timeout=3600", "--concurrency=1", "--max-instances=8", "--min-instances=0",
               f"--set-env-vars=DECOMP_OFFLOAD_TOKEN={token}", "--allow-unauthenticated"], "deploy the worker", quiet=True)
    url = _run(log, ["run", "services", "describe", SERVICE, f"--region={REGION}", f"--project={project}",
                     "--format=value(status.url)"], "read the worker's address", quiet=True).strip()
    cloud_offload.save_settings(net, url, token, 8)
    log.progress({"phase": "Checking the worker", "done": 5, "total": 6})
    health = cloud_offload.Client(url, token).health()
    log.progress({"phase": "Ready", "done": 6, "total": 6})
    log(f"Ready: {url} ({len(health.get('toolchains') or [])} compilers). It costs nothing while no search runs.")
    return {"url": url, "project": project, "reason": f"Worker ready in project {project}"}
