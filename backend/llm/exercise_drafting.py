"""Draft a coding exercise for a job. The recruiter edits it; the tests run in the candidate's browser."""
from __future__ import annotations

import json
import re

from pydantic import BaseModel, Field, field_validator

from .text_safety import DATA_RULE, as_data


class Case(BaseModel):
    arguments_json: str = Field(description='JSON array with the arguments of one call, for example [[1, 2, 2]]')
    expected_json: str = Field(description='JSON value the function must return')

    @field_validator('arguments_json')
    @classmethod
    def is_array(cls, v):
        if not isinstance(json.loads(v), list):
            raise ValueError('arguments_json must be a JSON array')
        return v

    @field_validator('expected_json')
    @classmethod
    def is_json(cls, v):
        json.loads(v)
        return v


class DraftExercise(BaseModel):
    spoken_question: str = Field(max_length=300, description='How the interviewer introduces it aloud')
    prompt: str = Field(max_length=1500, description='The written task: what the function gets, what it returns, two rules, one example')
    function: str = Field(description='snake_case function name, the same in both languages')
    parameters: list[str] = Field(min_length=1, max_length=4)
    tests: list[Case] = Field(min_length=4, max_length=8, description='From the simplest to edge cases')

    @field_validator('function')
    @classmethod
    def is_name(cls, v):
        if not re.fullmatch(r'[a-z][a-z0-9_]{1,40}', v):
            raise ValueError('use a snake_case name')
        return v


INSTRUCTIONS = f"""You write one short coding exercise for a live interview. {DATA_RULE}
It must be solvable in about ten minutes by a good candidate, relate to the job, and have one function with a clear result.
Only JSON types go in and out. No libraries, files, network, clocks or randomness. The expected values must be correct:
work each one out before you write it. The function must return its result, never print it."""


def draft_exercise(factory, *, title: str, description: str, level: str, language: str) -> dict:
    # the stronger model, because a wrong expected value would fail every candidate; someone is waiting, so not for long
    d: DraftExercise = factory.generate('scoring', DraftExercise, INSTRUCTIONS, timeout=30, prompt=(
        f'Candidate level: {level}. Write the task in the language of locale {language}; keep code names in English.\n'
        + as_data('job', f'{title}\n\n{description}', 8000))).output
    args = ', '.join(re.sub(r'\W', '_', p) for p in d.parameters)
    return {'text': d.spoken_question, 'exercise': {
        'prompt': d.prompt, 'function': d.function,
        'starter': {'python': f'def {d.function}({args}):\n    ', 'javascript': f'function {d.function}({args}) {{\n  \n}}'},
        'tests': [{'args': json.loads(t.arguments_json), 'expected': json.loads(t.expected_json)} for t in d.tests]}}
