# Python worker image (DP 2.13): `sr worker` (jobs) and `sr live` (md-ingest, once the D-13 adapter exists).
# No secrets in the image: DATABASE_URL / DIRECT_URL, SEC_EDGAR_USER_AGENT etc. come from the runtime environment.
FROM python:3.12-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy
RUN pip install --no-cache-dir uv==0.5.* && useradd --create-home --uid 10001 sr
WORKDIR /app
COPY pyproject.toml uv.lock ./
COPY services/py/pyproject.toml services/py/pyproject.toml
COPY services/py/sr services/py/sr
RUN uv sync --frozen --no-dev --no-editable
COPY config config
ENV PATH="/app/.venv/bin:$PATH"
USER sr
# data/ (Parquet layer, evidence store) is a mounted volume, never baked into the image
VOLUME ["/app/data"]
HEALTHCHECK --interval=60s --timeout=10s CMD python -c "import sr; print(sr.SCHEMA_VERSION)" || exit 1
ENTRYPOINT ["sr"]
CMD ["worker"]
