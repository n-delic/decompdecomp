# Deep permuter in the cloud

The Deep permuter can use a lot of CPU. **Deep permuter in the cloud** (Local Matching tab) sends part of its work to
an *offload worker* on rented CPU, so your computer stays free:

1. Run the worker once on any container host (below), with a secret token.
2. In the app, open **Deep permuter in the cloud → Worker address and token**, enter its address and token, and
   choose **Save and test**.
3. Choose the share of eligible functions, the minutes and candidates per function, and **Send to cloud**.

The app sends the functions closest to matching first. Each comes back with the best C the worker found, and the
app judges that C again with its own judge before it counts, so a worker can never put a match in your project by
saying so.

## What leaves your computer

The worker needs the project's *verification pack* (`hosted_pack.py`): the game's code and data segments, its
symbols and memory layout, the context headers and the judge's settings. It holds no assets, none of your paths and
no history. It is still your game's code, so run the worker only on an account you control, and keep its token
secret: anyone with both the address and the token can spend your money on it.

## The worker

`decomp offload-worker` is a small HTTP server (`src/decompnet/offload_worker.py`). Its image is
`packaging/offload/Dockerfile`, which bakes in the free compilers and tools:

```sh
docker build -f packaging/offload/Dockerfile -t decomp-offload .
docker run -p 8080:8080 -e DECOMP_OFFLOAD_TOKEN=$(openssl rand -hex 24) decomp-offload
```

It listens on `$PORT` (8080 by default) and needs `DECOMP_OFFLOAD_TOKEN`, at least 16 characters. Each request runs
one function's deep search, at most 60 minutes. Instances are interchangeable: one without the project's pack
answers 409 and the app sends the pack again inside that same search request (`/v1/search-with-pack`): a host
that sends each request to any instance (Cloud Run) could otherwise take the upload on one and the search on
another. A host that is full (429 "Rate exceeded", 503) is waited out, not counted as a failure.

It is x86-64 only, since the Linux compiler builds are. It builds the Rust gateway (the deep search's Rust engine
and its candidate cache) and the pinned decomp-repair library in stages of their own, reused until their source or
pin changes, and installs the compilers before the app's code goes in, so a code-only rebuild takes minutes, with no
rustc. `packaging/offload/cloudbuild.yaml` keeps that layer cache in your registry between Cloud Build runs. It has every free compiler. Proprietary ones (IDO and
others) go in only when you name them, as you would accept them in Setup, for an image you keep private for your
own games: `--build-arg ACCEPT_PROPRIETARY=ido,sn` (every IDO, every SN Systems N64 compiler) or a comma-separated list of toolchain ids. Never push
such an image to a public registry. Without one, a function that needs it fails on the worker saying so.

## Providers

**One click (Google Cloud).** The card's **Set up on Google Cloud** does the Cloud Run steps below for you with your
own Google Cloud CLI: it signs you in, makes a project on your first open billing account, builds the image (with
IDO and SN Systems' compilers only if you accepted them in this app), deploys it and saves its address and token. Click it again to update the
worker. `app/cloud_setup.py`.

Any host that runs a container and gives it an HTTPS address works. Use one with **per-second billing that scales to
zero**, so you pay only while searches run.

**Google Cloud Run.** Request-based billing, a free monthly allowance, and up to one hour per request:

```sh
IMAGE=us-central1-docker.pkg.dev/<project>/<repository>/decomp-offload
# builds on Google's x86 machines, reusing the last build's unchanged layers (or: docker build ... && docker push)
gcloud builds submit --config packaging/offload/cloudbuild.yaml --substitutions=_IMAGE=$IMAGE .
gcloud run deploy decomp-offload --image $IMAGE --region us-central1 \
  --cpu 4 --memory 8Gi --timeout 3600 --concurrency 1 --max-instances 8 \
  --set-env-vars DECOMP_OFFLOAD_TOKEN=<token> --allow-unauthenticated
```

`--concurrency 1` gives each search a whole instance; `--allow-unauthenticated` only lets requests
reach the worker, which still checks its token. Set **Searches at a time** in the app to `--max-instances`.

**Cloudflare Containers.** `packaging/offload/cloudflare/` is a Worker in front of the container:

```sh
cd packaging/offload/cloudflare && npm install
npx wrangler secret put DECOMP_OFFLOAD_TOKEN
npx wrangler deploy
```

Instances sleep ten minutes after their last search. Cloudflare limits a request body to 100 MB on most plans, so a
project whose pack is larger (some PS2 games) needs another host for now.

With one-click setup each project gets its own spot VM (`decomp-offload-<project>`), made when its run starts and
deleted, disk and all, when it ends; a restart of the app keeps it for the resumed run. Several projects therefore
run at once on separate machines, each reached through its own SSH tunnel on a free local port. The project's
C2D quota (100 cores by default in us-central1) allows six at once.

**A spot VM (cheapest for long runs).** Spot machines cost a fraction of a serverless host per core-hour, but don't
stop by themselves. `packaging/offload/spot-vm-startup.sh` runs the worker with its scratch folders in memory (on the
boot disk the compiles kept the cores waiting) and `DECOMP_OFFLOAD_IDLE_MINUTES` set; a spot run sends at least 8
searches at once:
the worker exits once it has had no request and no search for that long, and the script then powers the machine
off, so after a run ends (or you press Stop) it bills only for its disk. On Google Compute Engine:

```sh
gcloud compute instances create decomp-offload --zone us-central1-a --machine-type c2d-highcpu-16 \
  --provisioning-model SPOT --instance-termination-action STOP --image-family cos-stable \
  --image-project cos-cloud --scopes cloud-platform \
  --metadata-from-file startup-script=packaging/offload/spot-vm-startup.sh \
  --metadata offload-image=$IMAGE,offload-token=<token>,offload-idle-minutes=15
gcloud compute ssh decomp-offload --zone us-central1-a -- -N -L 8080:127.0.0.1:8080   # leave running
```

Set the worker's address in the app to `http://127.0.0.1:8080` and **Searches at a time** to about the core count
divided by the threads per function. The worker listens only on the machine itself, so the SSH tunnel is the way
in. Start the machine again before the next run: `gcloud compute instances start decomp-offload`. Google can
take a spot machine back at any time; the searches running then fail and the rest of the run stops.
Elsewhere, give the image `DECOMP_OFFLOAD_IDLE_MINUTES` and power the machine off when the container exits.

**Fly.io, AWS (ECS/Fargate or App Runner), Azure Container Apps, a VPS.** Run the same image with the token set and
an HTTPS address in front. On a VPS, `docker run` behind Caddy or an SSH tunnel (`http://127.0.0.1:...` is accepted
for a worker on your own computer).

### How the image is built

The compilers (about 4.7 GB of the 5.3 GB image) are an image of their own, `<image>-compilers:c-<fingerprint>`, named
after `install_free.py --manifest`: the chosen packs' entries in toolchains.toml, the accepted proprietary packs and
`INSTALLER_VERSION`. cloudbuild.yaml builds it only when no image of that name exists (about 12 minutes), and the
worker copies `/opt/toolchains` from it, so an update that leaves the compiler list alone installs and uploads no
compiler: about 3 minutes. Bump `INSTALLER_VERSION` when a change to how packs are installed should rebuild it.

## Search options and the run's time limit

A cloud search searches the way your Deep permuter does: the card sends its options (Try every known repair,
compiler profiles per candidate, threads per function, Maximum throughput, CPU constant ranking, concurrent
compiles) with every function. The card's minutes per function bound each search, except with every repair on:
that search has no time limit of its own. A serverless host ends a request within the hour, so it runs as chunks of
55 minutes. A chunk cut off by its time sends back the candidates it compiled (the deep search's cache rows,
compressed); the next chunk, on whatever instance, starts from the best C so far with those answered from the cache,
so it goes on where the last stopped instead of compiling them again. It ends when the repairs run out, it matches,
the run's time limit comes or you stop it.

A run survives a restart of the app: it is recorded in `.decomp/offload-runs.json` until it ends or you press Stop,
and when the app is back it goes on by itself, keeping its time limit and skipping the functions it already searched.
Only the searches the restart cut off are sent again.

"Stop the whole run after" bounds the run: no search starts after it, and each is given only the time left, so on
a scale-to-zero host (Cloud Run, Cloudflare) the instances are idle and shut down by then, and the bill stops.

## Limits

- ROM projects only (N64, PS1, PS2, PSP): verification packs are made for ROM mode. Project-mode consoles are a
  ROADMAP item.
- A function searched in the cloud is not also in your local Deep permuter's queue at the same time unless you start
  both; the local judge settles any overlap.
