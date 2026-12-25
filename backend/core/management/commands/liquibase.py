import os
import shutil
import subprocess

from django.conf import settings
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = ('Run Liquibase against DATABASE_URL, e.g. "liquibase update", "liquibase status", "liquibase update-sql", '
            '"liquibase rollback-count 1". Needs Liquibase 5 with the PostgreSQL driver on PATH, or LIQUIBASE_CMD.')
    requires_system_checks = []

    def add_arguments(self, p):
        p.add_argument('args', nargs='+', metavar='command')

    def handle(self, *args, **o):
        exe = shutil.which(os.getenv('LIQUIBASE_CMD') or 'liquibase')
        if not exe:
            raise CommandError('Liquibase was not found. Install it (docs/OPERATIONS.md) or set LIQUIBASE_CMD.')
        db = settings.DATABASES['default']
        hosts, ports = db['HOST'].split(','), str(db['PORT'] or 5432).split(',')
        nodes = ','.join(f'{h}:{p}' for h, p in zip(hosts, ports * len(hosts) if len(ports) == 1 else ports))
        env = {**{k: v for k, v in os.environ.items() if k != 'LIQUIBASE_CMD'},
               'LIQUIBASE_COMMAND_URL': f"jdbc:postgresql://{nodes}/{db['NAME']}?targetServerType=primary",
               'LIQUIBASE_COMMAND_USERNAME': db['USER'], 'LIQUIBASE_COMMAND_PASSWORD': db['PASSWORD'],
               'LIQUIBASE_COMMAND_CHANGELOG_FILE': 'root.yaml', 'LIQUIBASE_SEARCH_PATH': str(settings.BASE_DIR / 'db' / 'changelog'),
               'LIQUIBASE_SHOW_BANNER': 'false', 'LIQUIBASE_ANALYTICS_ENABLED': 'false'}
        if os.name == 'nt':        # liquibase.bat calls Windows' find.exe, which Unix tools on PATH would shadow
            env['PATH'] = os.path.join(os.environ['SYSTEMROOT'], 'System32') + os.pathsep + env['PATH']
        if subprocess.run([exe, *args], env=env).returncode:
            raise CommandError(f"liquibase {' '.join(args)} failed")
        if args[0] == 'update':
            call_command('migrate', interactive=False, verbosity=0)      # content types and permissions only
            call_command('schema_check')
