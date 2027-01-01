# Own stage so Dependabot sees the version; it only parses FROM.
FROM ghcr.io/astral-sh/uv:0.14.0@sha256:63f073253f2826c7776cfd6072c08003422c4ada0ed87c7edc734ad2358f2c7f AS uv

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
