#!/bin/bash
# The start script of a spot VM that runs the offload worker, then powers itself off once the worker has been idle
# (DECOMP_OFFLOAD_IDLE_MINUTES), so a stopped machine bills only for its disk. For a Container-Optimized OS VM on
# Google Compute Engine; the image, token and idle time come from the instance's metadata (docs/PERMUTER_OFFLOAD.md).
set -u
meta() { curl -sf -H "Metadata-Flavor: Google" "http://metadata.google.internal/computeMetadata/v1/instance/attributes/$1"; }
IMAGE=$(meta offload-image)
TOKEN=$(meta offload-token)
IDLE=$(meta offload-idle-minutes || echo 15)
docker-credential-gcr configure-docker --registries="${IMAGE%%/*}" >/dev/null 2>&1 || true
docker pull "$IMAGE"
# The worker exits after IDLE minutes with nothing to do; it only listens on this machine, reached by an SSH tunnel.
docker run --rm --name offload -p 127.0.0.1:8080:8080 \
  -e DECOMP_OFFLOAD_TOKEN="$TOKEN" -e DECOMP_OFFLOAD_IDLE_MINUTES="${IDLE:-15}" "$IMAGE"
poweroff
