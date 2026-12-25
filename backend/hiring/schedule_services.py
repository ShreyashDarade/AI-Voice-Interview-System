"""Interviews at a fixed time: when the door opens, when the interview may start, and when it is too late."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone as utc
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from django.utils import timezone

DOOR_MINUTES = 15                 # camera check and consent are possible this long before the start


def door_opens(starts_at: datetime) -> datetime:
    return starts_at - timedelta(minutes=DOOR_MINUTES)


def closes(starts_at: datetime, late_minutes: int) -> datetime:
    return starts_at + timedelta(minutes=late_minutes)


def zone(name: str):
    try:
        return ZoneInfo(name) if name else utc.utc
    except (ZoneInfoNotFoundError, ValueError):
        return utc.utc


def spoken(starts_at: datetime, tz: str) -> str:
    """"Monday 4 January 2027, 15:30 (Asia/Kolkata)" for e-mails and messages."""
    local = starts_at.astimezone(zone(tz))
    return f'{local:%A} {local.day} {local:%B %Y, %H:%M} ({tz or "UTC"})'


def _text(v: str) -> str:
    return v.replace('\\', '\\\\').replace(';', r'\;').replace(',', r'\,').replace('\r', '').replace('\n', r'\n')


def calendar_file(*, uid: str, title: str, starts_at: datetime, minutes: int, description: str) -> bytes:
    """An iCalendar event with a reminder 15 minutes before."""
    stamp = lambda d: d.astimezone(utc.utc).strftime('%Y%m%dT%H%M%SZ')        # noqa: E731
    lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//AI Voice Interview//EN', 'METHOD:PUBLISH', 'BEGIN:VEVENT', f'UID:{uid}', f'DTSTAMP:{stamp(timezone.now())}',
             f'DTSTART:{stamp(starts_at)}', f'DTEND:{stamp(starts_at + timedelta(minutes=minutes))}', f'SUMMARY:{_text(title)}', f'DESCRIPTION:{_text(description)}',
             'BEGIN:VALARM', 'ACTION:DISPLAY', f'DESCRIPTION:{_text(title)}', 'TRIGGER:-PT15M', 'END:VALARM', 'END:VEVENT', 'END:VCALENDAR']
    folded = []
    for line in lines:                                      # at most 75 bytes a line, continued with a space
        raw = line.encode()
        while len(raw) > 74:
            cut = 74
            while raw[cut] & 0xC0 == 0x80:
                cut -= 1
            folded.append(raw[:cut])
            raw = b' ' + raw[cut:]
        folded.append(raw)
    return b'\r\n'.join(folded) + b'\r\n'
