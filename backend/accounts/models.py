"""Who may act for an organisation. The organisation itself is ``proctoring.Tenant`` (it also owns the API key)."""
from __future__ import annotations

import uuid

from django.conf import settings
from django.db import models


class Role(models.TextChoices):
    OWNER = 'owner', 'Owner'                 # everything, including API keys, webhooks and members
    RECRUITER = 'recruiter', 'Recruiter'     # jobs, invites, reviews
    REVIEWER = 'reviewer', 'Reviewer'        # read interviews and submit reviews


class Membership(models.Model):
    """A user belongs to exactly one organisation."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='membership')
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='memberships')
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.RECRUITER)
    created_at = models.DateTimeField(auto_now_add=True)


class MemberInvite(models.Model):
    """Single-use link that adds a signed-in user to an organisation. Only the token hash is stored."""
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='member_invites')
    email = models.EmailField()
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.RECRUITER)
    token_hash = models.CharField(max_length=64, unique=True)
    invited_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, on_delete=models.SET_NULL, related_name='+')
    expires_at = models.DateTimeField()
    accepted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)


_one_key_per_provider = models.UniqueConstraint(fields=['tenant', 'provider'], name='aikey_tenant_provider_uniq')


class AiKey(models.Model):
    """A provider key the organisation brought, with the models it could use when it was last checked."""
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='ai_keys')
    provider = models.CharField(max_length=20)
    key_encrypted = models.TextField()
    ends_with = models.CharField(max_length=4)
    checked_at = models.DateTimeField(auto_now=True)
    models = models.JSONField(default=list)          # see llm.providers.check_key; last, because it hides the module

    class Meta:
        constraints = [_one_key_per_provider]


class AiChoice(models.Model):
    """Which model does what ("provider:model"). Blank follows the suggestion."""
    tenant = models.OneToOneField('proctoring.Tenant', primary_key=True, on_delete=models.CASCADE, related_name='ai_choice')
    voice_model = models.CharField(max_length=120, blank=True)
    scoring_model = models.CharField(max_length=120, blank=True)
    drafting_model = models.CharField(max_length=120, blank=True)


class AuditLog(models.Model):
    """Append-only record of what people and API keys did (reviews, terminations, key rotation, erasure)."""
    id = models.BigAutoField(primary_key=True)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='audit_log')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    actor = models.CharField(max_length=254)              # e-mail address, or "api-key"
    action = models.CharField(max_length=60)
    object_type = models.CharField(max_length=40, blank=True)
    object_id = models.CharField(max_length=64, blank=True)
    details = models.JSONField(default=dict, blank=True)
    ip = models.GenericIPAddressField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['tenant', '-id'], name='audit_tenant_idx')]
