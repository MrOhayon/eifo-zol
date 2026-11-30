# Scraper runner image (SCRAPER_SINK=local on the server, or upload from any host).
#
# Build from the REPO ROOT (the image needs scraper/ as a package directory):
#   docker build -f scraper/Dockerfile -t eifozol-scraper .
# Run (hourly loop; env from .env, archive + state on a volume):
#   docker run -d --name eifozol-scraper --env-file .env -v eifozol-raw:/data/raw eifozol-scraper
# One pass and exit:
#   docker run --rm --env-file .env -v eifozol-raw:/data/raw eifozol-scraper once
#
# The parser worker can use the same image:
#   docker run ... --entrypoint python eifozol-scraper -m scraper.runner.worker
FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1 \
    RAW_ARCHIVE_DIR=/data/raw

WORKDIR /app

# Dependencies first: the exact pins of backend/requirements.lock, the same set the server
# image (backend/Dockerfile) and CI use, so this image never pulls an untested version. It
# covers scraper/pyproject.toml's dependencies (checked by backend/scripts/lock_deps.py
# --check in CI) plus the API's, which this image does not need but which cost only disk.
COPY backend/requirements.lock /tmp/requirements.lock
RUN pip install --no-compile --no-deps -r /tmp/requirements.lock \
 && pip check \
 && rm -f /tmp/requirements.lock

COPY scraper /app/scraper
RUN rm -rf /app/scraper/tests /app/scraper/build /app/scraper/*.egg-info \
    && useradd --create-home --uid 10001 eifozol \
    && mkdir -p /data/raw \
    && chown -R eifozol:eifozol /data

USER eifozol
VOLUME ["/data/raw"]

# Runs with /app as the working directory, so `scraper` is importable; the runner
# itself moves into $RAW_ARCHIVE_DIR/_state/work (the upstream library writes cookie
# files into the working directory).
ENTRYPOINT ["python", "-m", "scraper.runner.run"]
CMD ["loop"]
