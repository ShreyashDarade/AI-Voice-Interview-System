"""
Password letters on a developer's computer that has no mail server.

A reset link opens the account, so this route exists only while DEBUG is on and no mail server is set (``settings.TEST_MAIL``),
and answers only programs on the same computer.
"""
from __future__ import annotations

import ipaddress
import re
from email import message_from_bytes, policy

from django.conf import settings
from rest_framework import serializers
from rest_framework.exceptions import NotFound
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

LINK = re.compile(r'https?://\S+/reset-password/\S+')


def _local(request) -> bool:
    hops = [request.META.get('REMOTE_ADDR', ''), *(h.strip() for h in request.META.get('HTTP_X_FORWARDED_FOR', '').split(',') if h.strip())]
    try:
        return all(ipaddress.ip_address(h).is_loopback for h in hops)
    except ValueError:
        return False


def reset_link(email: str) -> str | None:
    """The link in the newest reset letter to this address."""
    for f in sorted(settings.EMAIL_FILE_PATH.glob('*.log'), key=lambda p: p.stat().st_mtime, reverse=True)[:20]:
        letter = message_from_bytes(f.read_bytes(), policy=policy.default)
        if email.casefold() in str(letter['To'] or '').casefold().split(', '):
            body = letter.get_body(preferencelist=('plain',))
            if found := LINK.search(body.get_content() if body else ''):
                return found[0]
    return None


class TestMailView(APIView):
    authentication_classes = []
    permission_classes = [AllowAny]

    def get(self, request):
        if not _local(request):
            raise NotFound
        return Response({'link': reset_link(serializers.EmailField().run_validation(request.query_params.get('email')))})
