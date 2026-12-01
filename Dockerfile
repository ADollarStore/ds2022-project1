# Containerized ETL pipeline for Virginia 2024 presidential results by precinct.
FROM python:3.13-slim

LABEL org.opencontainers.image.title="va-election-etl"
LABEL org.opencontainers.image.description="ETL pipeline: Virginia 2024 presidential results by precinct"

COPY --from=ghcr.io/astral-sh/uv:0.12.18 /uv /bin/uv
RUN useradd --create-home app
WORKDIR /app

# Install locked dependencies first so this layer is cached between code changes.
# Dev dependencies (pytest) are included so the tests can run inside the container.
COPY pyproject.toml uv.lock ./
RUN uv sync --frozen --no-install-project --no-cache

COPY src/ ./src/
COPY tests/ ./tests/
COPY data/ ./data/

ENV PATH=/app/.venv/bin:${PATH} PYTHONPATH=/app/src PYTHONDONTWRITEBYTECODE=1
USER app

# Default: run the pipeline on the bundled sample and write to /app/output (mount this from the host).
ENTRYPOINT ["python", "-m", "va_election_etl.pipeline"]
CMD ["--input", "data/va_2024_president_precincts.csv", "--output-dir", "output"]
