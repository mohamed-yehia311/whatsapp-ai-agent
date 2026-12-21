FROM python:3.12-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PIP_DEFAULT_TIMEOUT=120 \
    PIP_RETRIES=10

WORKDIR /app

# Dependencies first, keyed only on pyproject.toml: editing code or docs does not
# re-download every package (stub README/app just satisfy the build backend).
# If `wheelhouse/` holds wheels (make wheelhouse), install offline from it; else from PyPI.
COPY pyproject.toml ./
COPY wheelhouse/ /tmp/wheelhouse/
RUN mkdir app && touch app/__init__.py README.md \
    && if ls /tmp/wheelhouse/*.whl >/dev/null 2>&1; then \
         pip install --no-index --find-links /tmp/wheelhouse ".[dev]"; \
       else pip install ".[dev]"; fi \
    && rm -rf app README.md /tmp/wheelhouse

# The source tree itself is the package (it wins over the stub installed above): code changes
# rebuild without pip, so without the network.
ENV PYTHONPATH=/app
RUN useradd --create-home appuser
COPY --chown=appuser . .
USER appuser

EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
