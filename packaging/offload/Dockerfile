# syntax=docker/dockerfile:1.7
# The Deep Permuter's offload worker (src/decompnet/offload_worker.py), for any container host.
#   docker build -f packaging/offload/Dockerfile -t decomp-offload .
#   docker run -p 8080:8080 -e DECOMP_OFFLOAD_TOKEN=<secret> decomp-offload
# docs/PERMUTER_OFFLOAD.md has each provider's steps. x86-64 only: the Linux compilers are x86-64 builds.
#
# Ordered so a rebuild redoes only what changed: each Rust part has a stage keyed on its own source (the gateway's
# folder, the repair library's pin), and the compilers are installed keyed on the toolchain list, before the app's
# code is copied in. A code-only change then reruns only the last few layers: no rustc, no compiler downloads. With a
# registry cache (packaging/offload/cloudbuild.yaml) that holds across machines too.

# cargo-chef: each Rust part cooks its dependencies in a layer keyed on their list alone (the recipe), then compiles its
# own code. A new decomp-repair pin or a gateway change recompiles only that crate, not its hundreds of dependencies.
FROM --platform=linux/amd64 rust:1-slim-bookworm AS chef
RUN apt-get update && apt-get install -y --no-install-recommends build-essential git ca-certificates python3 \
    && rm -rf /var/lib/apt/lists/* && cargo install cargo-chef --locked

# The Rust gateway: the deep search's Rust engine and its candidate cache, which chunked searches carry on.
FROM chef AS gateway-source
COPY gateway/ /src/gateway/
# and the files outside its folder that it includes (grep gateway/src for "../../")
COPY native/ /src/native/
COPY src/decompnet/hosted_merge.sql src/decompnet/toolchains.toml /src/src/decompnet/
COPY tests/golden/ /src/tests/golden/
RUN cd /src/gateway && cargo chef prepare --recipe-path /recipe.json

FROM chef AS gateway
COPY --from=gateway-source /recipe.json /src/gateway/recipe.json
RUN cd /src/gateway && cargo chef cook --release --locked --recipe-path recipe.json --target-dir /target
COPY --from=gateway-source /src/ /src/
RUN cargo build --locked --release --manifest-path /src/gateway/Cargo.toml --target-dir /target \
    && cp /target/release/decomp-mcp-gateway /decomp-mcp-gateway

# The pinned decomp-repair library (its Rust engine): fetched by its pin, its dependencies cooked by their recipe.
FROM chef AS repair-source
COPY src/decompnet/repair_library.toml packaging/offload/build_repair_library.py /build/
RUN python3 /build/build_repair_library.py /build/repair_library.toml /out --fetch-only /repair \
    && cd /repair && cargo chef prepare --recipe-path /recipe.json \
    && python3 -c "import tomllib,pathlib;p=tomllib.loads(pathlib.Path('/build/repair_library.toml').read_text())['source'];pathlib.Path('/ref').write_text(p['ref'])"

FROM chef AS repair
COPY --from=repair-source /recipe.json /repair/recipe.json
RUN cd /repair && cargo chef cook --release --locked --recipe-path recipe.json --target-dir /target
COPY --from=repair-source /repair/ /repair/
COPY --from=repair-source /ref /ref
RUN cargo build --release --lib --locked --manifest-path /repair/Cargo.toml --target-dir /target \
    && mkdir -p "/out/$(cat /ref)" && cp /target/release/libdecomprepair_core.so "/out/$(cat /ref)/"

# The compiler layer's key: the chosen packs' own entries (install_free.py --manifest), not all of toolchains.toml.
FROM --platform=linux/amd64 python:3.12-slim AS compilers-manifest
ARG ACCEPT_PROPRIETARY=""
COPY src/ /build/src/
COPY packaging/offload/install_free.py /build/
RUN ACCEPT_PROPRIETARY="$ACCEPT_PROPRIETARY" PYTHONPATH=/build/src python /build/install_free.py --manifest /manifest.json /installer \
    && cp /build/install_free.py /installer/

# The Python dependencies, keyed on the lock file.
FROM --platform=linux/amd64 rust:1-slim-bookworm AS python
RUN apt-get update && apt-get install -y --no-install-recommends python3 curl git ca-certificates build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY pyproject.toml uv.lock ./
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy
RUN uv sync --frozen --no-dev --no-install-project

FROM --platform=linux/amd64 debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libstdc++6 zstd xz-utils g++ make zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=python /opt/python /opt/python
COPY --from=python /app/.venv /app/.venv
COPY --from=python /usr/local/bin/uv /usr/local/bin/uv
ENV HOME=/data DECOMP_HOME=/data/home DECOMPNET_TOOLCHAINS=/opt/toolchains DECOMP_WINDOW=0 DECOMP_TRAY=0 \
    UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy PATH=/app/.venv/bin:$PATH
# Every free compiler and tool (install_free.py), so a new instance starts ready. Proprietary compilers only by name,
# for a private image of your own: --build-arg ACCEPT_PROPRIETARY=ido. The layer is keyed on the manifest alone
# and the installer's own modules (install_free.py --manifest copies them out), so editing other packs' entries or
# any other code doesn't redo the downloads or re-upload the layer.
ARG ACCEPT_PROPRIETARY=""
COPY --from=compilers-manifest /manifest.json /build/manifest.json
# the installer's own modules only (copied by content, so another module's change leaves this layer and the next alone)
COPY --from=compilers-manifest /installer/ /build/installer/
RUN mkdir -p /data && ACCEPT_PROPRIETARY="$ACCEPT_PROPRIETARY" PYTHONPATH=/build/installer python /build/installer/install_free.py
# where native_library keeps it (toolchains.data_dir(), under HOME=/data), so the app only copies it in
COPY --from=repair /out /data/.local/share/decompnet/repair-library
COPY . /app
COPY --from=gateway /decomp-mcp-gateway /app/gateway/target/release/decomp-mcp-gateway
WORKDIR /app
# The Rust parts come from their stages above: the package build compiles none of them again.
RUN DECOMP_BUILD_GATEWAY=0 DECOMP_BUILD_RUST=0 uv sync --frozen --no-dev \
    && python -c "from decompnet.app import native_library as n; import sys; sys.exit(0 if n.ensure_repair_library() else 1)"
EXPOSE 8080
CMD ["decomp", "offload-worker"]
