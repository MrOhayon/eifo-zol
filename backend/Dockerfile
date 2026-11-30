# One image for every Python service of eifo-zol (docker-compose.yml):
#   api            uvicorn app.main:app
#   migrate        alembic -c /app/backend/alembic.ini upgrade head
#   parser-worker  python -m scraper.runner.worker
#   scraper        python -m scraper.runner.run
#
# Build context is the REPO ROOT, because the image carries both packages:
#   docker build -f backend/Dockerfile -t eifozol .
#
# Layout inside the image:
#   /app/backend   backend/ (app package, alembic, alembic.ini, app/data/*.csv seed files)
#   /app/scraper   scraper/ (import name `scraper`; tests and fixtures left out)
#   /data/raw      raw-file archive (named volume, shared by api, worker and scraper). Owned by
#                  uid 10001 here, so a new named volume mounted on it inherits that owner.
#   /work          writable working directory. il-supermarket-scraper opens ./logging.log
#                  in the current directory when it is imported, so cwd must be writable.
FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    PYTHONPATH=/app/backend:/app \
    RAW_ARCHIVE_DIR=/data/raw \
    TZ=Asia/Jerusalem

# Runtime dependencies: the exact pins of backend/requirements.lock (every package, transitive
# ones included, resolved for CPython 3.12 manylinux x86_64 within the [project].dependencies
# ranges of backend/pyproject.toml + scraper/pyproject.toml). CI tests the same pins
# (requirements-dev.lock) and fails when a pyproject range and the lock disagree
# (backend/scripts/lock_deps.py --check). --no-deps installs exactly the lock, and pip check
# fails the build if the lock is missing a dependency. The packages themselves are not
# pip-installed: they run from source via PYTHONPATH.
COPY backend/requirements.lock /tmp/req/requirements.lock
RUN pip install --no-compile --no-deps -r /tmp/req/requirements.lock \
 && pip check \
 && rm -rf /tmp/req

RUN groupadd --system --gid 10001 eifozol \
 && useradd --system --uid 10001 --gid 10001 --home-dir /work --shell /usr/sbin/nologin eifozol \
 && mkdir -p /app /work /data/raw \
 && chown 10001:10001 /work /data/raw

COPY backend/alembic.ini backend/pyproject.toml /app/backend/
COPY backend/alembic /app/backend/alembic
COPY backend/app /app/backend/app
COPY scraper /app/scraper
RUN rm -rf /app/scraper/tests /app/scraper/build /app/scraper/*.egg-info \
 && find /app -type d \( -name __pycache__ -o -name .pytest_cache -o -name .ruff_cache \) -prune -exec rm -rf {} + \
 && test -f /app/backend/app/data/cities.csv \
 && test -f /app/backend/app/data/city_aliases.csv \
 && python -c "import app, scraper"

USER 10001:10001
WORKDIR /work
EXPOSE 8000

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--proxy-headers", "--forwarded-allow-ips", "*"]
