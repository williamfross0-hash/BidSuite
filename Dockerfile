# syntax=docker/dockerfile:1
# BidSuite web and worker image (design 4.4): one image, two commands.
# TODO(design): 4.3 "Keeping every dependency current" decides how images are pinned
# (tag or digest); B02 uses version tags until that section is applied.
FROM ghcr.io/astral-sh/uv:0.11.32 AS uv

FROM python:3.14-slim-trixie

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    UV_COMPILE_BYTECODE=1 \
    UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv \
    PATH="/opt/venv/bin:$PATH" \
    DJANGO_SETTINGS_MODULE=app.config.settings.prod

WORKDIR /srv/app

# WeasyPrint (design 4.1, PDF reports and letters; block B62c): the Debian packages its
# documentation lists for a pip install with wheels, plus one font so text can be drawn
# (the slim image has none; TODO(design): 4.1 names no report typeface, 11.2a "one typeface").
# Tesseract OCR (design 4.1, "Tesseract OCR from the distribution's packages"; block B108):
# the AI text slots read scanned pages with it (app/ai/doctext.py), English only.
RUN apt-get update \
    && apt-get install -y --no-install-recommends \
       libpango-1.0-0 libpangoft2-1.0-0 libharfbuzz-subset0 fonts-dejavu-core \
       tesseract-ocr tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

# Dependencies come only from the hashed uv.lock. The optional build secret
# "extra_ca" is for networks that re-sign TLS; it is never written into the image.
COPY pyproject.toml uv.lock ./
RUN --mount=from=uv,source=/uv,target=/bin/uv \
    --mount=type=secret,id=extra_ca,required=false \
    if [ -s /run/secrets/extra_ca ]; then export SSL_CERT_FILE=/run/secrets/extra_ca; fi; \
    uv sync --locked --no-dev --no-install-project

COPY manage.py ./
COPY app ./app
COPY library ./library
# The licences of the outside software in this image (deploy/third_party_notices.py).
COPY THIRD_PARTY_NOTICES.txt ./

RUN useradd --system --uid 10001 --user-group --no-create-home --shell /usr/sbin/nologin bidsuite
USER bidsuite

EXPOSE 8000
# B142 (BS-045): a page waits for the worker's AI answer, at most two attempts (10.4) of
# BIDSUITE_AI_TIMEOUT_SECONDS plus the relay's slack (app/ai/relay.py). Gunicorn's own limit
# (30 seconds unless set) must be longer, or it stops the page first.
# B144 (BS-046): 16 requests at once in threads of one process, so a page that waits for the AI
# does not hold up the others. One process, because sign-in limits and used codes are kept in its
# memory (no CACHES setting). PDF libraries take turns (app/core/pdflock.py).
# TODO(design): 4.4 does not say how many requests run at once.
CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--timeout", "330", "--worker-class", "gthread", "--threads", "16", "app.config.wsgi:application"]
