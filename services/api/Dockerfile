# OmniMemory API Dockerfile
FROM python:3.12-slim

# Install uv for fast dependency management
COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv

# Install system dependencies for Pillow/image processing
RUN apt-get update && apt-get install -y --no-install-recommends \
    ffmpeg \
    libheif-dev \
    ca-certificates \
    curl \
    && rm -rf /var/lib/apt/lists/*

# PostgreSQL client tools matching the server major version (15) for backups;
# a newer pg_dump can emit settings that a 15 server rejects on restore.
RUN install -d /usr/share/postgresql-common/pgdg \
    && curl -fsSL https://www.postgresql.org/media/keys/ACCC4CF8.asc \
        -o /usr/share/postgresql-common/pgdg/apt.postgresql.org.asc \
    && . /etc/os-release \
    && echo "deb [signed-by=/usr/share/postgresql-common/pgdg/apt.postgresql.org.asc] https://apt.postgresql.org/pub/repos/apt ${VERSION_CODENAME}-pgdg main" \
        > /etc/apt/sources.list.d/pgdg.list \
    && apt-get update && apt-get install -y --no-install-recommends postgresql-client-15 \
    && rm -rf /var/lib/apt/lists/*

WORKDIR /app

# Copy all source files
COPY pyproject.toml uv.lock ./
COPY app ./app
COPY migrations ./migrations
# Synthetic fixtures for `python -m app.scripts.ai_eval` (about 200 KB).
COPY eval ./eval

# Create virtual environment and install dependencies
RUN uv sync --locked --no-dev

# Expose port
EXPOSE 8000

# Run migrations on startup, then start uvicorn
CMD ["sh", "-c", "uv run python -m app.db.migrator && uv run uvicorn app.main:app --host 0.0.0.0 --port 8000"]
