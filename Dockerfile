# Production container image for the QueueMind FastAPI backend
FROM docker.io/library/python:3.12-slim AS runtime

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# Install runtime dependencies without baking any secrets into image layers
COPY pyproject.toml README.md ./
COPY queuemind ./queuemind
COPY alembic.ini ./
COPY alembic ./alembic
COPY scripts ./scripts

RUN pip install --upgrade pip && \
    pip install . && \
    groupadd --system queuemind && \
    useradd --system --gid queuemind --create-home queuemind && \
    chown -R queuemind:queuemind /app

USER queuemind

EXPOSE 8000

HEALTHCHECK --interval=15s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/ready', timeout=3)"

CMD ["uvicorn", "queuemind.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
