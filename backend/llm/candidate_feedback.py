"""A letter with feedback that a hiring team can send to a candidate. It is a draft: a person reads, changes and sends it."""
from __future__ import annotations

from pydantic import BaseModel, Field

from .text_safety import DATA_RULE, as_data


class Letter(BaseModel):
    subject: str = Field(max_length=120)
    body: str = Field(max_length=3500, description='Plain text with short paragraphs, no placeholders, no signature')


INSTRUCTIONS = f"""You write feedback to a person after a job interview, on behalf of the hiring team. {DATA_RULE}
- Address them by first name and as "you". Friendly, plain and specific; at most 250 words.
- Say what they did well, then the two or three things that would help most next time, each with a concrete example from the notes.
- If questions were left without an answer, say which and how to handle that.
- If the notes list observations from the camera or browser, mention them neutrally as something to avoid next time ("your eyes were often away from the
  screen"). Never accuse, never speak of cheating, and leave out anything not listed.
- Do not announce or hint at a decision, a score or a comparison with others. Never mention age, looks, accent, health, family or origin."""


def write_letter(factory, *, name: str, job: str, notes: str, language: str) -> dict:
    r = factory.generate('scoring', Letter, INSTRUCTIONS + f'\n- Write in the language of locale {language}.', f'First name: {name.split(" ")[0]}. Job: {job}.\n' + as_data('notes', notes, 20000))
    return {'subject': r.output.subject, 'body': r.output.body}
