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
    """A person can have two spaces: one hiring team and one of their own to practise in."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='memberships', db_index=False)
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='memberships')
    role = models.CharField(max_length=12, choices=Role.choices, default=Role.RECRUITER)
    kind = models.CharField(max_length=8)                          # copy of tenant.kind, so that the database allows one of each
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'kind'], name='membership_user_kind_uniq')]

    def save(self, *args, **kwargs):
        self.kind = self.tenant.kind
        super().save(*args, **kwargs)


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
    checked_at = models.DateTimeField()
    rejected_at = models.DateTimeField(null=True, blank=True)      # the provider refused it; not used until checked again
    last_used_at = models.DateTimeField(null=True, blank=True)
    models = models.JSONField(default=list)          # see llm.providers.check_key; last, because it hides the module

    class Meta:
        constraints = [_one_key_per_provider]


class AiChoice(models.Model):
    """Which model does what ("provider:model"). Blank follows the suggestion."""
    tenant = models.OneToOneField('proctoring.Tenant', primary_key=True, on_delete=models.CASCADE, related_name='ai_choice')
    voice_model = models.CharField(max_length=120, blank=True)
    scoring_model = models.CharField(max_length=120, blank=True)
    drafting_model = models.CharField(max_length=120, blank=True)
    daily_interview_minutes = models.PositiveIntegerField(null=True, blank=True)       # protects the owner's bill


class AiUsage(models.Model):
    """One row per day, provider and purpose. Counts only, never content."""
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='ai_usage', db_index=False)
    day = models.DateField()
    provider = models.CharField(max_length=20)
    purpose = models.CharField(max_length=12)
    calls = models.PositiveIntegerField(default=0)
    input_tokens = models.PositiveBigIntegerField(default=0)
    output_tokens = models.PositiveBigIntegerField(default=0)
    seconds = models.PositiveIntegerField(default=0)               # of live voice

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'day', 'provider', 'purpose'], name='aiusage_tenant_day_uniq')]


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


class IdempotentRequest(models.Model):
    """What a request with an ``Idempotency-Key`` was answered, so that sending it again does not do it again (api/idempotency.py)."""
    tenant = models.ForeignKey('proctoring.Tenant', on_delete=models.CASCADE, related_name='+', db_index=False)
    key = models.CharField(max_length=128)
    fingerprint = models.CharField(max_length=64)                  # of the request, so that a key is not used for two different ones
    status = models.PositiveSmallIntegerField(default=0)
    body = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['tenant', 'key'], name='idempotent_tenant_key_uniq')]
        indexes = [models.Index(fields=['created_at'], name='idempotent_created_idx')]
