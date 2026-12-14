# The Deep Permuter's offload worker (src/decompnet/offload_worker.py), for any container host.
#   docker build -f packaging/offload/Dockerfile -t decomp-offload .
#   docker run -p 8080:8080 -e DECOMP_OFFLOAD_TOKEN=<secret> decomp-offload
# docs/PERMUTER_OFFLOAD.md has each provider's steps. x86-64 only: the Linux compilers are x86-64 builds.
FROM --platform=linux/amd64 rust:1-slim-bookworm AS build
RUN apt-get update && apt-get install -y --no-install-recommends python3 curl git ca-certificates build-essential \
    && rm -rf /var/lib/apt/lists/*
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv
WORKDIR /app
COPY . .
ENV UV_PYTHON_INSTALL_DIR=/opt/python UV_LINK_MODE=copy
RUN uv sync --frozen --no-dev

FROM --platform=linux/amd64 debian:bookworm-slim
RUN apt-get update && apt-get install -y --no-install-recommends ca-certificates libstdc++6 zstd xz-utils g++ make zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*
COPY --from=build /opt/python /opt/python
COPY --from=build /app /app
COPY --from=build /usr/local/bin/uv /usr/local/bin/uv
# Every free compiler and tool (install_free.py: all consoles, not only setup's N64 set), baked into the image so a new instance starts ready. Proprietary compilers are
# never fetched here: decompdecomp installs them only after their owner accepts the licence in Setup.
ENV HOME=/data DECOMP_HOME=/data/home DECOMPNET_TOOLCHAINS=/opt/toolchains DECOMP_WINDOW=0 DECOMP_TRAY=0 PATH=/app/.venv/bin:$PATH
RUN mkdir -p /data && decomp setup
# Proprietary compilers only by name, for a private image of your own: --build-arg ACCEPT_PROPRIETARY=ido
ARG ACCEPT_PROPRIETARY=""
COPY packaging/offload/install_free.py /tmp/install_free.py
RUN ACCEPT_PROPRIETARY="$ACCEPT_PROPRIETARY" python /tmp/install_free.py && rm /tmp/install_free.py
EXPOSE 8080
CMD ["decomp", "offload-worker"]
