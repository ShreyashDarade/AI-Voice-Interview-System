"""Tell the socket that owns a session about a change made elsewhere (REST call, job, another process).

The message is a latency optimisation. Sockets also poll the database every few seconds, so a deployment without
Redis, or a dropped message, only means the candidate finds out a little later.
"""
from __future__ import annotations

import logging

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.db import transaction

logger = logging.getLogger(__name__)


def group(session_id) -> str:
    return f'proctor.{session_id}'


def push(session_id, event: str, **data) -> None:
    def send():
        try:
            async_to_sync(get_channel_layer().group_send)(group(session_id), {'type': 'session.changed', 'event': event, **data})
        except Exception:          # noqa: BLE001 - the poll covers for it
            logger.warning('live push failed', exc_info=True)
    transaction.on_commit(send)
