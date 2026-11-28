# SalonOS backend image. NOT BUILT OR RUN in the authoring environment (no Docker available there): verify on first use.
FROM python:3.13-slim AS base
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
WORKDIR /srv/backend

COPY pyproject.toml ./
COPY requirements/runtime.lock ./requirements/runtime.lock
# dependencies first, from the hash-pinned lock (a changed or unlisted package fails the build); then the app itself
RUN pip install --require-hashes --no-deps -r requirements/runtime.lock
COPY app ./app
COPY alembic ./alembic
COPY alembic.ini ./
RUN pip install --no-deps .

# run as an unprivileged user; configuration comes from the environment only (no .env baked into the image)
RUN useradd --system --uid 10001 salonos
USER salonos
ENV SALONOS_ENV_FILE=/dev/null
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health', timeout=4).status == 200 else 1)"
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers"]
