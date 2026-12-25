# Operations

## Run it on your own machine

Needs Python 3.12 or 3.13, Node 22, PostgreSQL 15+, Java 17+ and [Liquibase 5](https://github.com/liquibase/liquibase/releases).

```bash
liquibase lpm add postgresql --global          # once: the JDBC driver is not bundled
cp .env.example backend/.env                   # fill in SECRET_KEY, DATABASE_URL; set DEBUG=true

cd backend
python -m venv .venv && . .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python manage.py liquibase update              # schema, then content types, then a check against the models
python manage.py fetch_models                  # verifies the 131 MB in backend/models, downloads what is missing
daphne -b 127.0.0.1 -p 8000 config.asgi:application
python manage.py procrastinate worker          # second terminal: scoring, webhooks, e-mail, expiry

cd ../frontend && npm install && npm run dev   # third terminal: http://localhost:5173
```

Scanned resumes and the ID check also need [Tesseract](https://github.com/tesseract-ocr/tesseract).

Without the worker nothing is scored and silent sessions never expire. AI keys are entered in the app, never in `.env`.

## Deploy

```bash
cp .env.example backend/.env                   # DEBUG=false, real APP_BASE_URL and ALLOWED_HOSTS
export POSTGRES_PASSWORD=...                   # or a .env file next to docker-compose.yml
docker compose up --build -d                   # web on port 8080; put TLS in front of it
docker compose --profile monitoring up -d      # Prometheus; first write METRICS_TOKEN into deploy/metrics_token
```

`schema` applies Liquibase and must succeed before any API or worker starts. API replicas join the balancer when
`/api/health/ready/` answers 200, which includes warm vision models, the database and the schema.

**Rolling update.** Replace one replica at a time (`docker compose up -d --no-deps --scale api=3 api`, then scale back, or a Swarm or
Kubernetes rollout with the same readiness check). Candidates on a stopped replica reconnect within seconds; their session waits 90 s.
Changesets must work with the previous version too: add first, remove in a later release.

**Database failover.** `docker compose -f docker-compose.yml -f docker-compose.ha.yml up -d` runs PostgreSQL under Patroni with three etcd
members. The application gets every host in `DATABASE_HOSTS` and connects to whichever accepts writes. This was tested on one machine by
killing a primary and promoting its replica: the API answered 0.5 s after the promotion. The Compose files themselves have not been run.

**Roll back.** Start the previous image. If the schema must go back as well: `python manage.py liquibase rollback-count N`.

## Change the schema

1. Change the model.
2. Add `backend/db/changelog/0NN-name.sql` with a `--rollback` for each changeset, and include it at the end of `root.yaml`.
3. `python manage.py liquibase update`. It ends with `schema_check`, which names every difference between models and tables.

Never edit a released changeset. After upgrading Django, allauth or Procrastinate, check their release notes for new migrations and add
them as a changeset.

## Watch

`/metrics` needs `Authorization: Bearer $METRICS_TOKEN` (loopback only when the token is empty). Rules are in `deploy/alerts.yml`.

| Metric | Look closer when |
|---|---|
| `proctor_frame_seconds` p95 | above 0.4 s: add API replicas or CPU |
| `voice_response_seconds` p95 | above 3 s |
| `voice_model_connects_total{result="error"}` | more errors than connections: quota, key, provider status |
| `interview_sockets_refused_total` | any: raise replicas, not the per-process limit |
| `interview_scoring_total{result="failed"}` | any |
| `jobs_late` in `/api/health/ready/` | above 0: the worker is down or too small |

Logs are JSON on stdout with a request id. They contain ids, not transcripts or contact details.

## Back up and restore

`backup` writes an hourly dump to the `backups` volume and keeps 7 days. Copy that volume and `media` (or the bucket) to another place.

```bash
docker compose stop api worker
docker compose exec -T db pg_restore -U interview -d interview --clean --if-exists < interview-....dump
docker compose start api worker
```

Practise this once before going live, and time it: the target is 30 minutes.

## Secrets

| Secret | Changing it |
|---|---|
| `SECRET_KEY` | signs everyone out |
| `PROCTOR_TOKEN_SECRET` | running interviews need a reload |
| `STORED_SECRETS_KEY` | put the old one in `STORED_SECRETS_PREVIOUS`, run `manage.py rotate_secrets`, then remove the old one. Lose it and customers must enter their keys again |
| Organisation API key | Settings, "Replace it"; the old key stops at once |

Production refuses to start without `STORED_SECRETS_KEY`. Any secret can be read from a file: `STORED_SECRETS_KEY_FILE=/run/secrets/...`.
