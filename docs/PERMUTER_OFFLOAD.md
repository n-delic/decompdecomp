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

It is x86-64 only, since the Linux compiler builds are. It has every free compiler. Proprietary ones (IDO and
others) go in only when you name them, as you would accept them in Setup, for an image you keep private for your
own games: `--build-arg ACCEPT_PROPRIETARY=ido` (every IDO) or a comma-separated list of toolchain ids. Never push
such an image to a public registry. Without one, a function that needs it fails on the worker saying so.

## Providers

Any host that runs a container and gives it an HTTPS address works. Use one with **per-second billing that scales to
zero**, so you pay only while searches run.

**Google Cloud Run.** Request-based billing, a free monthly allowance, and up to one hour per request:

```sh
IMAGE=us-central1-docker.pkg.dev/<project>/<repository>/decomp-offload
docker build --platform linux/amd64 -f packaging/offload/Dockerfile -t $IMAGE . && docker push $IMAGE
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

**Fly.io, AWS (ECS/Fargate or App Runner), Azure Container Apps, a VPS.** Run the same image with the token set and
an HTTPS address in front. On a VPS, `docker run` behind Caddy or an SSH tunnel (`http://127.0.0.1:...` is accepted
for a worker on your own computer).

## Search options and the run's time limit

A cloud search searches the way your Deep permuter does: the card sends its options (Try every known repair,
compiler profiles per candidate, threads per function, Maximum throughput, CPU constant ranking, concurrent
compiles) with every function. The card's minutes per function still bound each search, every-repair ones too.

"Stop the whole run after" bounds the run: no search starts after it, and each is given only the time left, so on
a scale-to-zero host (Cloud Run, Cloudflare) the instances are idle and shut down by then, and the bill stops.

## Limits

- ROM projects only (N64, PS1, PS2, PSP): verification packs are made for ROM mode. Project-mode consoles are a
  ROADMAP item.
- A function searched in the cloud is not also in your local Deep permuter's queue at the same time unless you start
  both; the local judge settles any overlap.
