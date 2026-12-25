"""
Turns an organisation's own keys and choices into ready-to-use models. The server has no AI keys of its own.

Models are written ``provider:model``. Pydantic AI is imported lazily because it adds seconds to process start.
"""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass

from django.conf import settings
from pydantic import ValidationError

from accounts.encryption import UnreadableSecret, decrypt

from . import LLMUnavailable
from .providers import PROVIDERS

logger = logging.getLogger(__name__)
PURPOSES = {'voice': 'voice', 'scoring': 'text', 'drafting': 'text'}       # purpose -> kind of model
#: Suggested when nobody has chosen, best first. Anything else the key can use can still be picked.
_PREFERRED = {
    'voice': ('google:gemini-live-1', 'google:gemini-4-live', 'google:gemini-3.8-live', 'openai:gpt-realtime-2.1', 'openai:gpt-realtime-2.1-mini'),
    'scoring': ('anthropic:claude-sonnet-5-6', 'openai:gpt-6.1-terra', 'openai:gpt-6-luna', 'google:gemini-4-neon', 'google:gemini-3.8-flash',
                'google:gemini-helium', 'google:gemini-3.6-flash', 'google:gemini-3.5-flash-lite'),
    'drafting': ('google:gemini-3.5-flash-lite', 'openai:gpt-6-luna', 'anthropic:claude-haiku-5-5', 'google:gemini-helium'),
}

_SMALL = re.compile(r'mini|nano|lite|flash|haiku|small|luna')          # a stand-in should not cost many times the chosen model


@dataclass(frozen=True)
class VoiceChoice:
    provider: str
    model: str
    api_key: str



def _shape_errors(exc: BaseException | None) -> list:
    """Where an answer did not fit the schema: field and rule only, never its text."""
    while exc is not None:
        if isinstance(exc, ValidationError):
            return [('.'.join(map(str, e['loc'])), e['type']) for e in exc.errors()[:4]]
        exc = exc.__cause__ or exc.__context__
    return []


class ModelFactory:
    def __init__(self, tenant):
        from accounts.models import AiChoice, AiKey
        self._keys = {k.provider: k for k in AiKey.objects.filter(tenant=tenant)}
        self._choice = AiChoice.objects.filter(tenant=tenant).first() or AiChoice(tenant=tenant)

    # -- what is available ----------------------------------------------------------
    def available(self, kind: str) -> list[dict]:
        return [m for k in self._keys.values() for m in k.models if m['kind'] == kind]

    def suggested(self, purpose: str, provider: str = '') -> str:
        """The best model for this, from ``provider`` or from any. Models that answered when the key was checked come first."""
        models = [m for m in self.available(PURPOSES[purpose]) if m['id'].startswith(provider + ':' if provider else '')]
        ready = [m['id'] for m in models if m['status'] == 'ready'] or [m['id'] for m in models]
        return next((p for p in _PREFERRED[purpose] if p in ready), ready[0] if ready else '')

    def _order(self, purpose: str, first: str, same: int) -> list[str]:
        """``first``, then up to ``same`` others of its provider, then the best of every other provider with a key."""
        home = first.partition(':')[0]
        rank = {m: i for i, m in enumerate(_PREFERRED[purpose])}
        others = sorted((m['id'] for m in self.available(PURPOSES[purpose])
                         if m['id'].startswith(home + ':') and m['id'] != first and m['status'] == 'ready'), key=lambda m: (rank.get(m, 99), not _SMALL.search(m)))
        abroad = [m for p in self._keys if p != home and (m := self.suggested(purpose, p))]
        return [first, *others[:same], *abroad]

    def chosen(self, purpose: str) -> str:
        """The organisation's pick while its key can still use it, the suggestion otherwise."""
        pick = getattr(self._choice, f'{purpose}_model')
        return pick if any(m['id'] == pick for m in self.available(PURPOSES[purpose])) else self.suggested(purpose)

    @property
    def missing(self) -> list[str]:
        """Purposes without a usable model. Empty means interviews can run."""
        return [p for p in ('voice', 'scoring', 'drafting') if not self.chosen(p)]

    # -- ready to use -----------------------------------------------------------------
    def _key(self, provider: str) -> str:
        row = self._keys.get(provider)
        if row is None:
            raise LLMUnavailable(f'no {PROVIDERS[provider].label} key is saved')
        try:
            return decrypt(row.key_encrypted)
        except UnreadableSecret as exc:
            raise LLMUnavailable(str(exc)) from exc

    def voices(self, pinned: str = '', providers: list[str] | None = None) -> list[VoiceChoice]:
        """Voice models in the order to try them. ``pinned`` is the one the interview was planned with, ``providers`` those the
        candidate agreed to."""
        first = pinned or self.chosen('voice')
        if not first:
            raise LLMUnavailable('none of the saved keys can run a voice interview')
        order = [m for m in self._order('voice', first, 1) if m.partition(':')[0] in (self._keys if providers is None else self._keys.keys() & set(providers))]
        if not order:
            raise LLMUnavailable('the key for the voice model was removed')
        return [VoiceChoice(p, m, self._key(p)) for p, _, m in (spec.partition(':') for spec in order)]

    def _chain(self, purpose: str) -> list[str]:
        """The chosen model, then those to use when it is overloaded or out of quota."""
        first = self.chosen(purpose)
        if not first:
            raise LLMUnavailable('no AI key is saved that can write text')
        return self._order(purpose, first, 2)

    def _build(self, spec: str):
        provider, _, name = spec.partition(':')
        key = self._key(provider)
        if provider == 'google':
            from pydantic_ai.models.google import GoogleModel
            from pydantic_ai.providers.google import GoogleProvider
            return GoogleModel(name, provider=GoogleProvider(api_key=key))
        if provider == 'anthropic':
            from pydantic_ai.models.anthropic import AnthropicModel
            from pydantic_ai.providers.anthropic import AnthropicProvider
            return AnthropicModel(name, provider=AnthropicProvider(api_key=key))
        from pydantic_ai.providers.openai import OpenAIProvider
        if provider == 'openai':
            from pydantic_ai.models.openai import OpenAIResponsesModel
            return OpenAIResponsesModel(name, provider=OpenAIProvider(api_key=key))
        from pydantic_ai.models.openai import OpenAIChatModel
        return OpenAIChatModel(name, provider=OpenAIProvider(base_url=PROVIDERS[provider].base_url, api_key=key))

    def generate(self, purpose: str, output_type, instructions: str, prompt, *, deps=None, validator=None, retries: int = 2, timeout: float = 0):
        """Run one typed generation. Raises ``LLMUnavailable`` with a message that is safe to show."""
        chain = self._chain(purpose)
        from pydantic_ai import Agent, NativeOutput
        from pydantic_ai.exceptions import AgentRunError, ModelAPIError, UserError
        from pydantic_ai.models.fallback import FallbackModel
        from pydantic_ai.settings import ModelSettings
        built = [self._build(m) for m in chain]

        def try_next(exc: Exception) -> bool:
            if again := isinstance(exc, ModelAPIError):
                logger.warning('%s: %s failed (%s), trying the next model', purpose, exc.model_name, getattr(exc, 'status_code', None) or type(exc).__name__)
            return again
        agent = Agent(FallbackModel(*built, fallback_on=try_next) if len(built) > 1 else built[0], output_type=NativeOutput(output_type),
                      instructions=instructions, deps_type=type(deps), retries=retries,
                      model_settings=ModelSettings(timeout=timeout or (settings.LLM_TIMEOUT_S if purpose == 'scoring' else 25)))
        if validator:
            agent.output_validator(validator)
        try:
            return agent.run_sync(prompt, deps=deps)
        except (AgentRunError, UserError, ExceptionGroup) as exc:      # a group when every model in the chain failed
            # provider errors can quote candidate text, so only their type leaves this function
            kinds = {type(e).__name__ for e in exc.exceptions} if isinstance(exc, ExceptionGroup) else {type(exc).__name__}
            logger.warning('%s failed: %s %s', purpose, ', '.join(sorted(kinds)), _shape_errors(exc))
            raise LLMUnavailable(f"model call failed ({', '.join(sorted(kinds))})") from None
