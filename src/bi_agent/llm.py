"""LLM client factory and thin wrappers for structured/text generation.

Gemini through google-genai. Two calls cover what the agent needs:

    from pydantic import BaseModel
    from bi_agent import config
    from bi_agent.llm import generate_json, generate_text

    class SqlAnswer(BaseModel):
        sql: str
        explanation: str

    out = generate_json("Total revenue in 2025?", SqlAnswer, system=catalog_text)
    out.sql            # 'SELECT SUM(revenue) FROM sales WHERE ...'

    generate_text("Summarise: ...", model=config.LLM_MODEL_FAST)

Busy or failing API calls (429, 5xx) are retried by the SDK with backoff.
Anything else raises LLMError.
"""

from functools import lru_cache
from typing import TypeVar

from google import genai
from google.genai import errors, types
from pydantic import BaseModel

from bi_agent import config

T = TypeVar("T", bound=BaseModel)


class LLMError(Exception):
    """The model call failed or returned something unusable."""


@lru_cache(maxsize=1)
def get_client() -> genai.Client:
    return genai.Client(
        api_key=config.GOOGLE_API_KEY,
        http_options=types.HttpOptions(
            retry_options=types.HttpRetryOptions(
                attempts=4, initial_delay=2.0, max_delay=30.0,
                http_status_codes=[429, 500, 502, 503, 504],
            ),
        ),
    )


def _generate(prompt: str, model: str | None, gen_config: types.GenerateContentConfig):
    try:
        return get_client().models.generate_content(
            model=model or config.LLM_MODEL_SQL, contents=prompt, config=gen_config,
        )
    except errors.APIError as e:
        raise LLMError(f"{e.code} {e.status}: {e.message}") from e


def generate_text(prompt: str, *, system: str | None = None, model: str | None = None,
                  temperature: float = 0.0) -> str:
    """Plain text answer. Default model is LLM_MODEL_SQL."""
    response = _generate(prompt, model, types.GenerateContentConfig(
        system_instruction=system, temperature=temperature,
    ))
    if not response.text:
        raise LLMError(f"empty response (finish reason: {_finish_reason(response)})")
    return response.text.strip()


def generate_json(prompt: str, schema: type[T], *, system: str | None = None,
                  model: str | None = None, temperature: float = 0.0) -> T:
    """Answer parsed into the given pydantic model. Default model is LLM_MODEL_SQL."""
    response = _generate(prompt, model, types.GenerateContentConfig(
        system_instruction=system, temperature=temperature,
        response_mime_type="application/json", response_schema=schema,
    ))
    if isinstance(response.parsed, schema):
        return response.parsed
    try:  # the SDK could not parse it; try once more ourselves for a clear error
        return schema.model_validate_json(response.text or "")
    except ValueError as e:
        raise LLMError(f"response did not match {schema.__name__} "
                       f"(finish reason: {_finish_reason(response)}): {e}") from e


def _finish_reason(response) -> str:
    candidates = response.candidates or []
    return str(candidates[0].finish_reason) if candidates else "no candidates"
