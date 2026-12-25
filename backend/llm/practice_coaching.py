"""Advice after a practice interview: per question what worked, what to change, and a stronger version of the person's own answer."""
from __future__ import annotations

from pydantic import BaseModel, Field

from .text_safety import DATA_RULE, as_data


class AnswerAdvice(BaseModel):
    question: str = Field(max_length=300, description='The question as the interviewer asked it, shortened if long')
    worked: str = Field(max_length=400, description='What was good about the answer, specific to what they said')
    improve: str = Field(max_length=500, description='The one or two changes that would help most')
    stronger: str = Field(max_length=1200, description='The same answer told better, in the first person, ready to say aloud')


class Coaching(BaseModel):
    answers: list[AnswerAdvice]
    next_steps: list[str] = Field(description='Two to four concrete things to practise before the next round')


INSTRUCTIONS = f"""You coach one person after a practice job interview. Speak to them as "you". Be direct, kind and specific. {DATA_RULE}
- Go through every question the interviewer asked that got an answer, in order. Leave out greetings, small talk and a last
  question that the end of the interview cut off.
- "stronger" retells their own answer: situation, what they did, result. Use only facts they said. Where a detail is missing that
  would make it convincing, put a gap to fill in square brackets, such as [how many users]. Never invent experience, names or numbers.
- Whenever "improve" tells them to add something, that addition is unknown to you: in "stronger" it must be a gap in square brackets, for
  example "[how the application reacted to the rejected insert]". Before you finish, check each clause of "stronger" against the transcript.
- If they skipped a question or had no answer, do not teach them to stop. "stronger" is then an outline they can fill: the situation
  [which incident], what they checked first [first step], what they did [action], the result [outcome], and one honest sentence for
  when they truly have no such experience.
- The transcript is speech recognition: do not criticise grammar, accent or odd spellings. Never comment on the voice, personality or nationality.
- Do not predict whether they would be hired.
- Submitted code counts as an answer; comment on its approach and edge cases."""


def coach(factory, turns, submissions, plan: dict, language: str) -> dict:
    said = '\n'.join(f'{t.speaker.upper()}: {t.text}' for t in turns)
    said += ''.join(f'\nCODE SUBMITTED FOR EXERCISE {s.question + 1} ({s.language}, {s.results.get("passed")} of {s.results.get("total")} tests passed):\n{s.code}'
                    for s in submissions)
    result = factory.generate('scoring', Coaching, INSTRUCTIONS + f'\n- Write in the language of locale {language}.',
                              f"Role practised for: {(plan.get('job') or {}).get('title', '')}.\n" + as_data('transcript', said, 120000))
    c: Coaching = result.output
    return {'answers': [a.model_dump() for a in c.answers[:20]], 'next_steps': c.next_steps[:4], 'model': result.response.model_name or ''}
