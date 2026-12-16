# One image for the replay API (port 8000) and the simulated plant (port 8001); compose picks the command.
# Build from the repository root: docker compose build

# --- Stage 1: the optional Rust steam module (6x faster simulator physics) as an abi3 wheel ---
ARG IMAGE_LIBRARY=docker.io/library
FROM ${IMAGE_LIBRARY}/python:3.11.9-slim-bookworm AS steam
RUN apt-get update && apt-get install -y --no-install-recommends curl build-essential \
    && rm -rf /var/lib/apt/lists/* \
    && curl -sSf https://sh.rustup.rs | sh -s -- -y --profile minimal --default-toolchain stable
ENV PATH="/root/.cargo/bin:${PATH}"
RUN pip install --no-cache-dir "maturin>=1.5,<2"
COPY rust/steam /src/steam
RUN maturin build --release --manifest-path /src/steam/Cargo.toml --out /wheels

# --- Stage 2: the runtime ---
FROM ${IMAGE_LIBRARY}/python:3.11.9-slim-bookworm
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PYTHONUTF8=1 \
    PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /app

# Dependencies first, so a code change does not reinstall them.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
COPY requirements-lock.txt .
RUN pip install -r requirements-lock.txt
COPY --from=steam /wheels /wheels
RUN pip install /wheels/*.whl && rm -rf /wheels

# Code and the files the services read. data/ is not copied: compose mounts it read-only.
COPY scripts ./scripts
COPY config ./config
COPY models ./models
COPY reports ./reports
COPY docs ./docs

# Not root. The accounts, review log, passcode hash and simulator history live in this home folder (a named volume).
RUN useradd --create-home --uid 10001 app \
    && mkdir -p /home/app/.ai_scada_simulator /app/data \
    && chown -R app:app /home/app/.ai_scada_simulator
USER app

# The simulator binds to all interfaces inside the container only; compose publishes it on the host's loopback.
ENV AI_SCADA_SIM_HOST=0.0.0.0
EXPOSE 8000 8001
CMD ["python", "-m", "uvicorn", "scripts.api.main:app", "--host", "0.0.0.0", "--port", "8000"]
