from __future__ import annotations

from rest_framework import serializers

from .models import AtsCandidateLink, AtsJobLink


class JobImportSerializer(serializers.Serializer):
    external_job_id = serializers.RegexField(r'^[A-Za-z0-9_-]{1,64}$')


class CandidateImportSerializer(serializers.Serializer):
    stage_id = serializers.RegexField(r'^[A-Za-z0-9_-]{1,64}$')
    expires_in_days = serializers.IntegerField(min_value=1, max_value=60, default=7)
    send_email = serializers.BooleanField(default=True)
    auto_import = serializers.BooleanField(default=False)


class JobLinkSerializer(serializers.ModelSerializer):
    provider = serializers.CharField(source='connection.provider', read_only=True)
    job_title = serializers.CharField(source='job.title', read_only=True)
    job_status = serializers.CharField(source='job.status', read_only=True)

    class Meta:
        model = AtsJobLink
        fields = ['id', 'provider', 'job', 'job_title', 'job_status', 'external_job_id', 'external_job_title', 'stage_id',
                  'stage_name', 'invite_days', 'send_email', 'auto_import', 'import_status', 'import_summary', 'imported_at',
                  'created_at']


class CandidateLinkSerializer(serializers.ModelSerializer):
    provider = serializers.CharField(source='job_link.connection.provider', read_only=True)
    candidate_name = serializers.CharField(source='invite.candidate_name', read_only=True)
    candidate_email = serializers.CharField(source='invite.candidate_email', read_only=True)
    interview = serializers.UUIDField(source='invite.interview_id', read_only=True, allow_null=True)

    class Meta:
        model = AtsCandidateLink
        fields = ['id', 'provider', 'job_link', 'invite', 'interview', 'candidate_name', 'candidate_email',
                  'external_application_id', 'external_candidate_id', 'push_status', 'push_error', 'pushed_at', 'created_at']
