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

# The Rust gateway: the deep search's Rust engine and its candidate cache, which chunked searches carry on.
FROM --platform=linux/amd64 rust:1-slim-bookworm AS gateway
RUN apt-get update && apt-get install -y --no-install-recommends build-essential git ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY gateway/ /src/gateway/
# and the files outside its folder that it includes (grep gateway/src for "../../")
COPY native/ /src/native/
COPY src/decompnet/hosted_merge.sql /src/src/decompnet/hosted_merge.sql
COPY tests/golden/ /src/tests/golden/
RUN cargo build --locked --release --manifest-path /src/gateway/Cargo.toml --target-dir /target \
    && cp /target/release/decomp-mcp-gateway /decomp-mcp-gateway

# The pinned decomp-repair library (its Rust engine), keyed on its pin alone.
FROM --platform=linux/amd64 rust:1-slim-bookworm AS repair
RUN apt-get update && apt-get install -y --no-install-recommends python3 ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY src/decompnet/repair_library.toml packaging/offload/build_repair_library.py /build/
RUN python3 /build/build_repair_library.py /build/repair_library.toml /out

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
# for a private image of your own: --build-arg ACCEPT_PROPRIETARY=ido. The layer is keyed on the toolchain list and
# the installer; the rest of the package is only mounted for the run, so a code change doesn't redo the downloads.
ARG ACCEPT_PROPRIETARY=""
COPY src/decompnet/toolchains.toml src/decompnet/toolchains.py packaging/offload/install_free.py /build/
RUN --mount=type=bind,source=src,target=/build/src mkdir -p /data \
    && ACCEPT_PROPRIETARY="$ACCEPT_PROPRIETARY" PYTHONPATH=/build/src python /build/install_free.py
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
