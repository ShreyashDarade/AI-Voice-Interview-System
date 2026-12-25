"""Put the app on the internet from this computer, through a free Cloudflare tunnel.

    python deploy/publish.py                 build, start everything, print the public address; Ctrl+C stops it
    python deploy/publish.py --no-build      use the web app that is already in frontend/dist
    python deploy/publish.py --local         a rehearsal without the tunnel, on http://localhost:8080

    visitor -> Cloudflare (HTTPS) -> cloudflared -> Caddy (127.0.0.1:8080) -> two API processes -> PostgreSQL
                                                                three job workers, a database dump and a file copy an hour

Needs backend/.env, `caddy` and `cloudflared` (on PATH, or in CADDY and CLOUDFLARED), and the Python environment of the backend.
Nothing listens on the network: every port is on 127.0.0.1, and only the tunnel leads there.

The free address changes with every start, so invitation links stop working when this program is stopped. For an address that
stays, create a tunnel for your own domain in the Cloudflare dashboard and set TUNNEL_TOKEN and PUBLIC_URL.
"""
from __future__ import annotations

import argparse
import ctypes
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BACKEND, WEB = ROOT / 'backend', ROOT / 'frontend'
HOME = Path(os.getenv('PUBLISH_HOME') or Path(os.getenv('LOCALAPPDATA') or Path.home() / '.local/share') / 'ai-voice-interview/publish')
LOGS, BACKUPS = HOME / 'logs', HOME / 'backups'
PORT, API = int(os.getenv('WEB_PORT', '8080')), [int(p) for p in os.getenv('API_PORTS', '8011,8012').split(',')]
DUMP_EVERY_S, KEEP_DAYS = 3600, 7
QUICK = re.compile(r'https://[a-z0-9]+(?:-[a-z0-9]+)+\.trycloudflare\.com')
#: keys of the person at this computer have no business inside the server
NOT_OURS = ('ANTHROPIC_', 'OPENAI_', 'GEMINI_', 'GOOGLE_API', 'AWS_SECRET', 'GITHUB_TOKEN', 'CLAUDE')


def say(text: str) -> None:
    print(f'{datetime.now():%H:%M:%S}  {text}', flush=True)


def tool(name: str) -> str:
    found = os.getenv(name.upper()) or shutil.which(name)
    if not found:
        sys.exit(f'{name} was not found. Install it, or name its path in {name.upper()}.')
    return found


def die_together() -> None:
    """Windows keeps child processes alive when their parent is killed. A job object ends them with it."""
    if os.name != 'nt':
        return
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [('a', ctypes.c_int64), ('b', ctypes.c_int64), ('flags', wintypes.DWORD), ('c', ctypes.c_size_t), ('d', ctypes.c_size_t),
                    ('e', wintypes.DWORD), ('f', ctypes.c_size_t), ('g', wintypes.DWORD), ('h', wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [('basic', Basic), ('io', ctypes.c_uint64 * 6), ('m', ctypes.c_size_t * 4)]

    k = ctypes.WinDLL('kernel32', use_last_error=True)
    k.CreateJobObjectW.restype = k.GetCurrentProcess.restype = wintypes.HANDLE
    k.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    info = Extended()
    info.basic.flags = 0x2000                       # kill on close; the handle stays open as long as this process lives
    job = k.CreateJobObjectW(None, None)
    if not (k.SetInformationJobObject(job, 9, ctypes.byref(info), ctypes.sizeof(info)) and k.AssignProcessToJobObject(job, k.GetCurrentProcess())):
        say('warning: programs started here may outlive this window')
    k.SetThreadExecutionState(0x80000001)           # the computer does not go to sleep while the site is up


class Service:
    """One program that is started again when it ends."""

    def __init__(self, name: str, cmd: list, cwd: Path, env: dict):
        self.name, self.cmd, self.cwd, self.env = name, [str(c) for c in cmd], cwd, env
        self.process: subprocess.Popen | None = None
        self.started, self.wait = 0.0, 1

    @property
    def log(self) -> Path:
        return LOGS / f'{self.name}.log'

    def start(self) -> None:
        if self.log.exists() and self.log.stat().st_size > 20_000_000:
            self.log.replace(self.log.with_suffix('.old.log'))
        with self.log.open('ab') as out:
            self.process = subprocess.Popen(self.cmd, cwd=self.cwd, env=self.env, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT)
        self.started = time.monotonic()

    def ended(self) -> bool:
        return self.process is not None and self.process.poll() is not None

    def look_after(self) -> None:
        if not self.ended():
            if time.monotonic() - self.started > 120:
                self.wait = 1
            return
        if time.monotonic() - self.started < self.wait:
            return
        say(f'{self.name} ended with code {self.process.returncode}; starting it again (log: {self.log})')
        self.wait = min(self.wait * 2, 60)
        self.start()

    def stop(self) -> None:
        if self.process and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(15)
            except subprocess.TimeoutExpired:
                self.process.kill()


def answers(url: str, timeout: float = 5) -> bool:
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'publish-check'}), timeout=timeout) as r:
            return r.status == 200
    except OSError:
        return False


def wait_for(what: str, ok, seconds: int, *services: Service):
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if value := ok():
            return value
        for s in services:
            if s.ended():
                sys.exit(f'{s.name} could not start. The reason is in {s.log}')
        time.sleep(0.5)
    sys.exit(f'{what} did not answer within {seconds} s. Logs: {LOGS}')


def run(cmd: list, cwd: Path, env: dict | None = None) -> None:
    if subprocess.run([str(c) for c in cmd], cwd=cwd, env=env, shell=False).returncode:
        sys.exit(f'This step failed: {" ".join(map(str, cmd))}')


def setting(name: str) -> str:
    """As the server reads it: the environment first, then backend/.env."""
    from dotenv import dotenv_values
    return os.getenv(name) or dotenv_values(BACKEND / '.env').get(name) or ''


def copy_media() -> None:
    """
    Recordings, stills and resumes, next to the dumps; only what is new is copied. A file deleted at the source is set
    aside and removed after the same days as the dumps, so that an erased person does not live on in a backup.
    """
    if setting('S3_BUCKET'):
        return                                   # the bucket needs its own versioning
    media = BACKEND / (setting('MEDIA_ROOT') or 'media')         # an absolute MEDIA_ROOT replaces BACKEND
    if not media.is_dir():
        return say(f'warning: {media} is not there, so files are NOT backed up')
    copy, gone = BACKUPS / 'media', BACKUPS / 'media-deleted'
    failed = 0
    for source in media.rglob('*'):
        target = copy / source.relative_to(media)
        try:
            # a size that differs: the file was still being written last time
            if not source.is_file() or target.is_file() and target.stat().st_size == source.stat().st_size:
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            part = target.with_name(target.name + '.part')
            shutil.copyfile(source, part)
            part.replace(target)
        except OSError:
            failed += 1
    for kept in list(copy.rglob('*')):
        name = kept.relative_to(copy)
        if kept.is_file() and kept.suffix != '.part' and not (media / name).is_file():
            try:
                (gone / name).parent.mkdir(parents=True, exist_ok=True)
                kept.replace(gone / name)
                os.utime(gone / name)            # the days start now
            except OSError:
                failed += 1
    for old in list(gone.rglob('*')):
        try:
            if old.is_file() and time.time() - old.stat().st_mtime > KEEP_DAYS * 86400:
                old.unlink()
        except OSError:                          # held open by another program: next hour. It must not end the site.
            failed += 1
    if failed:
        say(f'warning: {failed} files could not be backed up')


def dump(env: dict) -> None:
    """An hourly dump, kept for 7 days (RPO 1 h). Copy the folder to another computer as well."""
    url = setting('DATABASE_URL')
    pg = Path(os.getenv('PG_BIN', '')) / 'pg_dump' if os.getenv('PG_BIN') else shutil.which('pg_dump')
    if not pg:
        say('warning: no pg_dump found (set PG_BIN), so the database is NOT backed up')
        return
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / f'interview-{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}.dump'
    part = target.with_suffix('.part')
    import dj_database_url
    db = dj_database_url.parse(url)
    done = subprocess.run([str(pg), '-h', db['HOST'], '-p', str(db['PORT'] or 5432), '-U', db['USER'], '-Fc', '-f', str(part), db['NAME']],
                          env={**env, 'PGPASSWORD': db['PASSWORD']}, capture_output=True, text=True)
    if done.returncode:
        part.unlink(missing_ok=True)
        return say(f'warning: the backup failed: {done.stderr.strip()[-300:]}')
    part.replace(target)
    for old in BACKUPS.glob('interview-*.dump'):
        if time.time() - old.stat().st_mtime > KEEP_DAYS * 86400:
            old.unlink()


def main() -> None:
    args = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    args.add_argument('--no-build', action='store_true', help='use the web app that is already built')
    args.add_argument('--local', action='store_true', help='everything except the tunnel')
    opt = args.parse_args()
    caddy, cloudflared = tool('caddy'), None if opt.local else tool('cloudflared')
    if not (BACKEND / '.env').exists():
        sys.exit('backend/.env is missing. See .env.example.')
    LOGS.mkdir(parents=True, exist_ok=True)
    die_together()
    if not opt.no_build:
        say('building the web app')
        run([tool('npm'), 'run', 'build'], WEB)
    if not (WEB / 'dist/index.html').exists():
        sys.exit('frontend/dist is missing. Run without --no-build.')

    clean = {k: v for k, v in os.environ.items() if not k.upper().startswith(NOT_OURS) and k != 'TUNNEL_TOKEN'}
    token, fixed = os.getenv('TUNNEL_TOKEN'), os.getenv('PUBLIC_URL', '').rstrip('/')
    if token and not fixed.startswith('https://'):
        sys.exit('PUBLIC_URL must name the https address of the tunnel.')
    (LOGS / 'tunnel.log').unlink(missing_ok=True)                 # it would still name an earlier address
    tunnel = Service('tunnel', [cloudflared, 'tunnel', '--no-autoupdate', *(['run'] if token else ['--url', f'http://127.0.0.1:{PORT}'])], ROOT,
                     {**clean, **({'TUNNEL_TOKEN': token} if token else {})})
    if not opt.local:
        tunnel.start()

    def address():
        found = QUICK.findall(tunnel.log.read_text(encoding='utf-8', errors='ignore'))
        return next((u for u in found if '//api.' not in u), None)
    url = f'http://localhost:{PORT}' if opt.local else fixed if token else wait_for('Cloudflare', address, 60, tunnel)
    host = url.split('//')[1].split(':')[0]

    env = {**clean, 'DEBUG': 'false', 'ENVIRONMENT': 'production', 'APP_BASE_URL': url, 'CORS_ALLOWED_ORIGINS': url, 'ALLOWED_HOSTS': f'{host},127.0.0.1',
           'TRUST_PROXY_SSL_HEADER': 'true', 'SECURE_SSL_REDIRECT': str(not opt.local).lower(), 'NUM_PROXIES': '1', 'PYTHONUNBUFFERED': '1',
           'MAX_CONCURRENT_INTERVIEWS': os.getenv('MAX_CONCURRENT_INTERVIEWS') or str(max(1, (os.cpu_count() or 4) // 2 // len(API)))}
    py = sys.executable
    say('bringing the database up to date')
    run([py, 'manage.py', 'liquibase', 'update'], BACKEND, env)
    # -v 0: Daphne's own log would contain candidates' links
    apis = [Service(f'api-{p}', [py, '-m', 'daphne', '-v', '0', '-b', '127.0.0.1', '-p', p, 'config.asgi:application'], BACKEND, env) for p in API]
    # Slow webhook receivers and slow models each have a worker they cannot take from the 10 s sweep. Every queue named in
    # the code must be listed. Finished jobs are deleted: their arguments carry invitation links (encrypted).
    workers = [Service(name, [py, 'manage.py', 'procrastinate', 'worker', '--queues', queues, '--concurrency', n, '--delete-jobs', 'successful'], BACKEND, env)
               for name, queues, n in (('worker', 'default,ai,maintenance', 8), ('worker-webhooks', 'webhooks', 4), ('worker-realtime', 'realtime', 2))]
    web = Service('caddy', [caddy, 'run', '--config', ROOT / 'deploy/Caddyfile', '--adapter', 'caddyfile'], ROOT, {
        **clean, 'WEB_PORT': str(PORT), 'WEB_ROOT': str(WEB / 'dist'), 'LOG_DIR': str(LOGS), 'API_1': f'127.0.0.1:{API[0]}', 'API_2': f'127.0.0.1:{API[-1]}'})
    services = [*apis, *workers, web]
    try:
        for s in services:
            s.start()
        for p in API:
            wait_for(f'The API on port {p}', lambda p=p: answers(f'http://127.0.0.1:{p}/api/health/ready/'), 300, *services)
        wait_for('The web server', lambda: answers(f'http://127.0.0.1:{PORT}/'), 20, web)
        (HOME / 'state.json').write_text(json.dumps({'url': url, 'since': datetime.now().isoformat(timespec='seconds'), 'pid': os.getpid(),
                                                     'pids': {s.name: s.process.pid for s in [tunnel, *services] if s.process}}, indent=1))
        say(f'the site is up:  {url}')
        next_dump = next_look = 0.0
        while True:
            for s in services:
                s.look_after()
            if tunnel.ended():
                if not token:
                    sys.exit('The tunnel ended. A new one has a new address: start this program again.')
                tunnel.look_after()
            if time.monotonic() >= next_dump:
                next_dump = time.monotonic() + DUMP_EVERY_S
                dump(clean)
                copy_media()
            if time.monotonic() >= next_look:
                next_look = time.monotonic() + 300
                if not answers(f'{url}/api/health/ready/', 15):
                    say('warning: the public address does not answer from here')
            time.sleep(1)
    except KeyboardInterrupt:
        say('stopping')
    finally:
        for s in [tunnel, web, *apis, *workers]:
            s.stop()
        (HOME / 'state.json').unlink(missing_ok=True)


if __name__ == '__main__':
    main()
