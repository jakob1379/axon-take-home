# Own stage so Dependabot sees the version; it only parses FROM.
FROM ghcr.io/astral-sh/uv:0.13.15@sha256:9e1afff0fa28872489c48436636abdb8b81f1a7cb4ad2052e73cb28b834f0027 AS uv

# --- Base Stage: Install Dependencies ---
FROM python:3.13-slim-bookworm AS base

ENV PYTHONUNBUFFERED=True
WORKDIR /app

# Install uv
COPY --from=uv /uv /uvx /bin/

# Copy project definition files for caching
COPY pyproject.toml uv.lock ./

# Install the locked dependencies using uv
RUN uv sync --frozen --no-install-project --no-dev

# --- Final Stage: Build Application Image ---
FROM python:3.13-slim-bookworm AS runner

ENV PYTHONPATH=/app/src HOST=0.0.0.0

WORKDIR /app

# Copy the virtual environment from the base stage
COPY --from=base /app/.venv ./.venv

# Copy application code
COPY . /app

# Set the entrypoint
CMD ["/app/.venv/bin/python", "/app/src/axon_takehome/server.py"]
