# syntax=docker/dockerfile:1
FROM python:3.13-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 PIP_NO_CACHE_DIR=1

# libegl1/libgles2/libgl1: MediaPipe and OpenCV load these at runtime. libsndfile1: recordings. tesseract: scanned resumes.
RUN apt-get update && apt-get install -y --no-install-recommends \
        libegl1 libgles2 libgl1 libglib2.0-0 libsndfile1 tesseract-ocr \
    && rm -rf /var/lib/apt/lists/* \
    && useradd --create-home --uid 10001 app

WORKDIR /app
COPY backend/requirements.txt ./
RUN pip install -r requirements.txt

COPY backend/ ./
RUN mkdir -p models media staticfiles && chown -R app:app /app
USER app

# Values that only satisfy settings.py while building; nothing connects.
ENV SECRET_KEY=build STORED_SECRETS_KEY=only-while-building-the-image-0000 DATABASE_URL=postgres://build:build@127.0.0.1/build
# the models are part of the repository; this verifies their checksums
RUN python manage.py fetch_models && python manage.py collectstatic --noinput
ENV SECRET_KEY= STORED_SECRETS_KEY= DATABASE_URL=

EXPOSE 8000
HEALTHCHECK --interval=10s --timeout=5s --start-period=60s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health/ready/', timeout=4)"
# -v 0: Daphne's own access log would write candidates' links; the application logs requests without them
CMD ["daphne", "-v", "0", "-b", "0.0.0.0", "-p", "8000", "config.asgi:application"]
