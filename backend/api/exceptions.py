"""One error shape for the whole API: ``{"error": "<machine code>", "detail": "<text>", "fields": {...}?}``."""
from __future__ import annotations

import logging

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import InterfaceError, OperationalError
from django.http import Http404
from rest_framework import exceptions
from rest_framework.response import Response
from rest_framework.views import exception_handler

from proctoring.services import ProctorError

logger = logging.getLogger(__name__)


def _first(detail) -> str:
    while isinstance(detail, (list, dict)):
        detail = next(iter(detail.values() if isinstance(detail, dict) else detail), '')
    return str(detail)


def custom_exception_handler(exc, context):
    if isinstance(exc, ProctorError):
        return Response({'error': exc.code, 'detail': str(exc)}, status=exc.http_status)
    if isinstance(exc, DjangoValidationError):
        exc = exceptions.ValidationError(exc.messages)
    response = exception_handler(exc, context)
    if response is None:
        logger.exception('unhandled error in %s', type(context.get('view')).__name__, exc_info=exc)
        if isinstance(exc, (OperationalError, InterfaceError)):
            return Response({'error': 'database_unavailable', 'detail': 'Please try again in a moment.'}, status=503)
        return Response({'error': 'internal_error', 'detail': 'Something went wrong on our side.'}, status=500)
    if isinstance(exc, exceptions.ValidationError):
        fields = exc.detail if isinstance(exc.detail, dict) else None
        response.data = {'error': 'invalid', 'detail': _first(exc.detail), **({'fields': fields} if fields else {})}
    elif isinstance(exc, Http404):
        response.data = {'error': 'not_found', 'detail': 'Not found.'}
    elif isinstance(exc, exceptions.APIException):
        response.data = {'error': exc.get_codes() if isinstance(exc.get_codes(), str) else 'error', 'detail': _first(exc.detail)}
    return response
