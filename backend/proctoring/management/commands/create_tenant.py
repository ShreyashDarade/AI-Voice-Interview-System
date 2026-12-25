import getpass
import os

from django.utils import timezone
from django.core.management.base import BaseCommand, CommandError

from accounts.encryption import encrypt
from accounts.models import AiKey
from llm.providers import PROVIDERS, InvalidKey, ProviderUnreachable, check_key
from proctoring import webhooks
from proctoring.framework.policy import PRESETS
from proctoring.models import Tenant


class Command(BaseCommand):
    help = 'Create an organisation for API-only use and print its API key (shown once).'

    def add_arguments(self, p):
        p.add_argument('name')
        p.add_argument('--policy', default='standard', choices=sorted(PRESETS))
        p.add_argument('--webhook-url', default='')
        for provider in PROVIDERS:
            p.add_argument(f'--{provider}-key', action='store_true',
                           help=f'add a {provider} API key; interviews need at least one with a voice model. It is asked for, or read from NEW_{provider.upper()}_KEY')

    def handle(self, *a, name, policy, webhook_url, **o):
        if webhook_url:
            try:
                webhooks.resolve_public(webhook_url)
            except webhooks.UnsafeUrl as exc:
                raise CommandError(str(exc))
        models = {}
        for provider in PROVIDERS:
            if o.get(f'{provider}_key'):
                # not as an argument: other accounts on this computer can read the arguments of every program
                secret = os.getenv(f'NEW_{provider.upper()}_KEY') or getpass.getpass(f'{provider} API key: ')
                try:
                    models[provider] = (secret, check_key(provider, secret))
                except (InvalidKey, ProviderUnreachable) as exc:
                    raise CommandError(f'{provider}: {exc}')
        t, key = Tenant.create_with_key(name, default_policy=policy, webhook_url=webhook_url)
        for provider, (secret, found) in models.items():
            AiKey.objects.create(tenant=t, provider=provider, key_encrypted=encrypt(secret, t.pk, f'ai:{provider}'), ends_with=secret[-4:], models=found, checked_at=timezone.now())
            self.stdout.write(f'{provider}: {len(found)} usable models')
        self.stdout.write(f'tenant   {t.id}\napi key  {key}\nwebhook secret  {t.webhook_secret}')
