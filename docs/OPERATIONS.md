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
python manage.py procrastinate worker --delete-jobs successful   # second terminal: scoring, webhooks, e-mail, expiry

cd ../frontend && npm install && npm run dev   # third terminal: http://localhost:5173
```

Scanned resumes and the ID check also need [Tesseract](https://github.com/tesseract-ocr/tesseract).

Without the worker nothing is scored and silent sessions never expire. `--delete-jobs successful` removes finished jobs, whose
arguments carry invitation links (encrypted). AI keys are entered in the app, never in `.env`.

## Publish it from one computer (free Cloudflare tunnel)

Needs [Caddy](https://github.com/caddyserver/caddy/releases) and [cloudflared](https://github.com/cloudflare/cloudflared/releases), on PATH or named in `CADDY` and `CLOUDFLARED`.

```bash
python deploy/publish.py            # with the Python environment of the backend; Ctrl+C stops everything
python deploy/publish.py --local    # rehearsal on http://localhost:8080, without the tunnel
```

It builds the web app, brings the schema up to date, starts two API processes, three workers (jobs; webhooks; the 10 s sweep), Caddy and the tunnel in
production mode, starts again whatever ends, dumps the database and copies new files every hour (`PG_BIN` names the folder of `pg_dump`) and prints the
address. Logs and backups are in `%LOCALAPPDATA%/ai-voice-interview/publish` (`PUBLISH_HOME`).

* The site is up while this program runs and the computer is awake. **The free address changes with every start**, and earlier invitation links stop working.
  For an address that stays: add your domain to a free Cloudflare account, create a tunnel to `http://127.0.0.1:8080`, and set `TUNNEL_TOKEN` and `PUBLIC_URL`.
* Cloudflare gives no uptime promise for free addresses and allows 200 requests at a time.
* Without `EMAIL_HOST` nobody gets letters: links are copied by hand and forgotten passwords cannot be reset.
* It takes half as many interviews at once as the computer has processor threads (`MAX_CONCURRENT_INTERVIEWS` per API process changes that). Others are asked to come back.

## Deploy with containers

```bash
cp .env.example backend/.env                   # DEBUG=false, real APP_BASE_URL and ALLOWED_HOSTS
export POSTGRES_PASSWORD=...                   # or a .env file next to docker-compose.yml
export NUM_PROXIES=2                           # TLS proxy + this stack's nginx; 1 only if nothing stands in front of it
export IMAGE_TAG=$(git rev-parse --short HEAD) # names the images after the commit
docker compose up --build -d                   # web on port 8080; put TLS in front of it
docker compose --profile monitoring up -d      # Prometheus and Alertmanager; first write METRICS_TOKEN into deploy/metrics_token
```

`schema` applies Liquibase and must succeed before any API or worker starts. **Readiness is not a gate at the balancer:** nginx
sends requests to every running API replica, the one with the fewest connections first, and leaves out for 5 s one that does not
answer. A replica that is starting can get requests before its vision models are warm. Docker shows it `healthy` once
`/api/health/ready/` answers 200 (models, database, schema), so wait for that before stopping an old one. (On one computer, Caddy
checks readiness itself.)

**Build and push** (with `IMAGE_TAG` set; a registry only when the servers do not build for themselves):

```bash
export REGISTRY=registry.example.com/team/     # with the final slash
docker compose build
docker compose push web api schema             # the workers use the api image
```

**Roll out** on the server, with the same `REGISTRY` and the new `IMAGE_TAG` (add the two `-f` options with HA):

```bash
docker compose pull web api schema             # not needed when built here
docker compose run --rm schema                 # the schema first: changesets must work with the previous code too
# one API replica at a time; do these three lines twice
docker compose up -d --no-build --no-deps --no-recreate --scale api=3 api
docker compose ps api                          # until the new one is healthy
docker stop <an old api container> && docker rm <it>
docker compose up -d --no-build --no-deps web worker worker-webhooks worker-realtime
docker compose run --rm permissions            # content types, and the schema against the models
```

Replacing `web` drops open connections for a moment. Candidates on a stopped replica reconnect within seconds; their session waits 90 s (ARCHITECTURE 4.1). Changesets: add first,
remove in a later release.

**Roll back.** The same steps with the earlier `IMAGE_TAG`, leaving out `schema` and `permissions` (the old code runs on the newer
schema). Keep earlier images: do not prune them. If the schema itself must go back, do it afterwards and with the **new** tag,
which is the one that holds the rollback statements: `IMAGE_TAG=<new> docker compose run --rm schema rollback-count N`.
On one computer: check out the earlier commit and start `publish.py` again.

**Database failover.** `docker compose -f docker-compose.yml -f docker-compose.ha.yml up -d` runs PostgreSQL under Patroni with three etcd
members. The application gets every host in `DATABASE_HOSTS` and connects to whichever accepts writes. This was tested on one machine by
killing a primary and promoting its replica: the API answered 0.5 s after the promotion. The Compose files themselves have not been run.

**Without Redis.** Start with `REDIS_URL=` (empty) in the shell or the `.env` next to `docker-compose.yml`: the cache moves into
PostgreSQL and sockets find changes by polling. With it set, signing in needs Redis (ARCHITECTURE 3.1).

## Change the schema

1. Change the model.
2. Add `backend/db/changelog/0NN-name.sql` with a `--rollback` for each changeset, and include it at the end of `root.yaml`.
3. `python manage.py liquibase update`. It ends with `schema_check`, which names every difference between models and tables.

Never edit a released changeset. After upgrading Django, allauth or Procrastinate, check their release notes for new migrations and add
them as a changeset.

## Watch

`/metrics` needs `Authorization: Bearer $METRICS_TOKEN` (loopback only when the token is empty). Rules are in `deploy/alerts.yml`.

| Metric or alert | Look closer when |
|---|---|
| `ApiReplicaDown` | fewer than 2 replicas answer (change the number in the rule with `deploy.replicas`) |
| `proctor_frame_seconds` p95 | above 0.4 s: add API replicas or CPU |
| `voice_response_seconds` p95 | above 2 s, the target |
| `voice_model_connects_total{result="error"}` | more errors than connections: quota, key, provider status |
| `interview_sockets_refused_total` | any: raise replicas, not the per-process limit |
| `scorecard_oldest_pending_seconds` | above 300: a scorecard misses the 5-minute target |
| `scorecards_last_hour{status="failed"}` | any |
| `jobs_failed_last_hour` | more than a few |
| `jobs_late` | above 0: a worker is down or too small |
| `database_up` | 0 |
| `ErrorBudgetBurning`, `AvailabilityBelowTarget` | 5xx answers above 1.44% over an hour, or above 0.1% over 30 days |

The availability rules count only API requests that reached a replica, not interview sockets: also check the public address
from outside. Nothing watches the files, the backups or Redis.

**Who is told.** Alertmanager (profile `monitoring`, http://127.0.0.1:9093) takes its receiver from the shell or the `.env`
next to `docker-compose.yml`: `ALERT_WEBHOOK_URL`, or `ALERT_EMAIL_TO` with `ALERT_SMTP_HOST=host:587` (and
`ALERT_SMTP_USER`, `ALERT_SMTP_PASSWORD`, `ALERT_EMAIL_FROM`). With neither, alerts are only shown there. Send one test alert
before relying on it. The rules and the written configuration passed `promtool` 3.8.0 and `amtool` 0.28.1; no alert has been
delivered.

Logs are JSON on stdout with a request id. They contain ids, not transcripts or contact details.

## Back up and restore

Every hour: a database dump, then a copy of the files under `MEDIA_ROOT` (recordings, stills, resumes), new and changed files
only. Compose does it in `backup` (`deploy/backup.sh`, volume `backups`), `publish.py` next to its dumps. These copies are on
the same host, so copy them off it, to a place that also removes what is removed here:

```bash
docker compose cp backup:/backups/. ./offsite/     # then mirror ./offsite with deletions, for example rsync --delete
```

**Erasure and retention.** Dumps are deleted 7 days after they were made. A file deleted at the source (erased, or past its
retention) is moved to `media-deleted` at the next run and removed 7 days later. So an erased person stays in these backups for
at most 7 days and a few hours, as long as the backup job keeps running; any copy taken elsewhere must follow the same rule.
Keep a note, outside the database, of erasure requests, and after a restore repeat those made since the dump.

**Object storage** (`S3_BUCKET`) is the way out of the single volume; the job then copies no files. Switch on versioning, and a
lifecycle rule that removes old versions after 7 days, or erased files stay for ever.

Restore (the services that write are stopped first):

```bash
docker compose stop api worker worker-webhooks worker-realtime
docker compose cp backup:/backups/interview-....dump .
docker compose exec -T db pg_restore -U interview -d interview --clean --if-exists < interview-....dump
# files; `media-deleted` is left out on purpose, take single files from it only if they were deleted by mistake
docker compose exec -T backup tar -C /backups/media -cf - . | docker compose run --rm -T --no-deps api tar -C /app/media -xf -
docker compose start api worker worker-webhooks worker-realtime
```

With `docker-compose.ha.yml`, `db` is only a client, so name both nodes and ask for the one that takes writes:

```bash
docker compose -f docker-compose.yml -f docker-compose.ha.yml exec -T db pg_restore   -d "host=db1,db2 user=interview dbname=interview target_session_attrs=read-write" --clean --if-exists < interview-....dump
```

Practise this before going live, and time it: the target is 30 minutes, and a database of the size in ARCHITECTURE section 2
has not been timed. Last tried on 25 December 2026 with a small dump: restored into an empty database in 9 s, the schema
matched, and all event logs were intact. On 26 December 2026, outside containers: `backup.sh` and the file copy of
`publish.py` ran on test folders, and a two-host connection string of the HA kind took `pg_restore` past a read-only node to the
writable one. The container commands above have not been run.

## Secrets

| Secret | Changing it |
|---|---|
| `SECRET_KEY` | signs everyone out |
| `PROCTOR_TOKEN_SECRET` | running interviews need a reload |
| `STORED_SECRETS_KEY` | put the old one in `STORED_SECRETS_PREVIOUS`, run `manage.py rotate_secrets`, then remove the old one. Lose it and customers must enter their keys again |
| `EMAIL_HOST_PASSWORD` | restart the API and the worker |
| Organisation API key | Settings, "Replace it"; the old key stops at once |

Production refuses to start without `STORED_SECRETS_KEY`. Any secret can be read from a file: `STORED_SECRETS_KEY_FILE=/run/secrets/...`.
