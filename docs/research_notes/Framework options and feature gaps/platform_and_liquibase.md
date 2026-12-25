# Platform frameworks and Liquibase for Django 6.1 / DRF 3.18 / Channels 4.3 / Python 3.13 (as of 2026-12-25)

## Which custom components should be replaced? (verdict table and snippets)

### Takeaway
Replace the three polling loops with Procrastinate (or django-q2 if SQLite must stay) and adopt standard libraries for signing, logging, errors, health, schema and login. Keep the tenant API key code, the SSRF guard and the outbox table.

### Cited Findings

Versions and classifiers below come from the PyPI JSON of each package (`https://pypi.org/pypi/<name>/json`), read on 2026-12-25. "6.1 confirmed" means a `Framework :: Django :: 6.1` classifier or a 6.1 CI entry.

| Component | Verdict | Package / version | Django 6.1 | Licence | Source |
|---|---|---|---|---|---|
| Tenant API keys | KEEP | (djangorestframework-api-key 3.1.0, 2025-04-04, rejected) | not confirmed (classifiers to 5.2) | MIT | [PyPI](https://pypi.org/project/djangorestframework-api-key/) |
| Candidate HMAC tokens | REPLACE (low priority) | PyJWT 2.15.1 | n/a (no Django dependency) | MIT | [PyPI](https://pypi.org/project/PyJWT/) |
| Outbox table and SSRF guard | KEEP | custom | n/a | n/a | n/a |
| Webhook signing format | REPLACE | standardwebhooks 1.4.2 | n/a | MIT | [PyPI](https://pypi.org/project/standardwebhooks/) |
| Delivery command, watchdog, purge | REPLACE | procrastinate 3.12.0 | 6.1 dependency group in repo | MIT | [PyPI](https://pypi.org/project/procrastinate/), [pyproject](https://github.com/procrastinate-org/procrastinate/blob/main/pyproject.toml) |
| Same, if SQLite must stay | ALTERNATIVE | django-q2 1.11.1 | README lists 5.2, 6.0, 6.1 | MIT | [PyPI](https://pypi.org/project/django-q2/) |
| DRF throttles | KEEP, add shared cache | Django cache (Redis or database) | built in | BSD | [DRF](https://www.django-rest-framework.org/api-guide/throttling/) |
| Metrics | ADD | prometheus-client 0.27.0 | n/a | Apache-2.0 AND BSD-2-Clause | [PyPI](https://pypi.org/project/prometheus-client/) |
| (django-prometheus 2.5.0) | do not install | 2.5.0 release pins `Django<6.1` | NO (master allows `<6.2`, unreleased) | Apache | [PyPI](https://pypi.org/project/django-prometheus/), [setup.py](https://github.com/korfuri/django-prometheus/blob/master/setup.py) |
| Tracing | ADD (optional) | opentelemetry-instrumentation-django / -asgi 0.67b2 (beta) | not declared | Apache-2.0 | [PyPI](https://pypi.org/project/opentelemetry-instrumentation-django/) |
| Error reporting | ADD | sentry-sdk 3.1.0 | tox runs django 6.1.4 | MIT | [tox.ini](https://github.com/getsentry/sentry-python/blob/master/tox.ini) |
| Plain logging | REPLACE | django-structlog 12.0.0 + structlog 26.1.0 | confirmed | MIT; MIT OR Apache-2.0 | [PyPI](https://pypi.org/project/django-structlog/) |
| Health checks | REPLACE | django-health-check **4.8.0** (pin) | confirmed | MIT | [PyPI](https://pypi.org/project/django-health-check/4.8.0/) |
| OpenAPI | ADD | drf-spectacular 0.30.0 | not confirmed (to 6.0) | BSD-3-Clause | [tox.ini](https://github.com/tfranzel/drf-spectacular/blob/master/tox.ini) |
| Local file storage | REPLACE only when object storage is needed | django-storages 1.14.6 (2025-04-02) | not confirmed (classifiers to 5.1; tox 6.0 and main) | BSD-3-Clause | [tox.ini](https://github.com/jschneier/django-storages/blob/master/tox.ini) |
| Recruiter login | ADD | django-allauth[headless] 65.23.3 | confirmed | MIT | [PyPI](https://pypi.org/project/django-allauth/) |
| Connection pooling | ADD | Django built-in pool; psycopg 3.3.11, psycopg-pool 3.3.4 | built in | LGPL-3.0-only | [Django docs](https://docs.djangoproject.com/en/6.1/ref/databases/) |

Reference versions: Django 6.1.4 ([PyPI](https://pypi.org/project/Django/)), DRF 3.18.3 with 6.1 classifier ([PyPI](https://pypi.org/project/djangorestframework/)), Channels 4.3.2 with classifiers only to 6.0 ([PyPI](https://pypi.org/project/channels/)).

**Snippets**

PyJWT (usage is standard library API knowledge; see [PyPI](https://pypi.org/project/PyJWT/)):
```python
token = jwt.encode({"sub": str(interview.id), "exp": now + timedelta(hours=2), "aud": "candidate"},
                   settings.CANDIDATE_TOKEN_KEY, algorithm="HS256")
claims = jwt.decode(token, settings.CANDIDATE_TOKEN_KEY, algorithms=["HS256"], audience="candidate")
```

Standard Webhooks. Secrets are base64 with an optional `whsec_` prefix; `sign(msg_id, timestamp, data)` and `verify` exist ([source](https://github.com/standard-webhooks/standard-webhooks/blob/main/libraries/python/standardwebhooks/webhooks.py)):
```python
from standardwebhooks.webhooks import Webhook
wh = Webhook(endpoint.secret)              # "whsec_<base64>"
ts = datetime.now(timezone.utc)
headers = {"webhook-id": msg_id, "webhook-timestamp": str(int(ts.timestamp())),
           "webhook-signature": wh.sign(msg_id, ts, body)}
```

Procrastinate ([Django usage](https://procrastinate.readthedocs.io/en/stable/howto/django/basic_usage.html), [cron](https://procrastinate.readthedocs.io/en/stable/howto/advanced/cron.html), [retry](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html)):
```python
# settings: INSTALLED_APPS += ["procrastinate.contrib.django"]
from procrastinate.contrib.django import app

@app.task(retry=5)          # docs also describe advanced retry strategies for backoff
def deliver_webhook(delivery_id: str): ...

@app.periodic(cron="*/1 * * * *")
@app.task
def expire_heartbeats(timestamp: int): ...

@app.periodic(cron="15 3 * * *")   # UTC by default
@app.task
def purge_expired(timestamp: int): ...
# worker: python manage.py procrastinate worker
```

django-structlog ([package README](https://pypi.org/project/django-structlog/)):
```python
INSTALLED_APPS += ["django_structlog"]
MIDDLEWARE += ["django_structlog.middlewares.RequestMiddleware"]
# plus a LOGGING formatter using structlog.stdlib.ProcessorFormatter with structlog.processors.JSONRenderer()
```

django-health-check 4.8.0. `HealthCheckView` takes a `checks` list; default checks are Cache, Database, DNS, Mail, Storage ([package](https://pypi.org/project/django-health-check/4.8.0/)):
```python
INSTALLED_APPS += ["health_check"]
path("health/", HealthCheckView.as_view(checks=[
    "health_check.checks.Database", "health_check.checks.Cache", "health_check.checks.Storage"]))
```

sentry-sdk ([docs](https://docs.sentry.io/platforms/python/)):
```python
if dsn := os.getenv("SENTRY_DSN"):
    sentry_sdk.init(dsn=dsn, traces_sample_rate=0.1)
```

drf-spectacular ([docs](https://drf-spectacular.readthedocs.io)):
```python
INSTALLED_APPS += ["drf_spectacular"]
REST_FRAMEWORK["DEFAULT_SCHEMA_CLASS"] = "drf_spectacular.openapi.AutoSchema"
urlpatterns += [path("api/schema/", SpectacularAPIView.as_view(), name="schema")]
```

django-storages ([S3 docs](https://django-storages.readthedocs.io/en/latest/backends/amazon-S3.html)):
```python
STORAGES["default"] = {"BACKEND": "storages.backends.s3.S3Storage",
    "OPTIONS": {"bucket_name": BUCKET, "region_name": REGION, "querystring_auth": True, "querystring_expire": 3600}}
```

allauth headless ([install docs](https://docs.allauth.org/en/latest/headless/installation.html); the DRF class is in the [wheel](https://pypi.org/project/django-allauth/) at `allauth/headless/contrib/rest_framework/authentication.py`):
```python
INSTALLED_APPS += ["allauth", "allauth.account", "allauth.headless"]
MIDDLEWARE += ["allauth.account.middleware.AccountMiddleware"]
HEADLESS_ONLY = True
urlpatterns += [path("accounts/", include("allauth.urls")), path("_allauth/", include("allauth.headless.urls"))]
# on recruiter views
authentication_classes = [XSessionTokenAuthentication]
```

Pooling ([Django docs](https://docs.djangoproject.com/en/6.1/ref/databases/)):
```python
DATABASES["default"]["CONN_MAX_AGE"] = 0
DATABASES["default"].setdefault("OPTIONS", {})["pool"] = {"min_size": 1, "max_size": 10}
```

### Inferences
- API keys KEEP: a sha256 hash with prefix lookup over a high-entropy key is sound. djangorestframework-api-key likewise uses an unsalted fast hash (SHA-512) for high-entropy keys ([source](https://github.com/florimondmanca/djangorestframework-api-key)), so switching gains little and risks 6.1 support and key re-issue. Verify the compare is constant-time.
- djangorestframework-simplejwt 5.5.1 (MIT, classifiers to 5.2) and django-rest-knox 6.0.0 (MIT, 6.1 confirmed) are user-bound token systems and fit account-less candidates poorly ([simplejwt](https://pypi.org/project/djangorestframework-simplejwt/), [knox](https://pypi.org/project/django-rest-knox/)). Django's own `django.core.signing` is a zero-dependency alternative.
- Read-only look at the project: `config/settings.py` sets `conn_max_age=60` while serving ASGI, against Django's advice to disable persistent connections under ASGI. It also falls back to SQLite when `DATABASE_URL` is unset; `pool` is PostgreSQL only, so guard it.
- Prometheus: expose `prometheus_client.generate_latest()` from a protected view; use multiprocess mode if running several processes.
- Unconfirmed 6.1 packages (spectacular, storages) need a live check against the running app.

### Gaps
- Not verified: OpenTelemetry behaviour on Django 6.1 / Channels, and any runtime test of the snippets (none were executed).

## Which background job system works on Windows with the least infrastructure? Periodic support?

### Takeaway
Django 6.1's built-in Tasks has no production backend. With PostgreSQL, Procrastinate is the recommendation (broker-free, cron, retries, transactional); if SQLite development must remain, use django-q2.

### Cited Findings
- Django 6.1 ships only Immediate and Dummy backends, both for development/testing, and no worker — [Django Tasks](https://docs.djangoproject.com/en/6.1/topics/tasks/)
- django-tasks-db 0.13.0 provides `django_tasks_db.DatabaseBackend` and `manage.py db_worker`; CI covers 6.1 — [README](https://github.com/RealOrangeOne/django-tasks-db), [CI](https://github.com/RealOrangeOne/django-tasks-db/blob/master/.github/workflows/ci.yml). Backend declares defer and priority support; no scheduler command in the wheel — [PyPI](https://pypi.org/project/django-tasks-db/)
- django-crontask adds cron to Django tasks; 2.3.0 needs Python >=3.14, last release found that allows 3.13 is 2.0.1 (classifier 6.0 only) — [PyPI](https://pypi.org/project/django-crontask/)
- Procrastinate: periodic cron with optional seconds field — [cron](https://procrastinate.readthedocs.io/en/stable/howto/advanced/cron.html); retries persisted in the database — [retry](https://procrastinate.readthedocs.io/en/stable/howto/advanced/retry.html)
- Procrastinate on Windows works, but no graceful shutdown, no automated tests; docs say Windows should be development only — [Windows](https://procrastinate.readthedocs.io/en/stable/howto/basics/windows.html)
- Its Django connector uses the Django database connection — [source](https://github.com/procrastinate-org/procrastinate/blob/main/procrastinate/contrib/django/django_connector.py)
- django-q2: Django ORM broker and schedules; cron type needs croniter — [PyPI](https://pypi.org/project/django-q2/), [schedules](https://django-q2.readthedocs.io/en/master/schedules.html)
- Huey 3.5.5: Redis, Postgres, SQLite, file or memory storage, periodic tasks — [PyPI](https://pypi.org/project/huey/); no multiprocess workers on Windows — [consumer docs](https://github.com/coleifer/huey/blob/master/docs/consumer.rst)
- Celery 5.7.0 (BSD) — [PyPI](https://pypi.org/project/celery/); django-celery-beat 2.9.0 pins `Django<6.1` — [PyPI](https://pypi.org/project/django-celery-beat/)
- Dramatiq 2.2.1 (LGPLv3+); django-dramatiq 0.15.0 classifiers to 5.1; periodiq 0.14.0 adds periodic — [dramatiq](https://pypi.org/project/dramatiq/), [django-dramatiq](https://pypi.org/project/django-dramatiq/), [periodiq](https://pypi.org/project/periodiq/)

### Inferences
- Because Procrastinate defers over Django's connection, deferring inside `transaction.atomic()` should commit the job with the business row, giving outbox semantics. Keep the delivery table as the audit record.
- Celery and Dramatiq need a broker (normally Redis/RabbitMQ), which is more infrastructure, and Redis has no native Windows build.
- django-q2 on Windows was not confirmed from a source; verify by running `qcluster` locally.

### Gaps
- No psql or Docker was found on this machine, so a local PostgreSQL has to be installed or a hosted one used before Procrastinate or the Liquibase setup can run.

## Webhooks: Svix, Standard Webhooks, Django options

### Takeaway
Adopt the Standard Webhooks signature format; do not run a Svix server for this.

### Cited Findings
- svix-server: MIT, needs PostgreSQL, Redis optional; blocks internal IPs by default with `whitelist_subnets` to allow; deploy by Docker — [GitHub](https://github.com/svix/svix-webhooks)
- svix SDK 2.11.2 MIT — [PyPI](https://pypi.org/project/svix/)
- django-webhooks on PyPI is only 0.0.1a1 — [PyPI](https://pypi.org/project/django-webhooks/)
- advocate (SSRF-safe requests) last released 2020-07-14 — [PyPI](https://pypi.org/project/advocate/)

### Inferences
- Svix adds a separate service, only worthwhile if customers need a delivery portal. Keep the SSRF guard: resolve and check all IPs, connect to the checked IP, refuse redirects.

### Gaps
- No maintained Django 6.1 outbox-webhook package was found; the search was not exhaustive.

## Throttles, shared cache

### Takeaway
Keep DRF throttles and point them at a shared cache.

### Cited Findings
- Throttles use Django's cache (default LocMemCache) and can admit extra requests under concurrency; `NUM_PROXIES` controls client IP detection — [DRF](https://www.django-rest-framework.org/api-guide/throttling/)
- django-redis 7.0.0 classifiers reach 6.0 only — [PyPI](https://pypi.org/project/django-redis/)

### Inferences
- The project's requirements already include channels-redis with `REDIS_URL` for multi-worker. Use Django's built-in `RedisCache` when `REDIS_URL` is set, else `DatabaseCache`. The cache table from `createcachetable --dry-run` then goes into Liquibase.

### Gaps
- None material.

## Liquibase: version, licence, formats, running it

### Takeaway
Current is 5.0.5 (2026-12-09), FSL-1.1-ALv2, Java 17+, and no bundled JDBC drivers. Run the official CLI (or Docker image), not the pip or npm wrappers.

### Cited Findings
- Latest release v5.0.5, 2026-12-09 — [GitHub releases](https://github.com/liquibase/liquibase/releases)
- From 5.0, Community is under the Functional Source License (converts to Apache 2.0 after two years); not OSI open source; restricts competing commercial use — [release notes](https://docs.liquibase.com/community/release-notes/5-0), [blog](https://www.liquibase.com/blog/liquibase-community-for-the-future-fsl)
- 5.0 ships without drivers/extensions; `liquibase lpm` installs them; Java 17 minimum — [release notes](https://docs.liquibase.com/community/release-notes/5-0)
- Tested on Java 17 and 21; the installer includes Java; Windows supported — [requirements](https://docs.liquibase.com/community/get-started-5-0/system-requirements), [Windows install](https://docs.liquibase.com/community/get-started-5-0/install-liquibase-on-windows)
- Docker `liquibase/liquibase:<version>`; env `LIQUIBASE_COMMAND_URL/USERNAME/PASSWORD/CHANGELOG_FILE`; mount at `/liquibase/changelog`; add driver with `RUN lpm add postgresql --global` — [Docker README](https://github.com/liquibase/docker)
- pyliquibase 3.1.0 (Apache-2.0) needs Java via JPype and downloads Liquibase **4.21.1** by default — [PyPI](https://pypi.org/project/pyliquibase/)
- npm `liquibase` latest is 4.28.1 from 2024-06-20 (MIT wrapper) — [npm](https://www.npmjs.com/package/liquibase)
- Formatted SQL: `--liquibase formatted sql`, `--changeset author:id`, `context:`, `runInTransaction:`, `splitStatements:`, `--rollback`, `--preconditions ... --precondition-sql-check` — [SQL format](https://docs.liquibase.com/concepts/changelogs/sql-format.html)
- `MARK_RAN` skips and records a changeset; `dbms` and `runningAs` preconditions are not available in formatted SQL — [preconditions](https://docs.liquibase.com/concepts/changelogs/preconditions.html)
- `rollback` (to tag), `rollback-count`, `future-rollback-sql` — [rollback](https://docs.liquibase.com/workflows/liquibase-community/using-rollback.html)
- `changelog-sync` marks undeployed changesets as executed without running them; used for existing databases — [changelog-sync](https://docs.liquibase.com/commands/utility/changelog-sync.html)

### Inferences
- Formatted SQL over YAML: Django emits SQL (`sqlmigrate`), and Procrastinate ships SQL. YAML is useful only for the root include file. Raw SQL needs a hand-written `--rollback` on each changeset.
- This machine has Java 21.0.7 and no Liquibase or Docker; the Windows zip or installer is the direct route.

### Gaps
- Behaviour of contexts when `--contexts` is omitted, and `generate-changelog` output details, were not checked against docs.

## How does Liquibase own the schema with Django?

### Takeaway
Set every installed app's `MIGRATION_MODULES` entry to `None`, apply schema with `liquibase update`, then run plain `manage.py migrate` (never `--run-syncdb`) so `post_migrate` creates content types and permissions.

### Cited Findings
- A `None` value makes Django treat the app as having no migrations; `--run-syncdb` would create tables for such apps — [Django ticket 27137](https://code.djangoproject.com/ticket/27137). Assign `None` per app; catch-all dict tricks broke on 5.1 — [ticket 35711](https://code.djangoproject.com/ticket/35711)
- In 6.1.4, `migrate` calls `sync_apps` only with `--run-syncdb`, and always calls `emit_post_migrate_signal` afterwards — [migrate.py](https://github.com/django/django/blob/6.1.4/django/core/management/commands/migrate.py)
- With an empty plan and no `django_migrations` table, the executor returns without creating it — [executor.py](https://github.com/django/django/blob/6.1.4/django/db/migrations/executor.py)
- `create_contenttypes` bulk-creates only missing rows — [source](https://github.com/django/django/blob/6.1.4/django/contrib/contenttypes/management/__init__.py)
- Procrastinate's Django app normally installs its schema through Django migrations — [migrations](https://procrastinate.readthedocs.io/en/stable/howto/django/migrations.html); it also ships plain SQL migrations, and `procrastinate schema` has `--read` and `--migrations-path` — [production migrations](https://procrastinate.readthedocs.io/en/stable/howto/production/migrations.html)

### Inferences (recommended setup; not executed)

Layout:
```
backend/db/
  liquibase.properties
  changelog/db.changelog-master.yaml
  changelog/0001-baseline.postgresql.sql      # django contrib + project apps
  changelog/0002-procrastinate.postgresql.sql # output of `procrastinate schema --read`
  changelog/0003-....sql                      # one file per later change
```

```yaml
# db.changelog-master.yaml
databaseChangeLog:
  - include: {file: 0001-baseline.postgresql.sql, relativeToChangelogFile: true}
  - include: {file: 0002-procrastinate.postgresql.sql, relativeToChangelogFile: true}
```

```properties
# liquibase.properties (credentials come from LIQUIBASE_COMMAND_* environment variables)
changeLogFile=db.changelog-master.yaml
searchPath=changelog
```

```sql
--liquibase formatted sql
--changeset backend:0003-example splitStatements:true
ALTER TABLE core_interview ADD COLUMN example text NULL;
--rollback ALTER TABLE core_interview DROP COLUMN example;
```
Use `splitStatements:false` for the Procrastinate file, which defines functions.

```python
# settings.py
if os.getenv("DJANGO_AUTHOR_MIGRATIONS") != "1":
    MIGRATION_MODULES = {a.rsplit(".", 1)[-1]: None for a in INSTALLED_APPS}
```
(Check that each key equals the app label.) `managed=False` is not needed with this, and could not be applied to contrib models without forking them.

Commands (PowerShell):
```powershell
liquibase lpm add postgresql --global
$env:LIQUIBASE_COMMAND_URL="jdbc:postgresql://localhost:5432/appdb"
$env:LIQUIBASE_COMMAND_USERNAME="..."; $env:LIQUIBASE_COMMAND_PASSWORD="..."
liquibase validate; liquibase update-sql; liquibase update
python manage.py migrate          # post_migrate: content types + permissions only
```
Docker: build `FROM liquibase/liquibase:5.0.5` with `RUN lpm add postgresql --global`.

Baseline: with migrations enabled, migrate an empty scratch PostgreSQL database, then export its schema (`liquibase generate-changelog` to a `.postgresql.sql` file, or `sqlmigrate` for each migration in plan order). Review it: exclude `django_migrations`; `sqlmigrate` omits `RunPython` data steps, so port any as SQL.

Adoption:
- New database: `liquibase update`, then `migrate`.
- Existing database already on the latest Django migrations: back up, run `showmigrations` to confirm nothing is pending, then `liquibase changelog-sync` once (baseline only, before adding newer files), then `liquibase tag baseline`. The old `django_migrations` table can stay.
- Guard the baseline with `--preconditions onFail:MARK_RAN --precondition-sql-check` if automatic adoption is preferred.

Later changes: set `DJANGO_AUTHOR_MIGRATIONS=1`, run `makemigrations` and `sqlmigrate`, paste the SQL into a new changeset. Do the same after Django or package upgrades that add contrib or third-party migrations; this is the main maintenance risk.

Contrib tables (auth, contenttypes, sessions, admin) live in the baseline. SQLite is best dropped for this setup, since the SQL is PostgreSQL-specific.

### Gaps
- No authoritative source describing the full Django + Liquibase pattern was found; the setup is derived from Django source and Liquibase docs and needs a live run.
