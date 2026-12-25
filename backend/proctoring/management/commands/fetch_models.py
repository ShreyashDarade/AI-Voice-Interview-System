from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from proctoring.vision import model_assets


class Command(BaseCommand):
    help = 'Download and checksum-verify the on-device vision and speech models (never committed to git).'
    requires_system_checks = []

    def add_arguments(self, p):
        p.add_argument('--force', action='store_true')

    def handle(self, *a, force=False, **o):
        failed = []
        for key, spec in model_assets.MODEL_SPECS.items():
            try:
                model_assets.fetch(settings.PROCTOR['MODEL_DIR'], key, force=force)
                self.stdout.write(f'ok   {spec.filename}  ({spec.purpose})')
            except Exception as exc:      # noqa: BLE001
                self.stderr.write(f'FAIL {spec.filename}: {exc}')
                failed.append(spec.filename)
        if failed:
            raise CommandError(f"Not installed: {', '.join(failed)}")
