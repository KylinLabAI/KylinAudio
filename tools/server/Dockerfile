# KylinAudio whisper-compatible ASR server (P5) — Dockerfile.
#
# Multi-stage: build the Rust cdylib, then assemble a slim Python runtime with
# ffmpeg + the FastAPI server. At runtime, set KYLINAUDIO_WHISPER_MODEL to the ggml model
# path (mount it or bake it into the image); without it the server serves
# deterministic Demo transcripts.
#
# Build (CPU, default):  docker build -t kylin-audio-server -f tools/server/Dockerfile .
# Run (CPU):             docker run --rm -p 9620:9620 \
#                          -v /models:/models -e KYLINAUDIO_WHISPER_MODEL=/models/ggml-base.bin \
#                          kylin-audio-server
#
# GPU (D2): the whisper.cpp CUDA backend needs nvcc + cuBLAS/cuDNN. Build the
# core with it by pointing BUILDER_BASE at a CUDA devel image (NVIDIA/Linux only
# — NOT exercised on macOS hosts); the GPU-built .so then also needs CUDA runtime
# libs present when the container is run `--gpus all`:
#   docker build --build-arg GPU=1 \
#                --build-arg BUILDER_BASE=nvidia/cuda:12.4.1-devel-ubuntu22.04 \
#                -t kylin-audio-server-gpu -f tools/server/Dockerfile .
#   docker run --gpus all --rm -p 9620:9620 \
#     -v /models:/models -e KYLINAUDIO_WHISPER_MODEL=/models/ggml-base.bin \
#     kylin-audio-server-gpu

ARG GPU=0
# rust:1.88 is the floor: the vendored whisper-rs-sys 0.15.0 declares
# rust-version = "1.88.0", so an older builder image fails at dependency
# resolution before compiling anything.
ARG BUILDER_BASE=rust:1.88
# GPU=1 -> a CUDA devel base so nvcc is present (rust image has no CUDA toolkit).
FROM ${BUILDER_BASE} AS builder
ARG GPU
RUN set -eux; \
    ok=0; \
    for i in 1 2 3 4 5; do \
      apt-get -o Acquire::Retries=5 update \
        && apt-get -o Acquire::Retries=5 install -y --no-install-recommends cmake build-essential libclang-dev \
        && { ok=1; break; }; \
      echo "apt attempt $i failed; retrying"; sleep 5; \
    done; \
    [ "$ok" = "1" ]; \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY Cargo.toml ./
# The committed lock keeps the image's dependency graph reproducible; without
# it Cargo resolves the newest compatible crates at build time.
COPY Cargo.lock ./
# Root Cargo.toml patches whisper-rs-sys to this committed vendored copy
# (`[patch.crates-io] whisper-rs-sys = { path = "third_party/whisper-rs-sys" }`).
# Cargo resolves the patch during metadata, before any source compiles, so the
# directory must be present in the builder image.
COPY third_party/ ./third_party/
COPY core/ ./core/
COPY examples/ ./examples/
RUN if [ "$GPU" = "1" ]; then \
      cargo build --locked --release -p kylin-audio-core --features cuda; \
    else \
      cargo build --locked --release -p kylin-audio-core; \
    fi
RUN mkdir -p /out && cp target/release/*kylin_audio* /out/

FROM python:3.11-slim AS runtime
# ffmpeg re-encodes uploads to 16 kHz mono PCM; libstdc++6 lets Python dlopen the
# whisper.cpp C++ cdylib. (GPU serving additionally needs CUDA runtime libs in the
# container filesystem / mounted via the GPU driver — no python+cuda base exists,
# so that is left to the deployment host.)
RUN set -eux; \
    ok=0; \
    for i in 1 2 3 4 5; do \
      apt-get -o Acquire::Retries=5 update \
        && apt-get -o Acquire::Retries=5 install -y --no-install-recommends ffmpeg libstdc++6 \
        && { ok=1; break; }; \
      echo "apt attempt $i failed; retrying"; sleep 5; \
    done; \
    [ "$ok" = "1" ]; \
    rm -rf /var/lib/apt/lists/*
WORKDIR /app
COPY --from=builder /out/libkylin_audio.so* /usr/local/lib/
# Refresh the ldconfig cache — dlopen("libkylin_audio.so") in the Python wrapper
# consults /etc/ld.so.cache, which predates the COPY above without this.
RUN ldconfig
COPY tools/server/requirements.txt /app/tools/server/requirements.txt
RUN pip install --no-cache-dir -r /app/tools/server/requirements.txt
COPY tools/server/ /app/tools/server/
COPY wrappers/python/ /app/wrappers/python/
ENV KYLINAUDIO_LANGUAGE=zh
ENV KYLINAUDIO_HOST=0.0.0.0
ENV KYLINAUDIO_PORT=9620
EXPOSE 9620
CMD ["python", "/app/tools/server/asr_server.py"]