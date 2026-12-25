"""Changing keys or access asks for the password again when the last sign-in is a while ago. A stolen session is then not enough."""
from __future__ import annotations

import time

from allauth.account.authentication import get_authentication_records
from django.conf import settings
from rest_framework.exceptions import APIException


class ConfirmPassword(APIException):
    """The web app answers this by asking for the password (``/_allauth/browser/v1/auth/reauthenticate``) and trying again."""
    status_code = 403
    default_code = 'confirm_password'
    default_detail = 'Enter your password again to change this.'


def require_recent_login(request) -> None:
    records = get_authentication_records(request._request, request.user)
    # signing up leaves no record of its own; afterwards every sign-in and password check does
    newest = max(r.get('at', 0) for r in records) if records else request.user.date_joined.timestamp()
    if time.time() - newest > settings.ACCOUNT_REAUTHENTICATION_TIMEOUT:
        raise ConfirmPassword
