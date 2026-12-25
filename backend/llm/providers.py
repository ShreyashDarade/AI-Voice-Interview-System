"""
AI providers, and which of their models a given key can really use.

``check_key`` lists the provider's models and then *calls* every candidate once with a one-word prompt (or opens a live
voice session). A model that refuses the key (no access, no quota, retired) is left out. One that is only overloaded at
that moment is kept and marked ``busy``.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import asdict, dataclass

import httpx

logger = logging.getLogger(__name__)
#: how providers say that the key itself is revoked, expired or reported as leaked (not that one model is out of reach)
#: only for what a provider itself says (a code, a status line), never for a whole error text: that can repeat what a stranger wrote
KEY_REFUSED = re.compile(r'API key (not valid|expired|not found)|API_KEY_INVALID|invalid_api_key|Incorrect API key|reported as leaked|invalid x-api-key', re.I)
PROBE_TIMEOUT_S = 20
PARALLEL = 10


class InvalidKey(ValueError):
    """The provider refused the key."""


class ProviderUnreachable(RuntimeError):
    pass


@dataclass(frozen=True)
class Provider:
    id: str
    label: str
    keys_url: str                      # where a person gets a key
    base_url: str                      # OpenAI-compatible unless the provider has its own client
    voice: bool = False
    prefixes: tuple[str, ...] = ()     # model families worth offering; empty = all


PROVIDERS: dict[str, Provider] = {p.id: p for p in (
    Provider('google', 'Google Gemini', 'https://aistudio.google.com/apikey', 'https://generativelanguage.googleapis.com/v1beta', voice=True),
    Provider('openai', 'OpenAI', 'https://platform.openai.com/api-keys', 'https://api.openai.com/v1', voice=True, prefixes=('gpt-', 'o')),
    Provider('anthropic', 'Anthropic', 'https://console.anthropic.com/settings/keys', 'https://api.anthropic.com/v1'),
    Provider('mistral', 'Mistral', 'https://console.mistral.ai/api-keys', 'https://api.mistral.ai/v1'),
    Provider('groq', 'Groq', 'https://console.groq.com/keys', 'https://api.groq.com/openai/v1'),
    Provider('xai', 'xAI', 'https://console.x.ai', 'https://api.x.ai/v1'),
    Provider('deepseek', 'DeepSeek', 'https://platform.deepseek.com/api_keys', 'https://api.deepseek.com/v1'),
    Provider('openrouter', 'OpenRouter', 'https://openrouter.ai/keys', 'https://openrouter.ai/api/v1',
             prefixes=('google/', 'openai/', 'anthropic/', 'mistralai/', 'meta-llama/', 'qwen/', 'deepseek/')),
)}

#: Not chat models. Dated snapshots are skipped as well when their undated name exists.
_OTHER = re.compile(r'tts|image|embed|transcrib|translate|robotics|computer-use|audio|whisper|dall-e|moderation|sora|search|instruct|omni-|gpt-live|'
                    r'nano-banana|babbage|davinci|codex|guard|ocr|healthcare|customtools|deep-research|-pro\b|:free|vision-preview', re.I)
_DATED = re.compile(r'-(\d{4}-\d{2}-\d{2}|\d{2}-\d{4}|\d{8}|\d{4})$')
_VOICE = {'google': re.compile(r'live|native-audio'), 'openai': re.compile(r'^gpt-realtime')}
#: Google serves these but does not list them.
_UNLISTED = {'google': ('gemini-live-1',)}
MAX_TEXT_MODELS = 24


def _raise_for(r: httpx.Response) -> None:
    if r.status_code in (400, 401, 403):
        raise InvalidKey('The provider did not accept this key.')
    if r.status_code != 200:
        raise ProviderUnreachable(f'The provider answered with HTTP {r.status_code}. Try again in a moment.')


def _headers(provider: Provider, key: str) -> dict:
    if provider.id == 'google':
        return {'x-goog-api-key': key}
    if provider.id == 'anthropic':
        return {'x-api-key': key, 'anthropic-version': '2023-06-01'}
    return {'Authorization': f'Bearer {key}'}


async def _listed(http: httpx.AsyncClient, p: Provider, key: str) -> list[tuple[str, str]]:
    """(id, name) of everything the provider lists, newest first where it says so."""
    out, params = [], {'pageSize': 200} if p.id == 'google' else {'limit': 100} if p.id == 'anthropic' else {}
    while True:
        r = await http.get(f'{p.base_url}/models', params=params, headers=_headers(p, key))
        _raise_for(r)
        data = r.json()
        if p.id != 'google':
            rows = sorted(data.get('data', []), key=lambda m: m.get('created') or 0, reverse=True)
            return [(m['id'], m.get('display_name') or m.get('name') or m['id']) for m in rows]
        out += [(m['name'].removeprefix('models/'), m.get('displayName') or m['name']) for m in data.get('models', [])]
        if not data.get('nextPageToken'):
            return out
        params['pageToken'] = data['nextPageToken']


def _candidates(p: Provider, listed: list[tuple[str, str]]) -> tuple[list[tuple[str, str]], list[tuple[str, str]]]:
    names = {i for i, _ in listed}
    voice_re = _VOICE.get(p.id)
    text, voice = [], [(i, i) for i in _UNLISTED.get(p.id, ()) if i not in names]
    for i, name in listed:
        if (d := _DATED.search(i)) and i[:d.start()] in names:
            continue
        if voice_re and voice_re.search(i):
            # the last two need another protocol or extra settings than the interview's voice bridge uses
            if not re.search(r'transcri|translate|whisper|robotics|duplex|extended-thinking', i):
                voice.append((i, name))
        elif (p.id != 'google' or i.startswith('gemini')) and (not p.prefixes or i.startswith(p.prefixes)) and not _OTHER.search(i):
            text.append((i, name))
    return text[:MAX_TEXT_MODELS], voice


def _verdict(status: int, body: str) -> str | None:
    """``ready``, ``busy``, ``used_up`` (allowed, but over its limit for now) or None (this key cannot use the model)."""
    if status == 200:
        return 'ready'
    if status == 429 and '"quotaId"' in body:            # Google names the limit; a model the key may not use has none
        return 'used_up' if re.search(r'"quotaValue":\s*"[1-9]', body) else None
    if status in (500, 502, 503, 504, 529):
        return 'busy'
    if status == 429 and not re.search(r'quota|billing|credit|insufficient', body, re.I):
        return 'busy'                       # too many requests right now, not "none for you"
    return None


async def _probe_text(http: httpx.AsyncClient, p: Provider, key: str, model: str) -> str | None:
    if p.id == 'google':
        url = f'{p.base_url}/models/{model}:generateContent'
        body = {'contents': [{'role': 'user', 'parts': [{'text': 'Say ok'}]}], 'generationConfig': {'maxOutputTokens': 16}}
    elif p.id == 'anthropic':
        url, body = f'{p.base_url}/messages', {'model': model, 'max_tokens': 1, 'messages': [{'role': 'user', 'content': 'ok'}]}
    elif p.id == 'openai':
        url, body = f'{p.base_url}/responses', {'model': model, 'input': 'Say ok', 'max_output_tokens': 16, 'store': False}
    else:
        url, body = f'{p.base_url}/chat/completions', {'model': model, 'max_tokens': 4, 'messages': [{'role': 'user', 'content': 'Say ok'}]}
    try:
        r = await http.post(url, json=body, headers=_headers(p, key))
    except httpx.TimeoutException:
        return 'busy'
    except httpx.HTTPError:
        return None
    return _verdict(r.status_code, r.text)


async def _probe_voice(p: Provider, key: str, model: str) -> str | None:
    """Open a live session and close it again; nothing is generated."""
    try:
        async with asyncio.timeout(PROBE_TIMEOUT_S):
            if p.id == 'google':
                from google import genai
                from google.genai import types
                client = genai.Client(api_key=key, http_options={'api_version': 'v1beta'})
                async with client.aio.live.connect(model=model, config=types.LiveConnectConfig(response_modalities=['AUDIO'])):
                    return 'ready'
            from openai import AsyncOpenAI
            async with AsyncOpenAI(api_key=key).realtime.connect(model=model) as session:
                async for event in session:
                    return 'ready' if event.type == 'session.created' else None
    except TimeoutError:
        return 'busy'
    except Exception as exc:                # noqa: BLE001 - every refusal looks different
        status = _voice_refusal(exc)
        logger.info('voice probe: %s %s (%s %s)', model, status or 'not usable', type(exc).__name__, getattr(exc, 'code', ''))
        return status
    return None


def _voice_refusal(exc: Exception) -> str | None:
    """A refused model stays refused; a dropped connection or a full server says nothing about the key."""
    if (response := getattr(exc, 'response', None)) is not None:
        return _verdict(response.status_code, str(exc))
    if getattr(exc, 'code', None) == 1007 or re.search(r'not (found|supported|implemented|allowed|exist)|only supports|permission|denied', str(exc), re.I):
        return None
    return 'used_up' if re.search(r'exceeded your current quota', str(exc)) else 'busy'


async def _check(p: Provider, key: str) -> list[dict]:
    gate = asyncio.Semaphore(PARALLEL)
    async with httpx.AsyncClient(timeout=PROBE_TIMEOUT_S) as http:
        text, voice = _candidates(p, await _listed(http, p, key))

        async def one(kind: str, model: str, name: str) -> dict | None:
            async with gate:
                status = await (_probe_voice(p, key, model) if kind == 'voice' else _probe_text(http, p, key, model))
            return status and {'id': f'{p.id}:{model}', 'name': name, 'kind': kind, 'status': status}

        rows = await asyncio.gather(*(one('text', *m) for m in text), *(one('voice', *m) for m in voice))
    return [r for r in rows if r]


def check_key(provider: str, key: str) -> list[dict]:
    """``[{id: "google:gemini-live-1", name, kind: "voice"|"text", status: "ready"|"busy"|"used_up"}]`` for this key."""
    p = PROVIDERS[provider]
    try:
        return asyncio.run(_check(p, key))
    except httpx.HTTPError as exc:
        raise ProviderUnreachable(f'{p.label} could not be reached ({type(exc).__name__}).') from exc


def describe() -> list[dict]:
    return [{k: v for k, v in asdict(p).items() if k in ('id', 'label', 'keys_url', 'voice')} for p in PROVIDERS.values()]
