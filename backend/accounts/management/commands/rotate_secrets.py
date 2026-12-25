"""Re-encrypt every stored key with the current master key. Safe to run again and while the application is running."""
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from accounts.encryption import UnreadableSecret, decrypt, encrypt, is_current
from accounts.models import AiKey
from integrations.models import AtsConnection


class Command(BaseCommand):
    help = __doc__

    def add_arguments(self, p):
        p.add_argument('--check', action='store_true', help='only count what still uses an old key; exit code 1 if anything does')

    def handle(self, *args, check=False, **_):
        done = old = lost = 0
        for model, field, purpose in ((AiKey, 'key_encrypted', 'ai'), (AtsConnection, 'credentials', 'ats')):
            for pk in model.objects.exclude(**{field: ''}).values_list('pk', flat=True):
                with transaction.atomic():
                    row = model.objects.select_for_update().get(pk=pk)
                    token, use = getattr(row, field), f'{purpose}:{row.provider}'
                    if not token or is_current(token):
                        continue
                    old += 1
                    if check:
                        continue
                    try:
                        value = decrypt(token, row.tenant_id, use)
                    except UnreadableSecret:
                        lost += 1
                        continue
                    model.objects.filter(pk=pk).update(**{field: encrypt(value, row.tenant_id, use)})
                    done += 1
        self.stdout.write(f'{old} on an old key, {done} re-encrypted, {lost} unreadable')
        if lost or (check and old):
            raise CommandError('Some stored keys do not use the current master key.')
