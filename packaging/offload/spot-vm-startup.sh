#!/bin/bash
# The start script of a spot VM that runs the offload worker, then powers itself off once the worker has been idle
# (DECOMP_OFFLOAD_IDLE_MINUTES), so a stopped machine bills only for its disk. For a Container-Optimized OS VM on
# Google Compute Engine; the image, token and idle time come from the instance's metadata (docs/PERMUTER_OFFLOAD.md).
set -u
meta() { curl -sf -H "Metadata-Flavor: Google" "http://metadata.google.internal/computeMetadata/v1/instance/attributes/$1"; }
IMAGE=$(meta offload-image)
TOKEN=$(meta offload-token)
IDLE=$(meta offload-idle-minutes || echo 15)
# Log Docker in to the registry with the VM's own service account. Container-Optimized OS keeps /root read-only, so
# `docker-credential-gcr configure-docker` saved nothing there and every pull was refused ("Unauthenticated").
export DOCKER_CONFIG=/var/lib/offload-docker
mkdir -p "$DOCKER_CONFIG"
ACCESS=$(curl -sf -H "Metadata-Flavor: Google" \
  "http://metadata.google.internal/computeMetadata/v1/instance/service-accounts/default/token" \
  | sed -E 's/.*"access_token" *: *"([^"]+)".*/\1/')
echo "$ACCESS" | docker login -u oauth2accesstoken --password-stdin "https://${IMAGE%%/*}"
for attempt in 1 2 3; do docker pull "$IMAGE" && break; sleep 10; done
# The worker exits after IDLE minutes with nothing to do; it only listens on this machine, reached by an SSH tunnel.
# Its scratch folders are in memory: on the boot disk the compiles' small files kept the cores waiting a third of the
# time and idle half of it (a run measured 14% busy). They hold a few hundred MB; the machine has 32 GB.
# --init reaps the compilers' finished processes, which otherwise stayed as zombies.
docker run --rm --init --name offload -p 127.0.0.1:8080:8080 \
  --tmpfs /tmp:rw,exec,size=8g --tmpfs /data:rw,exec,size=8g \
  -e DECOMP_OFFLOAD_TOKEN="$TOKEN" -e DECOMP_OFFLOAD_IDLE_MINUTES="${IDLE:-15}" "$IMAGE"
poweroff
