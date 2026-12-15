# One image for the local Databricks emulation: Spark 4 (pipelines), DuckDB (SQL warehouse stand-in),
# FastAPI app backend, pytest. The React build is produced in a separate node stage.
FROM node:22-slim AS frontend
WORKDIR /app/frontend
COPY src/apps/pm_platform/frontend/package*.json ./
RUN if [ -f package.json ]; then npm ci; fi
COPY src/apps/pm_platform/frontend/ ./
RUN if [ -f package.json ]; then npm run build; else mkdir -p dist; fi

FROM python:3.12-slim-bookworm
RUN apt-get update && apt-get install -y --no-install-recommends openjdk-17-jre-headless procps && rm -rf /var/lib/apt/lists/*
# architecture-independent JAVA_HOME (amd64 / arm64)
RUN ln -s "$(dirname "$(dirname "$(readlink -f "$(which java)")")")" /usr/lib/jvm/default-java-17
ENV JAVA_HOME=/usr/lib/jvm/default-java-17 PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /repo
COPY docker/requirements-dev.txt /tmp/requirements-dev.txt
RUN pip install --no-cache-dir -r /tmp/requirements-dev.txt
# semantic search model baked into the image: no download at run time (same weights as the index build)
ENV FASTEMBED_CACHE_PATH=/opt/fastembed
RUN python -c "from fastembed import TextEmbedding; TextEmbedding('BAAI/bge-small-en-v1.5', cache_dir='/opt/fastembed')"
COPY . /repo
COPY --from=frontend /app/frontend/dist /repo/src/apps/pm_platform/frontend/dist
ENV PYTHONPATH=/repo/src
