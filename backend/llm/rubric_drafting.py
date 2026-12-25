"""Draft a rubric and questions from a job description. A recruiter edits and approves them before use."""
from __future__ import annotations

from pydantic import BaseModel, Field

from .text_safety import DATA_RULE, as_data


class DraftCompetency(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    description: str = Field(max_length=300, description='What a strong candidate can do, observable in an interview')
    weight: int = Field(ge=1, le=5)
    level_1: str = Field(max_length=300, description='What a weak answer sounds like')
    level_3: str = Field(max_length=300, description='What a solid answer sounds like')
    level_5: str = Field(max_length=300, description='What an outstanding answer sounds like')


class DraftQuestion(BaseModel):
    text: str = Field(min_length=10, max_length=400)
    competency: str = Field(description='Exact name of the competency it probes')


class Draft(BaseModel):
    competencies: list[DraftCompetency] = Field(min_length=1, max_length=6)
    questions: list[DraftQuestion] = Field(min_length=1, max_length=14)


INSTRUCTIONS = f"""You design structured voice interviews. From the job description, write the competencies to score and the
questions to ask. {DATA_RULE}
Never use a competency name twice: each covers something the others do not.
Competencies must be job-related and observable in conversation. Do not use culture fit, personality, confidence, accent or
communication style unless the job clearly requires it. Anchors describe concrete behaviour, not adjectives.
Questions are open, answerable aloud in two to four minutes, one idea each, and ask about real past work before
hypotheticals. Never ask about protected characteristics, family plans, health or salary history.
Every competency needs at least one question. Write exactly as many competencies and questions as asked for."""


def draft_plan(factory, *, title: str, description: str, level: str, minutes: int, language: str) -> dict:
    n_questions = min(12, max(2, round(minutes / 4)))             # with follow-ups a question takes about four minutes
    n_competencies = min(5, max(2, n_questions - 1)) if n_questions > 2 else 2
    result = factory.generate('drafting', Draft, INSTRUCTIONS, (
        f'Write {n_competencies} competencies and {n_questions} questions.\n'
        f'Interview length: {minutes} minutes. Candidate level: {level}. Write in the language of locale {language}.\n'
        + as_data('job', f'{title}\n\n{description}', 12000)))
    draft: Draft = result.output
    # some models repeat a competency; the first one stays
    unique: dict[str, DraftCompetency] = {}
    for c in draft.competencies:
        unique.setdefault(' '.join(c.name.lower().split()), c)
    draft.competencies = list(unique.values())
    names = {c.name for c in draft.competencies}
    return {
        'competencies': [{'name': c.name, 'description': c.description, 'weight': c.weight,
                          'anchors': {'1': c.level_1, '3': c.level_3, '5': c.level_5}} for c in draft.competencies],
        'questions': [{'text': q.text, 'competency': q.competency if q.competency in names else '', 'drafted_by_ai': True}
                      for q in draft.questions],
    }
