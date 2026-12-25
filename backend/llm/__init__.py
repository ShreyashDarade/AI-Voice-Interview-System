"""
Typed text generation (Pydantic AI): rubric drafting, transcript scoring, resume gap filling.

* **Never part of proctoring.** Video and integrity decisions are made by deterministic code, and no integrity data is
  ever sent to a model.
* Candidate text is redacted of direct identifiers and wrapped as data. Output is validated against a schema.
* There is no stand-in output: when the model is unavailable the feature reports that.
"""


class LLMUnavailable(RuntimeError):
    """No usable model is configured, or it could not produce a valid answer."""
